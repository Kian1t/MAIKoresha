#!/bin/sh
set -eu
instance=main
if [ "$CLUB_DEMO" = 1 ]; then instance=demo; fi
python manage.py check --deploy
python manage.py migrate --noinput
status=$(python manage.py import_sqlite --instance "$instance" --status)
if [ "$status" = pending ]; then
    path="$DJANGO_DB_PATH"
    if [ "$instance" = demo ]; then path="$DJANGO_DEMO_DB_PATH"; fi
    test -s "$path" || { echo "Missing legacy $instance SQLite database at $path" >&2; exit 1; }
    snapshot=$(CLUB_DB_ENGINE=sqlite python manage.py backup_db --directory /backups)
    python manage.py import_sqlite --instance "$instance" "$snapshot"
fi
if [ "$instance" = demo ]; then
    python manage.py seed_graduate_portfolio
fi
python manage.py check_club_data
