"""
Statement / XBRL-style XML export shared by the customer and admin views.

Built with xml.etree.ElementTree so every value is escaped correctly
(a note containing '<' or '&' can no longer break the document).
"""
import datetime
import xml.etree.ElementTree as ET
from decimal import Decimal

from django.db.models import Q
from django.http import HttpResponse

from .models import Transaction

XBRL_NS = "http://www.xbrl.org/2003/instance"
SPSB_NS = "http://spendsmartbank.in/xbrl/2024"

ET.register_namespace('', XBRL_NS)
ET.register_namespace('spsb', SPSB_NS)


def _q(tag):
    return f"{{{SPSB_NS}}}{tag}"


def _sub(parent, tag, text=None, **attrs):
    el = ET.SubElement(parent, _q(tag), {k: str(v) for k, v in attrs.items()})
    if text is not None:
        el.text = str(text)
    return el


def build_statement_xml(customer, *, include_pii=False, limit=500):
    now = datetime.datetime.now(tz=datetime.timezone.utc)
    accounts = list(customer.accounts.all())
    txns = list(
        Transaction.objects.filter(
            Q(sender_account__user=customer) | Q(receiver_account__user=customer)
        ).select_related('sender_account__user', 'receiver_account__user', 'loan')
        .order_by('-timestamp')[:limit]
    )

    account_ids = {a.id for a in accounts}
    total_sent = sum((t.amount for t in txns
                      if t.status == 'SUCCESS' and t.sender_account_id in account_ids), Decimal('0.00'))
    total_received = sum((t.amount for t in txns
                          if t.status == 'SUCCESS' and t.receiver_account_id in account_ids), Decimal('0.00'))

    root = ET.Element(f"{{{XBRL_NS}}}xbrl", {
        'contextRef': f"period_{now:%Y%m%d}",
        'generatedAt': now.isoformat(),
    })

    entity = _sub(root, 'Entity')
    _sub(entity, 'BankName', 'SpendSmart Bank')
    _sub(entity, 'StatementDate', now.strftime('%Y-%m-%d'))
    _sub(entity, 'CustomerID', customer.customer_id)
    _sub(entity, 'CustomerName', customer.get_full_name() or customer.username)
    if include_pii:
        _sub(entity, 'Email', customer.email)
        _sub(entity, 'PAN', customer.pan_number)

    accs_el = _sub(root, 'Accounts')
    for acc in accounts:
        a = _sub(accs_el, 'Account')
        _sub(a, 'AccountNumber', acc.account_number)
        _sub(a, 'AccountType', acc.account_type)
        _sub(a, 'IFSC', acc.ifsc_code)
        _sub(a, 'UPIID', acc.upi_id)
        _sub(a, 'Balance', acc.balance, decimals=2)
        _sub(a, 'Status', acc.status_label)

    summary = _sub(root, 'Summary')
    _sub(summary, 'TotalTransactions', len(txns))
    _sub(summary, 'TotalDebits', total_sent, decimals=2)
    _sub(summary, 'TotalCredits', total_received, decimals=2)

    txns_el = _sub(root, 'Transactions')
    for t in txns:
        el = _sub(txns_el, 'Transaction')
        _sub(el, 'ReferenceID', t.reference_id)
        _sub(el, 'Timestamp', t.timestamp.isoformat())
        _sub(el, 'Type', t.transaction_type)
        _sub(el, 'Direction', 'DEBIT' if t.sender_account_id in account_ids else 'CREDIT')
        _sub(el, 'Category', t.category)
        _sub(el, 'Amount', t.amount, decimals=2)
        _sub(el, 'Status', t.status)
        _sub(el, 'Sender', t.sender_account.upi_id if t.sender_account_id else '')
        _sub(el, 'Receiver', t.receiver_account.upi_id if t.receiver_account_id else '')
        _sub(el, 'Note', t.note or '')
        if t.failure_reason:
            _sub(el, 'FailureReason', t.failure_reason)

    ET.indent(root, space='  ')
    body = ET.tostring(root, encoding='unicode', xml_declaration=False)
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + body + '\n'


def statement_response(customer, *, include_pii=False):
    xml = build_statement_xml(customer, include_pii=include_pii)
    today = datetime.date.today().strftime('%Y%m%d')
    response = HttpResponse(xml, content_type='application/xml; charset=utf-8')
    response['Content-Disposition'] = f'attachment; filename="statement_{customer.customer_id}_{today}.xml"'
    response['Cache-Control'] = 'no-store'
    return response
