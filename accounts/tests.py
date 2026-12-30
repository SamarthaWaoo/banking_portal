from django.test import Client, TestCase, override_settings

from banksuite.testutils import PASSWORD, make_customer, make_staff

from .models import CustomUser


class LoginLockoutTests(TestCase):
    def setUp(self):
        self.user, _ = make_customer('alice')

    def _fail(self, client=None):
        return (client or Client()).post('/accounts/login/', {'username': 'alice', 'password': 'wrong'})

    def test_lockout_survives_new_session(self):
        """Regression: lockout used to live in the session, so a fresh cookie reset it."""
        for _ in range(3):
            self._fail(Client())                      # new client = new session each time
        self.user.refresh_from_db()
        self.assertTrue(self.user.is_login_locked())
        r = Client().post('/accounts/login/', {'username': 'alice', 'password': PASSWORD})
        self.assertEqual(r.status_code, 200)          # re-rendered with error, not redirected
        self.assertContains(r, 'locked')

    def test_successful_login_resets_counter(self):
        self._fail()
        Client().post('/accounts/login/', {'username': 'alice', 'password': PASSWORD})
        self.user.refresh_from_db()
        self.assertEqual(self.user.failed_login_attempts, 0)

    def test_unknown_username_same_message_shape(self):
        r = Client().post('/accounts/login/', {'username': 'nobody', 'password': 'x'})
        self.assertContains(r, 'Incorrect username or password')

    def test_staff_redirected_to_console(self):
        make_staff('boss')
        r = Client().post('/accounts/login/', {'username': 'boss', 'password': PASSWORD})
        self.assertRedirects(r, '/admin-dashboard/')


ADMIN_FORM = {
    'username': 'newadmin', 'first_name': 'New', 'last_name': 'Admin', 'email': 'na@bank.example',
    'phone_number': '9876543219', 'password1': 'V3ry!Secure#Pass', 'password2': 'V3ry!Secure#Pass',
}


class AdminRegistrationTests(TestCase):
    @override_settings(ADMIN_REGISTRATION_SECRET='')
    def test_anonymous_registration_disabled_without_secret(self):
        """Regression: anyone could create a superuser anonymously."""
        Client().post('/accounts/admin/register/', {**ADMIN_FORM, 'secret_key': 'anything'})
        self.assertFalse(CustomUser.objects.filter(username='newadmin').exists())

    @override_settings(ADMIN_REGISTRATION_SECRET='s3cret')
    def test_wrong_key_rejected(self):
        r = Client().post('/accounts/admin/register/', {**ADMIN_FORM, 'secret_key': 'nope'})
        self.assertContains(r, 'Invalid admin registration key')
        self.assertFalse(CustomUser.objects.filter(username='newadmin').exists())

    @override_settings(ADMIN_REGISTRATION_SECRET='s3cret')
    def test_correct_key_creates_staff_not_superuser(self):
        Client().post('/accounts/admin/register/', {**ADMIN_FORM, 'secret_key': 's3cret'})
        u = CustomUser.objects.get(username='newadmin')
        self.assertTrue(u.is_staff and u.is_admin)
        self.assertFalse(u.is_superuser)

    @override_settings(ADMIN_REGISTRATION_SECRET='')
    def test_superuser_can_create_without_key(self):
        su = make_staff('root', superuser=True)
        c = Client(); c.force_login(su)
        c.post('/accounts/admin/register/', ADMIN_FORM)
        self.assertTrue(CustomUser.objects.filter(username='newadmin', is_staff=True).exists())

    @override_settings(ADMIN_REGISTRATION_SECRET='s3cret')
    def test_two_admins_with_similar_usernames(self):
        """Regression: placeholder PAN derived from username collided on the UNIQUE constraint."""
        for name in ('adminone', 'admintwo'):
            Client().post('/accounts/admin/register/', {**ADMIN_FORM, 'username': name,
                                                        'email': f'{name}@bank.example',
                                                        'secret_key': 's3cret'})
        self.assertEqual(CustomUser.objects.filter(username__startswith='admin').count(), 2)


class RegistrationAndPinTests(TestCase):
    def test_register_creates_pending_account(self):
        r = Client().post('/accounts/register/', {
            'username': 'bob', 'first_name': 'Bob', 'last_name': 'B', 'email': 'bob@example.com',
            'pan_number': 'abcde1234f', 'aadhaar_number': '234567890123', 'phone_number': '9876543210',
            'date_of_birth': '1990-01-01', 'initial_balance': '5000',
            'password1': 'V3ry!Secure#Pass', 'password2': 'V3ry!Secure#Pass',
        })
        self.assertRedirects(r, '/accounts/set-pin/')
        user = CustomUser.objects.get(username='bob')
        self.assertEqual(user.pan_number, 'ABCDE1234F')
        acc = user.accounts.get()
        self.assertFalse(acc.is_approved)
        self.assertEqual(acc.balance, 0)
        self.assertEqual(acc.requested_balance, 5000)

    def test_changing_pin_requires_password(self):
        user, _ = make_customer('carol')
        c = Client(); c.force_login(user)
        c.post('/accounts/set-pin/', {'pin': '2468', 'confirm_pin': '2468', 'current_password': 'bad'})
        user.refresh_from_db()
        self.assertFalse(user.check_transaction_pin('2468'))
        c.post('/accounts/set-pin/', {'pin': '2468', 'confirm_pin': '2468', 'current_password': PASSWORD})
        user.refresh_from_db()
        self.assertTrue(user.check_transaction_pin('2468'))

    def test_weak_pin_rejected(self):
        user, _ = make_customer('dave', pin=None)
        c = Client(); c.force_login(user)
        r = c.post('/accounts/set-pin/', {'pin': '1234', 'confirm_pin': '1234'})
        self.assertContains(r, 'too easy')
