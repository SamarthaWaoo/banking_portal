from decimal import Decimal
from django.db import migrations, models

NAMES = ('principal_paid', 'interest_paid')


def field():
    return models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'))


def add_missing(apps, schema_editor):
    """Add only the columns this database does not already have."""
    Loan = apps.get_model('loans', 'LoanApplication')
    conn = schema_editor.connection
    with conn.cursor() as cursor:
        have = {c.name for c in conn.introspection.get_table_description(cursor, Loan._meta.db_table)}
    for name in NAMES:
        if name not in have:
            schema_editor.execute(
                f'ALTER TABLE {Loan._meta.db_table} ADD COLUMN {name} decimal(12,2) NOT NULL DEFAULT 0')


class Migration(migrations.Migration):
    dependencies = [('loans', '0003_loanapplication_last_reminder_days')]
    operations = [migrations.SeparateDatabaseAndState(
        state_operations=[migrations.AddField('loanapplication', n, field()) for n in NAMES],
        database_operations=[migrations.RunPython(add_missing, migrations.RunPython.noop)],
    )]
