from django.db import transaction
from django.utils import timezone

from admin_dashboard.models import Notification
from .models import LoanApplication


def send_due_reminders(user):
    """One bell notification at 10, 5, 3, 1 days before an EMI, on the day, and once if overdue."""
    with transaction.atomic():
        for loan in LoanApplication.objects.select_for_update().filter(user=user, status='DISBURSED'):
            due = loan.get_next_due_date()
            if not due:
                continue
            days = (due - timezone.localdate()).days
            step = -1 if days < 0 else next((s for s in (0, 1, 3, 5, 10) if days <= s), None)
            last = loan.last_reminder_days
            if step is None or (last is not None and last <= step):
                continue
            when = 'is overdue since' if days < 0 else 'is due on'
            Notification.objects.create(
                recipient=user, preset='custom', icon='bi-alarm',
                title='EMI overdue' if days < 0 else 'EMI reminder',
                body=f'EMI of ₹{loan.emi_amount} for loan {loan.application_id} {when} {due:%d %b %Y}. '
                     'Open Loans to pay it.')
            loan.last_reminder_days = step
            loan.save(update_fields=['last_reminder_days'])
