"""Shared factories for the test suite."""
import itertools
from decimal import Decimal

from accounts.models import CustomUser
from upi.models import BankAccount

_seq = itertools.count(1)
PASSWORD = 'Str0ng!Passw0rd'
PIN = '1357'


def make_customer(username=None, *, balance='10000.00', approved=True, active=True, pin=PIN):
    n = next(_seq)
    username = username or f'cust{n}'
    user = CustomUser.objects.create_user(
        username=username, password=PASSWORD, email=f'{username}@example.com',
        first_name=username.title(), last_name='Test',
        pan_number=f'ABCDE{n:04d}F', aadhaar_number=f'{200000000000 + n}',
        phone_number='9876543210',
    )
    if pin:
        user.set_transaction_pin(pin)
        user.save()
    acc = BankAccount.objects.create(user=user, balance=Decimal(balance),
                                     is_approved=approved, is_active=active)
    return user, acc


def make_staff(username='staff', superuser=False):
    n = next(_seq)
    return CustomUser.objects.create_user(
        username=username, password=PASSWORD, email=f'{username}@bank.example',
        pan_number=f'ADMZZ{n:04d}A', aadhaar_number=f'{10000000000 + n:012d}',
        phone_number='9000000000', is_staff=True, is_admin=True, is_superuser=superuser,
    )
