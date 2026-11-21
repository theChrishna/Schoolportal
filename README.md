# Institute Management Platform

Manages students, fees, scholarships, staff attendance and payroll for a group of independent institutes. Only the chairman, institute heads and office staff sign in. Design notes and rules are in `CLAUDE.md` and `docs/`.

## Local setup (Docker)

Requirements: Docker Desktop. Everything runs in containers (Python 3.13, PostgreSQL 17, SeaweedFS for document storage), so you don't need Python or Postgres on your machine.

```bash
cp .env.example .env            # then set DJANGO_SECRET_KEY to a long random string
docker compose up -d --build
docker compose exec web python manage.py migrate
docker compose exec web python manage.py ensure_storage   # creates the private document bucket
docker compose exec web python manage.py createsuperuser   # use a fake email, e.g. admin@example.test
```

Open http://localhost:8000 and sign in with that email and password. Django admin is at http://localhost:8000/admin/.

Use fake data only. Never put real student or salary data, or real secrets, in this project or in `.env.example`.

## Everyday commands

| Task | Command |
|---|---|
| Start / stop | `docker compose up -d` / `docker compose down` |
| Run tests | `docker compose exec web python manage.py test` |
| Make migrations | `docker compose exec web python manage.py makemigrations` |
| Apply migrations | `docker compose exec web python manage.py migrate` |
| Django shell | `docker compose exec web python manage.py shell` |
| Server logs | `docker compose logs -f web` |
| Wipe the dev database | `docker compose down -v` (deletes all local data) |
| Load fake demo data | `docker compose exec web python manage.py seed_dev_data` |
| Make a user platform admin | `docker compose exec web python manage.py grant_platform_admin <email>` |
| Make a fake student import file | `docker compose exec web python manage.py make_sample_import --rows 3000 --errors 5` |
| Make a fake document zip | `docker compose exec web python manage.py make_sample_document_zip --students 20 --errors 6` |
| Clear expired import previews and bulk uploads | `docker compose exec web python manage.py clear_expired_imports` |

`seed_dev_data` creates fake groups, institutes and one user per role (all `@example.test`). Every seeded user's password is the `DEV_SEED_PASSWORD` value in your `.env`.

If the `web` container exits on startup (for example, because a migration was missing), fix the problem and then run `docker compose restart web`.

## Dependencies

- `requirements.in` lists the top-level packages with version ranges. Edit this file to add or upgrade a package.
- `requirements.txt` is the lock file: exact versions and hashes for every package. It is generated, so don't edit it by hand. The Docker image installs it with `--require-hashes`.

To regenerate the lock file after changing `requirements.in`:

```bash
docker run --rm -v "$PWD":/src -w /src python:3.13-slim sh -c "pip install pip-tools && pip-compile --generate-hashes --strip-extras --no-header -o requirements.txt requirements.in"
```

Then rebuild: `docker compose up -d --build`.

## Configuration

All settings come from environment variables (`.env` locally). See `.env.example` for the full list. `DJANGO_SECRET_KEY` and `DATABASE_URL` are required. `DJANGO_DEBUG` defaults to off.
