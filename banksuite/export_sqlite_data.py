"""
Export the data in db.sqlite3 to datadump.json, whatever settings.py points to.

Run from the project folder (same place as manage.py):
    python export_sqlite_data.py

Then load it into MySQL:
    python manage.py migrate
    python manage.py loaddata datadump.json
"""
import os
import sys

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'banksuite.settings')

from django.conf import settings

sqlite_path = settings.BASE_DIR / 'db.sqlite3'
if not sqlite_path.exists():
    sys.exit(f'db.sqlite3 not found at {sqlite_path}')

# Force SQLite for this run only, so settings.py can already be on MySQL.
settings.DATABASES['default'] = {
    'ENGINE': 'django.db.backends.sqlite3',
    'NAME': sqlite_path,
}

import django
django.setup()

from django.core.management import call_command

out = settings.BASE_DIR / 'datadump.json'
call_command(
    'dumpdata',
    natural_foreign=True,
    natural_primary=True,
    exclude=['contenttypes', 'auth.Permission', 'sessions', 'admin.LogEntry'],
    indent=2,
    output=str(out),
)
print(f'Done. Wrote {out}')