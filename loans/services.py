"""
Loan services: simulated bureau score, disbursal and EMI repayment.
All money moves through upi.services so every rupee has a Transaction row.
"""
import hashlib
import logging
from decimal import Decimal

from django.db import transaction as db_transaction
from django.utils import timezone

from upi.models import BankAccount
from upi.services import BankingError, credit_account, debit_account

from .models import LoanApplication, q2

logger = logging.getLogger('banksuite.loans')


def fetch_credit_score(user):
    """
    Simulated credit-bureau lookup (CIBIL-style, 300–900).

    Deterministic per customer (derived from PAN) so the same person always gets
    the same base score, adjusted by their repayment history with this bank.
    Customers cannot type their own score.
    """
    seed = (user.pan_number or user.username).upper().encode()
    base = 560 + int(hashlib.sha256(seed).hexdigest(), 16) % 301        # 560–860
    history = user.loan_applications.all()
    base += 15 * history.filter(status='CLOSED').count()
    base -= 120 * history.filter(status='DEFAULTED').count()
    return max(300, min(900, base))


def score_band(score):
    if score >= 750:
        return 'Excellent'
    if score >= 700:
        return 'Good'
    if score >= 650:
        return 'Fair'
    return 'Poor'


def disburse_loan(loan_id, admin):
    """Credit the approved principal into the customer's account (exactly once)."""
    with db_transaction.atomic():
        loan = LoanApplication.objects.select_for_update().select_related('user').get(id=loan_id)
        if loan.status != 'APPROVED':
            raise BankingError("Only approved loans can be disbursed.")
        account = (BankAccount.objects.filter(user=loan.user, is_active=True, is_approved=True)
                   .order_by('id').first())
        if account is None:
            raise BankingError("Customer has no active, approved account to disburse into.")
        loan.emi_amount = loan.emi_amount or loan.calculate_emi()
        credit_account(account.id, loan.loan_amount, txn_type='LOAN_DISBURSAL',
                       note=f"Loan disbursal {loan.application_id}", processed_by=admin, loan=loan)
        loan.status = 'DISBURSED'
        loan.disbursed_at = timezone.now()
        loan.disbursed_by = admin
        loan.disbursement_account = account
        loan.outstanding_balance = q2(loan.loan_amount)
        loan.save()
        logger.info("Loan disbursed %s amount=%s by=%s", loan.application_id, loan.loan_amount, admin)
        return loan


def pay_next_emi(loan_id, user, pin):
    """Debit the next scheduled EMI from the customer's account (PIN protected)."""
    ok, pin_error = user.verify_pin(pin)
    if not ok:
        raise BankingError(pin_error)
    with db_transaction.atomic():
        loan = LoanApplication.objects.select_for_update().get(id=loan_id, user=user)
        instalment = loan.next_instalment()
        if instalment is None:
            raise BankingError("This loan has no instalment due.")
        account = loan.disbursement_account
        if account is None or not account.is_operational:
            account = (BankAccount.objects.filter(user=user, is_active=True, is_approved=True)
                       .order_by('id').first())
        if account is None:
            raise BankingError("You need an active account to pay your EMI.")

        debit_account(account.id, instalment['emi'], txn_type='LOAN_REPAYMENT',
                      note=f"EMI {instalment['month']}/{loan.tenure_months} for {loan.application_id}",
                      loan=loan)

        loan.repayments_made += 1
        loan.principal_paid = q2(loan.principal_paid + instalment['principal'])
        loan.interest_paid = q2(loan.interest_paid + instalment['interest'])
        loan.outstanding_balance = instalment['balance']
        if loan.repayments_made >= loan.tenure_months or loan.outstanding_balance <= 0:
            loan.outstanding_balance = Decimal('0.00')
            loan.status = 'CLOSED'
            loan.closed_at = timezone.now()
        loan.save()
        return loan, instalment
