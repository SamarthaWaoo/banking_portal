import random
import uuid
from decimal import Decimal
from django.conf import settings
from django.db import models
from django.core.validators import MinValueValidator
from django.utils import timezone

LOAN_TYPES = (
    ('PERSONAL', 'Personal Loan'),
    ('HOME', 'Home Loan'),
    ('CAR', 'Car Loan'),
    ('EDUCATION', 'Education Loan'),
)

STATUS_CHOICES = (
    ('PENDING', 'Under Review'),
    ('APPROVED', 'Approved'),
    ('REJECTED', 'Rejected'),
    ('DISBURSED', 'Disbursed'),   # NEW
    ('CLOSED', 'Closed'),         # NEW
    ('DEFAULTED', 'Defaulted'),   # NEW
)

# Simple base interest rates by loan type (annual %)
BASE_INTEREST_RATES = {
    'PERSONAL': Decimal('12.5'),
    'HOME': Decimal('8.5'),
    'CAR': Decimal('9.5'),
    'EDUCATION': Decimal('10.0'),
}


class LoanApplication(models.Model):
    application_id = models.CharField(max_length=20, unique=True, blank=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='loan_applications')
    loan_type = models.CharField(max_length=12, choices=LOAN_TYPES, default='PERSONAL')
    monthly_salary = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal('0'))])
    monthly_expenses = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal('0'))])
    existing_emi = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0'))
    credit_score = models.IntegerField(validators=[MinValueValidator(300)])
    loan_amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal('1000'))])
    tenure_months = models.IntegerField(validators=[MinValueValidator(3)])
    interest_rate = models.DecimalField(max_digits=5, decimal_places=2, blank=True, null=True)

    dti_ratio = models.DecimalField(max_digits=5, decimal_places=2, blank=True, null=True)
    emi_amount = models.DecimalField(max_digits=12, decimal_places=2, blank=True, null=True)
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default='PENDING')
    decision_reason = models.CharField(max_length=255, blank=True)

    applied_at = models.DateTimeField(auto_now_add=True)
    decided_at = models.DateTimeField(null=True, blank=True)

    # NEW fields
    disbursed_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    defaulted_at = models.DateTimeField(null=True, blank=True)
    outstanding_balance = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'))
    repayments_made = models.IntegerField(default=0)
    principal_paid = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'))
    interest_paid = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'))
    # Tracks which day-threshold (10/5/3/1) reminder was last sent for the
    # CURRENT due month, so the reminder command never sends the same
    # threshold twice. Reset to None whenever a payment is made, so the
    # next due month's reminders start fresh.
    last_reminder_days = models.IntegerField(null=True, blank=True)

    class Meta:
        ordering = ['-applied_at']

    def save(self, *args, **kwargs):
        if not self.application_id:
            self.application_id = "LN" + uuid.uuid4().hex[:10].upper()
        # Only apply the default rate when the user left the field blank.
        # A user-supplied rate (even if it equals the default) must be preserved.
        if self.interest_rate is None:
            self.interest_rate = BASE_INTEREST_RATES.get(self.loan_type, Decimal('11.0'))
        super().save(*args, **kwargs)

    def calculate_emi(self):
        """Reducing balance EMI formula: EMI = P x r x (1+r)^n / ((1+r)^n - 1)"""
        p = float(self.loan_amount)
        r = float(self.interest_rate) / 12 / 100
        n = self.tenure_months
        if r == 0:
            return round(p / n, 2)
        emi = p * r * (1 + r) ** n / ((1 + r) ** n - 1)
        return round(emi, 2)

    def calculate_dti(self):
        """Debt-to-Income ratio including proposed EMI, as a percentage."""
        income = float(self.monthly_salary)
        if income == 0:
            return 100.0
        total_obligations = float(self.monthly_expenses) + float(self.existing_emi) + self.calculate_emi()
        return round((total_obligations / income) * 100, 2)

    def evaluate(self):
        """
        Rule-based approval engine:
        - Credit score >= 650
        - EMI <= 60% of disposable income (salary minus expenses)
        Note: DTI ratio is calculated for informational purposes only and
        does NOT affect approval.
        """
        # interest_rate is normally set inside save(), but evaluate() is called
        # BEFORE save() — ensure it is populated here too so calculate_emi() works.
        if not self.interest_rate:
            self.interest_rate = BASE_INTEREST_RATES.get(self.loan_type, Decimal('11.0'))
        self.emi_amount = Decimal(str(self.calculate_emi()))
        self.dti_ratio = Decimal(str(self.calculate_dti()))

        reasons = []
        if self.credit_score < 650:
            reasons.append(f"Credit score {self.credit_score} is below 650")

        disposable = float(self.monthly_salary) - float(self.monthly_expenses)
        if disposable > 0 and float(self.emi_amount) > 0.6 * disposable:
            reasons.append("Proposed EMI exceeds 60% of disposable income")
        elif disposable <= 0:
            reasons.append("No disposable income after monthly expenses")

        if reasons:
            self.status = 'REJECTED'
            self.decision_reason = "; ".join(reasons)
        else:
            self.status = 'APPROVED'
            self.decision_reason = "Meets all eligibility criteria"

        self.decided_at = timezone.now()
        return self.status

    def disburse(self):
        """
        Mark loan as disbursed, set the loan's own outstanding balance,
        AND actually credit the customer's real bank account — otherwise
        the customer sees 'Disbursed' status but the money never lands
        anywhere they can see or spend it.
        """
        from upi.models import BankAccount, Transaction  # local import: avoids circular import at app load time

        self.status = 'DISBURSED'
        self.disbursed_at = timezone.now()
        self.outstanding_balance = self.loan_amount
        self.save()

        account = self.user.accounts.filter(is_approved=True).first()
        if account:
            account.balance = account.balance + self.loan_amount
            account.save(update_fields=['balance'])
            Transaction.objects.create(
                receiver_account=account,
                sender_account=None,
                amount=self.loan_amount,
                transaction_type='RECEIVE',
                status='SUCCESS',
                note=f'Loan disbursement — {self.application_id}',
                category='OTHER',
            )
        return account is not None

    def interest_due(self):
        return (Decimal(self.outstanding_balance) * Decimal(self.interest_rate or 0) / 1200).quantize(Decimal('0.01'))

    def next_emi_amount(self):
        emi = Decimal(str(self.emi_amount or self.calculate_emi())).quantize(Decimal('0.01'))
        payoff = self.outstanding_balance + self.interest_due()
        last = self.repayments_made + 1 >= self.tenure_months
        return payoff if last or payoff < emi else emi

    def make_repayment(self, amount):
        """Reduce outstanding balance when EMI is paid."""
        if self.status == 'DISBURSED' and self.outstanding_balance > 0:
            interest = self.interest_due()
            principal = Decimal(amount) - interest
            self.principal_paid += principal
            self.interest_paid += interest
            self.outstanding_balance -= principal
            self.repayments_made += 1
            self.last_reminder_days = None  # fresh reminder cycle for the new due month
            if self.outstanding_balance <= 0:
                self.status = 'CLOSED'
                self.closed_at = timezone.now()
            self.save()

    def mark_default(self):
        """Mark loan as defaulted."""
        self.status = 'DEFAULTED'
        self.defaulted_at = timezone.now()
        self.save()

    def amortization_schedule(self):
        """Returns list of dicts: month, principal_paid, interest_paid, balance"""
        schedule = []
        balance = float(self.loan_amount)
        r = float(self.interest_rate) / 12 / 100
        emi = float(self.emi_amount) if self.emi_amount else self.calculate_emi()
        for month in range(1, self.tenure_months + 1):
            interest = balance * r
            principal = emi - interest
            balance = max(balance - principal, 0)
            schedule.append({
                'month': month,
                'emi': round(emi, 2),
                'principal': round(principal, 2),
                'interest': round(interest, 2),
                'balance': round(balance, 2),
            })
        return schedule

    @property
    def tenure_years(self):
        return round(self.tenure_months / 12, 1)

    @property
    def disposable_income(self):
        return round(float(self.monthly_salary) - float(self.monthly_expenses), 2)

    @property
    def calc_emi(self):
        """Fallback EMI display when emi_amount not yet calculated."""
        return round(self.calculate_emi(), 2)

    @staticmethod
    def _add_months(base_dt, months):
        """Pure-stdlib month addition — no dateutil dependency needed."""
        import calendar
        total_month_index = base_dt.month - 1 + months
        year = base_dt.year + total_month_index // 12
        month = total_month_index % 12 + 1
        last_day_of_month = calendar.monthrange(year, month)[1]
        day = min(base_dt.day, last_day_of_month)
        return base_dt.replace(year=year, month=month, day=day)

    def get_next_due_date(self):
        """
        The calendar date the next unpaid EMI is actually due — exactly
        `repayments_made + 1` calendar months after disbursement. Returns
        None if the loan isn't disbursed yet, or once fully closed/defaulted.
        """
        if self.status != 'DISBURSED' or not self.disbursed_at:
            return None
        if self.repayments_made >= self.tenure_months:
            return None
        return self._add_months(self.disbursed_at, self.repayments_made + 1).date()

    @property
    def repayment_state(self):
        """(label, colour) for the admin loan list."""
        if self.status == 'APPROVED':
            return 'Waiting for disbursal', 'secondary'
        if self.status == 'CLOSED':
            return 'Fully paid', 'success'
        due = self.get_next_due_date()
        if not due:
            return '—', 'secondary'
        paid = f'{self.repayments_made}/{self.tenure_months} paid'
        if due < timezone.localdate():
            return f'{paid} · OVERDUE since {due:%d %b %Y}', 'danger'
        return f'{paid} · next due {due:%d %b %Y}', 'warning'

    def __str__(self):
        return f"{self.application_id} - {self.user.username} - {self.status}"
Loan = LoanApplication