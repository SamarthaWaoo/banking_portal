from decimal import Decimal
from django.test import TestCase
from accounts.models import CustomUser
from .models import LoanApplication


class LoanCalculationTests(TestCase):
    def setUp(self):
        self.user = CustomUser.objects.create_user(
            username='testuser', password='pass1234',
            pan_number='ABCDE1234F', aadhaar_number='123456789012',
            phone_number='9876543210',
        )

    def test_emi_calculation_known_values(self):
        """EMI for 100000 at 12% p.a. for 12 months should be ~8884.88"""
        loan = LoanApplication(
            user=self.user, loan_type='PERSONAL', monthly_salary=Decimal('50000'),
            monthly_expenses=Decimal('10000'), existing_emi=Decimal('0'),
            credit_score=750, loan_amount=Decimal('100000'), tenure_months=12,
            interest_rate=Decimal('12.0'),
        )
        emi = loan.calculate_emi()
        self.assertAlmostEqual(emi, 8884.88, delta=1.0)

    def test_zero_interest_emi(self):
        loan = LoanApplication(
            user=self.user, loan_type='PERSONAL', monthly_salary=Decimal('50000'),
            monthly_expenses=Decimal('10000'), existing_emi=Decimal('0'),
            credit_score=750, loan_amount=Decimal('12000'), tenure_months=12,
            interest_rate=Decimal('0'),
        )
        self.assertEqual(loan.calculate_emi(), 1000.0)

    def test_approval_for_good_profile(self):
        loan = LoanApplication.objects.create(
            user=self.user, loan_type='PERSONAL', monthly_salary=Decimal('80000'),
            monthly_expenses=Decimal('15000'), existing_emi=Decimal('0'),
            credit_score=750, loan_amount=Decimal('300000'), tenure_months=36,
        )
        status = loan.evaluate()
        self.assertEqual(status, 'APPROVED')

    def test_rejection_for_low_credit_score(self):
        loan = LoanApplication.objects.create(
            user=self.user, loan_type='PERSONAL', monthly_salary=Decimal('80000'),
            monthly_expenses=Decimal('15000'), existing_emi=Decimal('0'),
            credit_score=500, loan_amount=Decimal('300000'), tenure_months=36,
        )
        status = loan.evaluate()
        self.assertEqual(status, 'REJECTED')
        self.assertIn('Credit score', loan.decision_reason)

    def test_rejection_for_high_dti(self):
        loan = LoanApplication.objects.create(
            user=self.user, loan_type='PERSONAL', monthly_salary=Decimal('25000'),
            monthly_expenses=Decimal('20000'), existing_emi=Decimal('5000'),
            credit_score=700, loan_amount=Decimal('500000'), tenure_months=24,
        )
        status = loan.evaluate()
        self.assertEqual(status, 'REJECTED')

    def test_amortization_schedule_length_and_final_balance(self):
        loan = LoanApplication.objects.create(
            user=self.user, loan_type='PERSONAL', monthly_salary=Decimal('80000'),
            monthly_expenses=Decimal('15000'), existing_emi=Decimal('0'),
            credit_score=750, loan_amount=Decimal('100000'), tenure_months=12,
        )
        loan.evaluate()
        loan.save()
        schedule = loan.amortization_schedule()
        self.assertEqual(len(schedule), 12)
        self.assertAlmostEqual(schedule[-1]['balance'], 0, delta=5.0)


class LoanMoneyFlowTests(TestCase):
    """Disbursal credits the account; repayment debits it, logs a txn, ignores browser amount."""

    def setUp(self):
        from decimal import Decimal
        from django.test import Client
        from accounts.models import CustomUser
        from upi.models import BankAccount
        self.user = CustomUser.objects.create_user(
            username='dave', password='pass1234', pan_number='ABCDE1234F',
            aadhaar_number='111122223333', phone_number='9876543210')
        self.user.set_transaction_pin('4821'); self.user.save()
        self.acc = BankAccount.objects.create(user=self.user, balance=Decimal('500.00'), is_approved=True)
        self.admin = CustomUser.objects.create_user(
            username='boss', password='pass1234', is_staff=True, is_admin=True,
            pan_number='ADMBOSS00A', aadhaar_number='000000000001', phone_number='9000000002')
        self.client = Client(); self.client.login(username='dave', password='pass1234')
        self.admin_client = Client(); self.admin_client.login(username='boss', password='pass1234')

    def _loan(self):
        from decimal import Decimal
        from .models import LoanApplication
        loan = LoanApplication(
            user=self.user, loan_type='PERSONAL', loan_amount=Decimal('12000'),
            tenure_months=12, interest_rate=Decimal('12'), credit_score=720,
            monthly_salary=Decimal('80000'), monthly_expenses=Decimal('20000'),
            existing_emi=Decimal('0'), status='APPROVED')
        loan.save()
        return loan

    def test_disburse_requires_post_and_credits_account(self):
        from decimal import Decimal
        loan = self._loan()
        self.admin_client.get(f'/loans/{loan.application_id}/disburse/')   # GET must not move money
        loan.refresh_from_db(); self.acc.refresh_from_db()
        self.assertEqual(loan.status, 'APPROVED')
        self.assertEqual(self.acc.balance, Decimal('500.00'))
        self.admin_client.post(f'/loans/{loan.application_id}/disburse/')
        loan.refresh_from_db(); self.acc.refresh_from_db()
        self.assertEqual(loan.status, 'DISBURSED')
        self.assertEqual(self.acc.balance, Decimal('12500.00'))

    def test_repay_debits_account_and_ignores_posted_amount(self):
        from decimal import Decimal
        from upi.models import Transaction
        loan = self._loan(); loan.disburse(); loan.refresh_from_db(); self.acc.refresh_from_db()
        before = self.acc.balance
        self.client.post(f'/loans/{loan.application_id}/repay/', {'pin': '4821', 'amount': '1'})
        loan.refresh_from_db(); self.acc.refresh_from_db()
        expected = Decimal(str(loan.calculate_emi())).quantize(Decimal('0.01'))
        self.assertEqual(before - self.acc.balance, expected)   # one EMI, not the tampered 1
        self.assertEqual(loan.repayments_made, 1)
        self.assertTrue(Transaction.objects.filter(sender_account=self.acc, status='SUCCESS',
                                                   note__startswith='Loan EMI').exists())

    def test_repay_fails_without_funds_and_get_is_safe(self):
        from decimal import Decimal
        loan = self._loan(); loan.disburse()
        self.acc.refresh_from_db(); self.acc.balance = Decimal('1.00'); self.acc.save()
        self.client.post(f'/loans/{loan.application_id}/repay/', {'pin': '4821'})
        loan.refresh_from_db()
        self.assertEqual(loan.repayments_made, 0)
        self.assertEqual(self.client.get(f'/loans/{loan.application_id}/repay/').status_code, 302)
