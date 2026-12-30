# Phase 0 — Stabilise & Secure: change log

Copy the files in this package at the same paths in your project. **No files need to be deleted.**

## How to apply

1. Copy every file from this package into your project root, overwriting existing files.
2. Create `.env` from `.env.example` and set `SECRET_KEY` (keep `DEBUG=True` locally).
   The app now refuses to start without a `SECRET_KEY` unless `DEBUG=True`.
3. `pip install -r requirements.txt`
4. `python manage.py migrate` — works on a fresh DB **and** on your existing `db.sqlite3`.
5. Optional: `python manage.py seed_demo_data`
6. `python manage.py test` → 53 tests, all passing.

Also recommended: remove `db.sqlite3`, `__pycache__/` and `venv/` from what you share or commit
(they're already in `.gitignore`; the uploaded zip contained all three).

## The 14 issues, and what fixed them

| # | Issue | Fix | Where |
|---|---|---|---|
| 1 | Every logged-in page returned 500 (`upi:budgets` + 4 other missing URLs) | Implemented Budgets, receipts, XBRL alias, notification feed + unread count | `upi/views.py`, `upi/urls.py`, `templates/upi/*` |
| 2 | Two `0009` migrations → fresh `migrate` failed | Merge migration `0011_merge_20260822_1051` (same name as in your DB) | `upi/migrations/` |
| 3 | Stale `upi.Notification` migration state | Removed from state; table dropped with `DROP TABLE IF EXISTS` (safe for any DB history) | `upi/migrations/0012_…` |
| 4 | Anyone could create a superuser | Registration requires `ADMIN_REGISTRATION_SECRET` (constant-time compare) or a logged-in superuser; disabled when blank; new admins are staff, not superusers | `accounts/forms.py`, `accounts/views.py` |
| 5 | "Add Amount" minted money with no record | Now a PIN-protected **deposit request** (cap ₹2L, max 3 pending) approved/rejected by an admin; every credit is a `Transaction` | `upi/services.py`, admin Pending tab |
| 6 | Login lockout reset by clearing cookies | Counter + lock stored on the user row; identical messages for unknown usernames; admin login uses the same rules | `accounts/views.py` |
| 7 | `pin_lock_remaining_seconds()` missing → 500 | Added, plus a single `verify_pin()` used by transfers, deposits and EMIs | `accounts/models.py` |
| 8 | Re-approving overwrote the balance | Approval is one-time, row-locked, and credits the opening deposit as a recorded transaction | `upi/services.approve_account` |
| 9 | Loans moved no money; GET disbursal; missing `repay.html`; admin link 404 | Disbursal credits the account, each EMI debits it (PIN) along the schedule until closed; POST-only; new admin loan page | `loans/services.py`, `loans/views.py`, `admin_dashboard/views.py` |
| 10 | Customer chose interest rate & credit score | Rate from the bank rate card; score from a simulated bureau lookup; product amount/tenure limits | `loans/forms.py`, `loans/services.py`, `apply.html` |
| 11 | Recipient search open to anonymous users | Login required (JSON 401/403); "all users" returns only your beneficiaries and recent contacts | `upi/views.py` |
| 12 | XML built with f-strings; dead code | ElementTree-based builder shared by customer & admin exports; PII only in the admin export | `upi/statements.py` |
| 13 | `DEBUG=True` hard-coded, `.env` ignored, UTF-16 requirements | `.env` loaded, secure defaults, `DB_ENGINE` switch (sqlite/mysql/postgres), secure cookies/headers, 30-min idle session; UTF-8 requirements with unused packages removed | `banksuite/settings.py`, `requirements.txt` |
| 14 | 2 failing tests (wrong URL/fields) | Rewritten suite: 53 tests across all four apps | `*/tests.py`, `banksuite/testutils.py` |

## Also fixed along the way

- **`style.css`** was missing ~80 classes the templates use (sidebar app shell, cards, charts, budgets,
  notification bell, status badges); the logged-in UI rendered unstyled. Rewritten to match the templates.
- Transfers lock both accounts in id order and re-check rules *inside* the lock; daily limit counts only
  UPI transfers; system errors no longer leak exception text to users.
- Dashboard chart script was nested inside `{% if %}` / content block and broke the page when data was
  missing; charts now degrade gracefully if the CDN is unreachable.
- Admin console: every state-changing action is POST-only; freeze/unfreeze/reject guarded against invalid
  states; customers notified on freeze, approval, deposits and loan decisions; notification presets passed
  to JavaScript safely via `json_script` instead of a Python dict repr.
- Admin customer page: avatar fallback caused an infinite `onerror` loop when the avatar service was down.
- Receipt showed "Money Sent" to the receiver.
- `seed_demo_data` failed on the second user (empty PAN/Aadhaar unique clash); now creates a full demo set
  and is idempotent (`--reset` to recreate).
- Registration is atomic, rejects duplicate emails and under-18s; changing an existing PIN needs the login
  password; trivially guessable PINs are rejected.
- Transaction log is read-only in Django admin; balances are read-only there too.

## Behaviour changes to be aware of

- Local dev needs a `.env` (`DEBUG=True` + `SECRET_KEY`).
- "Add Money" waits for admin approval (Admin → Pending tab → Deposit Requests).
- Admins created via the registration page can use the operations console but not Django `/admin/`
  (use `createsuperuser` for that).
- Customers see only their contacts in the "Send to" suggestions; typing searches all active customers.

## Files

### Added (12)
- `accounts/decorators.py`
- `accounts/tests.py`
- `admin_dashboard/migrations/0002_phase0_notification.py`
- `admin_dashboard/presets.py`
- `banksuite/testutils.py`
- `loans/migrations/0003_phase0_loan_servicing.py`
- `loans/services.py`
- `templates/upi/receipt.html`
- `upi/migrations/0011_merge_20260822_1051.py`
- `upi/migrations/0012_phase0_ledger_budgets.py`
- `upi/services.py`
- `upi/statements.py`

### Modified (36)
- `.env.example`
- `README.md`
- `accounts/forms.py`
- `accounts/management/commands/seed_demo_data.py`
- `accounts/models.py`
- `accounts/views.py`
- `admin_dashboard/admin.py`
- `admin_dashboard/templates/admin_dashboard/customer_detail.html`
- `admin_dashboard/templates/admin_dashboard/dashboard.html`
- `admin_dashboard/tests.py`
- `admin_dashboard/urls.py`
- `admin_dashboard/views.py`
- `banksuite/settings.py`
- `build.sh`
- `loans/admin.py`
- `loans/forms.py`
- `loans/models.py`
- `loans/tests.py`
- `loans/views.py`
- `requirements.txt`
- `static/css/style.css`
- `templates/accounts/admin_register.html`
- `templates/accounts/set_pin.html`
- `templates/base.html`
- `templates/loans/admin_loan_detail.html`
- `templates/loans/apply.html`
- `templates/loans/loan_detail.html`
- `templates/upi/budgets.html`
- `templates/upi/dashboard.html`
- `templates/upi/send_money.html`
- `templates/upi/transactions.html`
- `upi/admin.py`
- `upi/models.py`
- `upi/tests.py`
- `upi/urls.py`
- `upi/views.py`
