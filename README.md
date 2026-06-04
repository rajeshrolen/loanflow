# DSA LoanFlow

A multi-tenant SaaS platform for Direct Selling Agents (loan agents), implementing the
**DSA LoanFlow SRS v1.0**. Built with Flask + SQLAlchemy + MySQL, server-rendered with
Tailwind CSS, Alpine.js and Chart.js (no front-end build step required).

## Stack
- **Backend:** Python 3.9+, Flask 3, SQLAlchemy 2 (ORM), Flask-Login, Flask-WTF (CSRF)
- **DB:** MySQL 8 (`loanflow` schema, logical multi-tenancy via `tenant_id` row scoping)
- **Frontend:** Jinja2 templates + Tailwind CSS (compiled locally) + Alpine.js + Chart.js,
  all **self-hosted** under `app/static/` (no external CDNs — works offline / behind CDN blocks)

### Rebuilding the CSS (after editing templates/classes)
Uses the standalone Tailwind CLI (no Node needed):
```bash
# one-time: download the binary for your platform from
# https://github.com/tailwindlabs/tailwindcss/releases  (e.g. tailwindcss-macos-x64)
./tailwindcss -c tailwind.config.js -i app/static/src/input.css -o app/static/css/app.css --minify
```
Dynamic class names built in Jinja (e.g. `bg-{{ color }}-100`) are kept via the `safelist`
in `tailwind.config.js`.

## Setup
Use the bundled virtual environment (already created at `.venv/`). If recreating from scratch:
```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python manage.py init-db        # create tables
.venv/bin/python manage.py seed           # seed super admin, plans, lender catalog
.venv/bin/python run.py                   # http://localhost:5000
```
Or `source .venv/bin/activate` once, then use plain `python manage.py …` / `python run.py`.

> Note: run the app with `.venv/bin/python`, **not** the bare `python3` — your shell's
> default `python3` is a uv-managed interpreter without these packages installed.

Database connection is configured in `.env`.

## Default logins
- **Super Admin:** `admin@loanflow.app` / `Admin@12345`
- **DSA tenant:** self-register at `/register` (OTP codes print to the server console and
  show in a dev banner since email/SMS run in console mode).

## Build phases — all complete ✅ (verified end-to-end via Flask test client)
- **Phase 1 ✅** Multi-tenant foundation, auth (register + OTP verify + login + reset +
  opt-in MFA), RBAC, tenant provisioning, role-aware dashboards, Super Admin console,
  in-app notification center, full data model.
- **Phase 2 ✅** CRM (customers, search/filter, pipeline stages, activity timeline,
  follow-up tasks, CSV import, mobile/PAN dedupe) + Subscription & Billing (plan checkout
  with mock payment, invoices, plan-limit enforcement, cancel/resume).
- **Phase 3 ✅** Loan lifecycle stage engine (configurable stages, SLAs + breach flags,
  per-stage visibility, audit trail, notes) + Credit/CIBIL checks (consent capture, score,
  band, eligibility hints, quota tracking) + Document collection (request, upload, versioning,
  verify/reject, file-type limits).
- **Phase 4 ✅** Lender comparison (catalog, EMI + total-cost computation, shortlist /
  recommend / select offers, commission slabs) + Customer borrower portal (live status,
  visible-only stages, document upload, shared sanction details) + multi-channel
  notification fan-out (email/SMS/WhatsApp via providers).
- **Phase 5 ✅** Customization: tenant branding/white-label, configurable workflow stages,
  custom fields, team management (invite/role/deactivate), MFA toggle; Super Admin plan
  CRUD + tenant impersonation.
- **Enhancements ✅** Reusable date-range filters (presets + custom from/to) on the
  dashboard, customers, loans and audit log; per-list summary stats; one-click **CSV export**
  on every listing; new **Reports** module (SRS §7.3) — financial KPIs, disbursement trend,
  pipeline funnel, by-loan-type breakdown, staff leaderboard, CSV + print-to-PDF. Shared
  helpers live in [app/utils/filters.py](app/utils/filters.py) and the `date_filter` macro.

### Verifying
```bash
PYTHONPATH=. python3 /tmp/smoke.py    # Phase 1 auth/RBAC flow
PYTHONPATH=. python3 /tmp/smoke2.py   # Phases 2–5 end-to-end
```

## Project layout
```
config.py            # env-driven configuration
run.py               # dev entry point
manage.py            # init-db / seed / reset-db CLI
app/
  __init__.py        # application factory
  extensions.py      # engine, session, login, csrf
  models/            # SQLAlchemy models (all modules)
  blueprints/        # route modules per feature area
  services/          # audit, otp, notifications, external providers
  utils/             # RBAC + tenant scoping, helpers
  templates/         # Jinja2 (Tailwind) views
```
