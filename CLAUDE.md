# Institute Management Platform

A platform to manage students, fees, scholarships, staff attendance and payroll for a group of independent institutes (India). Used internally first, and may be sold to other groups later.

Read the notes in `docs/` before working on any module. Work from `docs/TODO.md`, one step at a time.

## Stack
- Python, Django 5, PostgreSQL
- Django REST Framework for APIs (so React can be added later)
- Server-rendered pages (Django templates + HTMX) for the first version
- Celery + Redis for background jobs
- S3-compatible private storage for documents
- Docker for local setup

## Commands
Everything runs in Docker (Python 3.13, PostgreSQL 17). The host Python is not used. Setup: `cp .env.example .env`, set a secret key, then run the commands below.
- Start: `docker compose up -d --build` (app at http://localhost:8000, runserver auto-reloads)
- Run tests: `docker compose exec web python manage.py test`
- Make migrations: `docker compose exec web python manage.py makemigrations`
- Migrate: `docker compose exec web python manage.py migrate`
- Shell: `docker compose exec web python manage.py shell`
- If `web` crashed on startup: fix it, then `docker compose restart web`
- Dependencies: edit `requirements.in`, then regenerate the hashed lock file `requirements.txt` with the pip-compile command in README.md. Never hand-edit `requirements.txt`.

## Layout
- `config/`: settings (all env-driven via django-environ), urls, wsgi/asgi
- `apps/<module>/`: one Django app per module, app label = module name (e.g. `apps.accounts` → `accounts`)
- `templates/` and `static/`: project-wide templates and CSS
- Auth: `accounts.User` (email login, no username; email is lowercased in code and unique on `Lower(email)` in the DB). Only the chairman, heads and office staff log in. Parents and students have no login.

## Rules that must never be broken
1. **Tenancy.** Every business table belongs to a Group and an Institute. Every query is filtered by them. A user must never see another institute's data unless their role allows it.
2. **Money records are append-only.** Payments, payouts, repayments, receipts and salary runs are never edited or deleted. Mistakes are fixed by adding a correction or reversal entry.
3. **Audit log.** Every important action (create, status change, approval, document view) is logged with who, what and when.
4. **Config, not code.** Fee heads, tax ceilings, PF/ESI rates and salary rules live in settings tables with effective dates. Never hard-code them.
5. **Private documents.** Student files are never public. Open them only through a permission check that gives a short-lived link, and log each view.
6. **Status changes only move forward** and are logged. Corrections are new entries.
7. **A person confirms sensitive actions** (repayment due, salary run, refunds). The system suggests and flags; it does not decide alone.
8. **Fake data only** in development. No real student or salary data, and no secrets in Git.
9. **Write tests** for permissions, tenant separation, fees, scholarships and payroll.

## Working style
- Before building a step, write a short plan and wait for approval.
- Keep each change small. Commit after each working step.
- Keep Django apps separate by module: accounts, core, students, fees, scholarships, staff, payroll.
