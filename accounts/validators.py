import re
from django.core.exceptions import ValidationError


class StrongPasswordValidator:
    def validate(self, password, user=None):
        low = password.lower()
        names = [str(getattr(user, a, '') or '').lower() for a in ('username', 'first_name', 'last_name')]
        if (re.search(r'password|passw0rd|qwerty|admin|welcome|1234|abcd|(.)\1\1', low)
                or any(len(n) > 2 and n in low for n in names)):
            raise ValidationError('This password is easy to guess. Avoid your name, common words, '
                                  '"1234" and repeated characters.')
        missing = [label for pattern, label in (
            (r'[A-Z]', 'a capital letter'), (r'[a-z]', 'a small letter'),
            (r'\d', 'a number'), (r'[^A-Za-z0-9]', 'a symbol like @ # !'),
        ) if not re.search(pattern, password)]
        if missing:
            raise ValidationError('This password is easy to guess. Add ' + ', '.join(missing) + '.')

    def get_help_text(self):
        return 'Use 8+ characters with capital and small letters, a number and a symbol.'


def weak_pin(pin):
    """Repeated (1111) or sequential (1234, 4321) PINs."""
    return len(set(pin)) == 1 or pin in '0123456789' or pin in '9876543210'
