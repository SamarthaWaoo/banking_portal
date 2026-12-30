"""
Money-movement services.

Every balance change in the system goes through this module:
  * rows are locked with select_for_update() inside transaction.atomic()
  * accounts are always locked in ascending id order (no deadlocks)
  * business rules are re-checked *inside* the lock (no race conditions)
  * every change writes a Transaction row with the resulting balance

Views should never assign to BankAccount.balance directly.
"""
import logging
from decimal import Decimal

from django.conf import settings
from django.db import transaction as db_transaction
from django.utils import timezone

from .models import BankAccount, RecentContact, Transaction, CATEGORY_CHOICES

logger = logging.getLogger('banksuite.payments')

VALID_CATEGORIES = {code for code, _ in CATEGORY_CHOICES}


class BankingError(Exception):
    """A business-rule failure with a customer-safe message."""


def _limits():
    return getattr(settings, 'BANK_SETTINGS', {})


def _lock_accounts(*ids):
    """Lock the given accounts in ascending id order; returns {id: account}."""
    ids = sorted({i for i in ids if i is not None})
    locked = BankAccount.objects.select_for_update().filter(id__in=ids).order_by('id')
    return {acc.id: acc for acc in locked}


# ─────────────────────────────────────────────────────────────────────────
# Generic credit / debit (used by deposits, account approval, loans)
# ─────────────────────────────────────────────────────────────────────────
def credit_account(account_id, amount, *, txn_type, note='', processed_by=None, loan=None,
                   category='OTHER'):
    amount = Decimal(amount)
    if amount <= 0:
        raise BankingError("Amount must be greater than zero.")
    with db_transaction.atomic():
        acc = _lock_accounts(account_id).get(account_id)
        if acc is None:
            raise BankingError("Account not found.")
        acc.balance += amount
        acc.save(update_fields=['balance'])
        return Transaction.objects.create(
            receiver_account=acc, amount=amount, transaction_type=txn_type, category=category,
            status='SUCCESS', note=note[:140], receiver_balance_after=acc.balance,
            processed_by=processed_by, processed_at=timezone.now() if processed_by else None,
            loan=loan,
        )


def debit_account(account_id, amount, *, txn_type, note='', loan=None, category='OTHER',
                  require_operational=True):
    amount = Decimal(amount)
    if amount <= 0:
        raise BankingError("Amount must be greater than zero.")
    with db_transaction.atomic():
        acc = _lock_accounts(account_id).get(account_id)
        if acc is None:
            raise BankingError("Account not found.")
        if require_operational and not acc.is_operational:
            raise BankingError("This account is not active.")
        if acc.balance < amount:
            raise BankingError("Insufficient balance.")
        acc.balance -= amount
        acc.save(update_fields=['balance'])
        return Transaction.objects.create(
            sender_account=acc, amount=amount, transaction_type=txn_type, category=category,
            status='SUCCESS', note=note[:140], sender_balance_after=acc.balance, loan=loan,
        )


# ─────────────────────────────────────────────────────────────────────────
# UPI transfer
# ─────────────────────────────────────────────────────────────────────────
def _log_failure(sender_account, receiver_account, amount, note, category, reason, flagged=False):
    return Transaction.objects.create(
        sender_account=sender_account,
        receiver_account=receiver_account,
        amount=amount if (amount is not None and amount > 0) else Decimal('0.01'),
        transaction_type='SEND',
        category=category,
        status='FAILED',
        note=(note or '')[:140],
        failure_reason=reason[:200],
        is_flagged=flagged,
    )


def transfer(user, *, sender_account_id, receiver_upi, amount, pin, note='', category='OTHER'):
    """
    Send money from one of `user`'s accounts to a UPI ID.
    Returns the SUCCESS Transaction or raises BankingError.
    Every failure is recorded as a FAILED Transaction for the audit trail.
    """
    category = category if category in VALID_CATEGORIES else 'OTHER'
    note = (note or '')[:140]
    receiver_upi = (receiver_upi or '').strip().lower()

    sender = None
    if str(sender_account_id).isdigit():
        sender = user.accounts.filter(id=int(sender_account_id)).first()
    receiver = BankAccount.objects.filter(upi_id=receiver_upi).select_related('user').first() \
        if receiver_upi else None

    def fail(reason, flagged=False):
        _log_failure(sender, receiver, amount, note, category, reason, flagged)
        logger.info("Transfer failed user=%s reason=%s", user.username, reason)
        raise BankingError(reason)

    max_single = Decimal(_limits().get('MAX_SINGLE_TRANSFER', 200000))

    # PIN lock is checked first so a locked user can't probe other rules.
    if user.is_pin_locked():
        secs = user.pin_lock_remaining_seconds()
        raise BankingError(f"Too many incorrect PINs. Transfers are locked for {secs // 60}m {secs % 60}s.")
    if sender is None:
        fail("Invalid sender account.")
    if not sender.is_approved:
        fail("Your account is pending admin approval. You cannot send money yet.")
    if not sender.is_active:
        fail("This account is frozen. Contact support.")
    if amount is None or amount <= 0:
        fail("Enter a valid amount greater than zero.")
    if amount > max_single:
        fail(f"A single transfer cannot exceed ₹{max_single:,.0f}.")

    ok, pin_error = user.verify_pin(pin)
    if not ok:
        fail(pin_error, flagged=True)

    if receiver is None or not receiver.is_operational:
        fail("Receiver UPI ID not found or not active. Please check and try again.")
    if receiver.id == sender.id:
        fail("You cannot send money to the same account.")

    try:
        with db_transaction.atomic():
            locked = _lock_accounts(sender.id, receiver.id)
            s, r = locked[sender.id], locked[receiver.id]
            # Re-validate everything inside the lock
            if not s.is_operational:
                raise BankingError("This account is not active.")
            if not r.is_operational:
                raise BankingError("Receiver account is not active.")
            if s.balance < amount:
                raise BankingError("Insufficient balance.")
            remaining = s.remaining_daily_limit()
            if amount > remaining:
                raise BankingError(
                    f"Daily transfer limit exceeded. You can still send up to ₹{remaining:,.2f} today."
                )
            s.balance -= amount
            r.balance += amount
            s.save(update_fields=['balance'])
            r.save(update_fields=['balance'])
            txn = Transaction.objects.create(
                sender_account=s, receiver_account=r, amount=amount,
                transaction_type='SEND', category=category, status='SUCCESS', note=note,
                sender_balance_after=s.balance, receiver_balance_after=r.balance,
            )
            RecentContact.objects.update_or_create(
                user=user, contact_account=r, defaults={'last_used': timezone.now()}
            )
    except BankingError as exc:
        fail(str(exc))
    except Exception:
        logger.exception("Unexpected transfer error user=%s", user.username)
        fail("Transaction could not be completed due to a system error. No money was deducted.")

    logger.info("Transfer ok ref=%s amount=%s", txn.reference_id, amount)
    return txn


# ─────────────────────────────────────────────────────────────────────────
# Deposit requests (customer asks, admin approves)
# ─────────────────────────────────────────────────────────────────────────
def request_deposit(user, *, account_id, amount, pin):
    limits = _limits()
    max_dep = Decimal(limits.get('MAX_DEPOSIT_REQUEST', 200000))
    max_pending = int(limits.get('MAX_PENDING_DEPOSITS', 3))

    acc = user.accounts.filter(id=account_id).first() if str(account_id).isdigit() else None
    if acc is None or not acc.is_operational:
        raise BankingError("Invalid, frozen or unapproved account.")
    if amount is None or amount < Decimal('1'):
        raise BankingError("Minimum deposit is ₹1.")
    if amount > max_dep:
        raise BankingError(f"A single deposit request cannot exceed ₹{max_dep:,.0f}.")
    ok, pin_error = user.verify_pin(pin)
    if not ok:
        raise BankingError(pin_error)
    pending = Transaction.objects.filter(
        receiver_account=acc, transaction_type='DEPOSIT', status='PENDING'
    ).count()
    if pending >= max_pending:
        raise BankingError(f"You already have {pending} deposit requests awaiting approval.")
    return Transaction.objects.create(
        receiver_account=acc, amount=amount, transaction_type='DEPOSIT',
        status='PENDING', note='Deposit request',
    )


def approve_deposit(txn_id, admin):
    with db_transaction.atomic():
        txn = Transaction.objects.select_for_update().filter(
            id=txn_id, transaction_type='DEPOSIT', status='PENDING'
        ).first()
        if txn is None:
            raise BankingError("Deposit request not found or already processed.")
        acc = _lock_accounts(txn.receiver_account_id).get(txn.receiver_account_id)
        if acc is None or not acc.is_operational:
            raise BankingError("Target account is not active.")
        acc.balance += txn.amount
        acc.save(update_fields=['balance'])
        txn.status = 'SUCCESS'
        txn.receiver_balance_after = acc.balance
        txn.processed_by = admin
        txn.processed_at = timezone.now()
        txn.note = 'Deposit (approved)'
        txn.save(update_fields=['status', 'receiver_balance_after', 'processed_by',
                                'processed_at', 'note'])
        return txn


def reject_deposit(txn_id, admin, reason=''):
    with db_transaction.atomic():
        txn = Transaction.objects.select_for_update().filter(
            id=txn_id, transaction_type='DEPOSIT', status='PENDING'
        ).first()
        if txn is None:
            raise BankingError("Deposit request not found or already processed.")
        txn.status = 'FAILED'
        txn.failure_reason = (reason or 'Rejected by bank.')[:200]
        txn.resolved = True
        txn.resolution_note = 'Deposit request rejected'
        txn.processed_by = admin
        txn.processed_at = timezone.now()
        txn.save(update_fields=['status', 'failure_reason', 'resolved', 'resolution_note',
                                'processed_by', 'processed_at'])
        return txn


# ─────────────────────────────────────────────────────────────────────────
# Account approval
# ─────────────────────────────────────────────────────────────────────────
def approve_account(account_id, admin):
    """
    Approve a pending account exactly once and credit the requested opening
    deposit as a recorded DEPOSIT transaction. Never overwrites an existing balance.
    """
    with db_transaction.atomic():
        acc = _lock_accounts(account_id).get(account_id)
        if acc is None:
            raise BankingError("Account not found.")
        if acc.is_approved:
            raise BankingError("This account is already approved.")
        opening = Decimal(acc.requested_balance or 0)
        acc.is_approved = True
        acc.is_active = True
        acc.approved_at = timezone.now()
        acc.balance += opening
        acc.save(update_fields=['is_approved', 'is_active', 'approved_at', 'balance'])
        if opening > 0:
            Transaction.objects.create(
                receiver_account=acc, amount=opening, transaction_type='DEPOSIT',
                status='SUCCESS', note='Opening deposit',
                receiver_balance_after=acc.balance,
                processed_by=admin, processed_at=timezone.now(),
            )
        return acc
