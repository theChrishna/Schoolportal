#!/bin/sh
# Blank mode: a separate, empty database for testing the first run of a new organisation (docs/first-run.md).
#
#   scripts/blank-db.sh create   make the blank database, migrate it, mark it as blank, make its document bucket
#   scripts/blank-db.sh reset    back it up into backups/, then empty it and start again (asks first)
#   scripts/blank-db.sh status   which mode the portal runs in, and what each database is marked as
#
# Run from your computer (not inside Docker), with `docker compose up -d` running. It never touches the demo
# database: every step works on the database named "<demo name>_blank", and reset also needs it to be marked blank.
# Switching the portal itself is one line in .env (PORTAL_MODE=blank or demo), then `docker compose up -d`.
set -eu
cd "$(dirname "$0")/.."

# Docker commands get no input (</dev/null), so they can never swallow the typed confirmation.
in_db() { docker compose exec -T db sh -c "$1" </dev/null; }
blank_manage() { docker compose exec -T -e PORTAL_MODE=blank web python manage.py "$@" </dev/null; }
demo_manage() { docker compose exec -T -e PORTAL_MODE=demo web python manage.py "$@" </dev/null; }

blank_name() {
  name=$(blank_manage mark_database --database-name | tr -d '\r')
  case "$name" in
    *_blank) printf '%s' "$name" ;;
    *) echo "Refusing: the blank database name '$name' does not end with _blank." >&2; exit 1 ;;
  esac
}

exists() {
  in_db "psql -U \"\$POSTGRES_USER\" -d postgres -Atc \"select 1 from pg_database where datname = '$1'\"" | grep -q 1
}

make_fresh() {
  in_db "createdb -U \"\$POSTGRES_USER\" '$1'"
  blank_manage migrate --noinput
  blank_manage mark_database blank
  blank_manage ensure_storage
}

case "${1:-}" in
  create)
    name=$(blank_name)
    if exists "$name"; then
      echo "The blank database '$name' already exists. To start it again, run: scripts/blank-db.sh reset"
      exit 1
    fi
    make_fresh "$name"
    echo
    echo "The blank database '$name' is ready. Next:"
    echo "  1. In .env, set PORTAL_MODE=blank"
    echo "  2. docker compose up -d"
    echo "  3. docker compose exec web python manage.py create_platform_admin you@example.test"
    echo "  4. Sign in at http://localhost:8000 (docs/first-run.md)"
    ;;

  reset)
    name=$(blank_name)
    demo=$(demo_manage mark_database --database-name | tr -d '\r')
    if [ "$name" = "$demo" ]; then
      echo "Refusing: '$name' is the demo database." >&2; exit 1
    fi
    if ! exists "$name"; then
      echo "There is no blank database yet. Run: scripts/blank-db.sh create" >&2; exit 1
    fi
    mark=$(blank_manage mark_database --show | tr -d '\r')
    if [ "$mark" != "blank" ]; then
      echo "Refusing: '$name' is not marked as the blank database (its mark: $mark)." >&2; exit 1
    fi
    echo "This empties the blank database '$name': everything made in blank mode is removed."
    echo "The demo database '$demo' is not touched. A backup is made first."
    printf 'Type "reset blank" to go on: '
    read -r answer
    if [ "$answer" != "reset blank" ]; then
      echo "Nothing was changed."; exit 1
    fi
    mkdir -p backups
    file="backups/blank-$(date +%Y-%m-%d-%H%M%S).dump"
    in_db "pg_dump -U \"\$POSTGRES_USER\" -Fc '$name'" > "$file"
    if [ ! -s "$file" ]; then
      echo "The backup is empty, so nothing was changed." >&2; exit 1
    fi
    echo "Backup: $file"
    in_db "dropdb -U \"\$POSTGRES_USER\" --force '$name'"
    make_fresh "$name"
    docker compose restart web >/dev/null
    echo
    echo "The blank database '$name' is empty again. Create the platform admin again:"
    echo "  docker compose exec web python manage.py create_platform_admin you@example.test"
    ;;

  status)
    mode=$(docker compose exec -T web printenv PORTAL_MODE 2>/dev/null | tr -d '\r') || mode=""
    echo "The portal runs in: ${mode:-demo} mode"
    demo=$(demo_manage mark_database --database-name | tr -d '\r')
    echo "Demo database:  $demo (marked: $(demo_manage mark_database --show | tr -d '\r'))"
    name=$(blank_name)
    if exists "$name"; then
      echo "Blank database: $name (marked: $(blank_manage mark_database --show | tr -d '\r'))"
    else
      echo "Blank database: $name (not made yet: scripts/blank-db.sh create)"
    fi
    ;;

  *)
    echo "Use: scripts/blank-db.sh create | reset | status   (docs/first-run.md)"
    exit 1
    ;;
esac
