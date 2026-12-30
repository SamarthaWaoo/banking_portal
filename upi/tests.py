from decimal import Decimal
from django.test import TestCase, Client
from accounts.models import CustomUser
from .models import BankAccount, Transaction


class UpiTransferTests(TestCase):
    def setUp(self):
        self.sender = CustomUser.objects.create_user(
            username='sender', password='pass1234',
            pan_number='ABCDE1234F', aadhaar_number='111122223333',
            phone_number='9876543210',
        )
        self.sender.set_transaction_pin('1234')
        self.sender.save()

        self.receiver = CustomUser.objects.create_user(
            username='receiver', password='pass1234',
            pan_number='PQRSX5678K', aadhaar_number='444455556666',
            phone_number='9123456780',
        )

        self.sender_acc = BankAccount.objects.create(user=self.sender, balance=Decimal('10000.00'), is_approved=True)
        self.receiver_acc = BankAccount.objects.create(user=self.receiver, balance=Decimal('5000.00'), is_approved=True)

        self.client = Client()
        self.client.login(username='sender', password='pass1234')

    def test_successful_transfer_updates_balances(self):
        response = self.client.post('/upi/send-money/', {
            'sender_account': self.sender_acc.id,
            'receiver_upi': self.receiver_acc.upi_id,
            'amount': '1000',
            'note': 'test',
            'pin': '1234',
        }, follow=True)
        self.sender_acc.refresh_from_db()
        self.receiver_acc.refresh_from_db()
        self.assertEqual(self.sender_acc.balance, Decimal('9000.00'))
        self.assertEqual(self.receiver_acc.balance, Decimal('6000.00'))
        txn = Transaction.objects.filter(status='SUCCESS').first()
        self.assertIsNotNone(txn)

    def test_insufficient_balance_fails_and_logs_failure(self):
        response = self.client.post('/upi/send-money/', {
            'sender_account': self.sender_acc.id,
            'receiver_upi': self.receiver_acc.upi_id,
            'amount': '999999',
            'note': 'too much',
            'pin': '1234',
        }, follow=True)
        self.sender_acc.refresh_from_db()
        self.assertEqual(self.sender_acc.balance, Decimal('10000.00'))
        failed_txn = Transaction.objects.filter(status='FAILED').first()
        self.assertIsNotNone(failed_txn)
        self.assertIn('Insufficient', failed_txn.failure_reason)

    def test_wrong_pin_blocks_transfer(self):
        self.client.post('/upi/send-money/', {
            'sender_account': self.sender_acc.id,
            'receiver_upi': self.receiver_acc.upi_id,
            'amount': '500',
            'note': 'wrong pin',
            'pin': '0000',
        }, follow=True)
        self.sender_acc.refresh_from_db()
        self.assertEqual(self.sender_acc.balance, Decimal('10000.00'))

    def test_daily_limit_enforced(self):
        self.sender_acc.daily_transfer_limit = Decimal('100.00')
        self.sender_acc.save()
        self.client.post('/upi/send-money/', {
            'sender_account': self.sender_acc.id,
            'receiver_upi': self.receiver_acc.upi_id,
            'amount': '500',
            'note': 'exceeds limit',
            'pin': '1234',
        }, follow=True)
        self.sender_acc.refresh_from_db()
        self.assertEqual(self.sender_acc.balance, Decimal('10000.00'))



class RegressionTests(TestCase):
    """Bugs found in review (PIN-lock crash, repayment not debiting, etc.)."""

    def setUp(self):
        self.user = CustomUser.objects.create_user(
            username='alice', password='pass1234', first_name='Alice',
            pan_number='ABCDE1234F', aadhaar_number='111122223333',
            phone_number='9876543210',
        )
        self.user.set_transaction_pin('4821')
        self.user.save()
        self.acc = BankAccount.objects.create(
            user=self.user, balance=Decimal('1000.00'), is_approved=True)
        self.bob = CustomUser.objects.create_user(
            username='bob', password='pass1234',
            pan_number='PQRSX5678K', aadhaar_number='444455556666',
            phone_number='9123456780')
        self.bob_acc = BankAccount.objects.create(
            user=self.bob, balance=Decimal('0'), is_approved=True)
        self.client = Client()
        self.client.login(username='alice', password='pass1234')

    def test_dashboard_survives_failed_txn_with_no_receiver(self):
        Transaction.objects.create(
            sender_account=self.acc, receiver_account=None,
            amount=Decimal('50'), status='FAILED', failure_reason='Receiver not found')
        self.assertEqual(self.client.get('/upi/dashboard/').status_code, 200)
        self.assertEqual(self.client.get('/upi/transactions/').status_code, 200)

    def test_pin_lockout_does_not_crash_send_or_add_money(self):
        for _ in range(self.user.MAX_PIN_ATTEMPTS):
            self.user.register_failed_pin()
        self.user.refresh_from_db()
        self.assertGreater(self.user.pin_lock_remaining_seconds(), 0)
        r = self.client.post('/upi/send-money/', {
            'sender_account': self.acc.id, 'receiver_upi': self.bob_acc.upi_id,
            'amount': '10', 'pin': '4821'}, follow=True)
        self.assertEqual(r.status_code, 200)
        r = self.client.post('/upi/add-amount/', {
            'account_id': self.acc.id, 'amount': '10', 'pin': '4821'}, follow=True)
        self.assertEqual(r.status_code, 200)
        self.acc.refresh_from_db()
        self.assertEqual(self.acc.balance, Decimal('1000.00'))

    def test_set_pin_then_send_money_page_opens(self):
        u = CustomUser.objects.create_user(
            username='carol', password='pass1234', pan_number='LMNOP1234Q',
            aadhaar_number='777788889999', phone_number='9000000001')
        c = Client(); c.login(username='carol', password='pass1234')
        self.assertEqual(c.get('/upi/send-money/').status_code, 302)   # no PIN yet
        q = CustomUser.SECURITY_QUESTIONS[0][0]
        r = c.post('/accounts/set-pin/', {
            'pin': '4821', 'confirm_pin': '4821',
            'security_question': q, 'security_answer': 'blue'})
        self.assertEqual(r.status_code, 302)
        u.refresh_from_db()
        self.assertTrue(u.pin_hash)
        self.assertEqual(c.get('/upi/send-money/').status_code, 200)   # no more loop

    def test_admin_dashboard_renders(self):
        CustomUser.objects.create_user(
            username='boss', password='pass1234', is_staff=True, is_admin=True,
            pan_number='ADMBOSS00A', aadhaar_number='000000000001', phone_number='9000000002')
        c = Client(); c.login(username='boss', password='pass1234')
        self.assertEqual(c.get('/admin-dashboard/').status_code, 200)
