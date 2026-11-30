#!/bin/sh
set -eu
# Run from this release's checkout on the Docker host. Keep volumes between releases.
: "${APP_ENV_FILE:?Set APP_ENV_FILE to the absolute path of the production env file}"
export APP_RELEASE="${APP_RELEASE:-$(git rev-parse HEAD)}"
docker compose build web
docker compose run --rm --no-deps release python manage.py check --deploy
docker compose stop web mail
docker compose run --rm --no-deps release sh -ec '
  database="$DJANGO_DB_PATH"
  if [ "$CLUB_DEMO" = "1" ]; then database="$DJANGO_DEMO_DB_PATH"; fi
  if [ -f "$database" ]; then
    python manage.py backup_db --directory /backups
  fi
'
docker compose up --force-recreate --no-deps --exit-code-from release release
docker compose up -d --no-deps --wait --wait-timeout 120 web mail
