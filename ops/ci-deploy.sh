#!/bin/sh
# Installed by the VPS administrator as the forced command for the Actions key.
set -eu
case "${SSH_ORIGINAL_COMMAND:-}" in
    'deploy '*) revision=${SSH_ORIGINAL_COMMAND#deploy } ;;
    *) exit 1 ;;
esac
case "$revision" in ''|*[!0-9a-f]*) exit 1 ;; esac
[ "${#revision}" -eq 40 ] || exit 1
[ "$(id -u)" != 0 ] || { echo "Use a dedicated deployment user" >&2; exit 1; }

cd /srv/maikoresha
exec 9>"$(git rev-parse --git-path maikoresha-deploy.lock)"
flock -x 9
git fetch origin main
[ "$(git rev-parse FETCH_HEAD)" = "$revision" ] || exit 0
changes=$(git status --porcelain --untracked-files=normal)
# Docker copies these directories, including files covered only by .gitignore.
extra=$(git ls-files --others -- config club projects static templates ':(exclude,glob)**/__pycache__/**' ':(exclude,glob)**/*.pyc')
if [ -n "$changes$extra" ]; then
    echo "Deployment requires a clean release checkout" >&2
    exit 1
fi
git checkout --no-overwrite-ignore --detach "$revision"
COMPOSE_FILE=compose.yaml:compose.demo.yaml COMPOSE_PROJECT_NAME=maikoresha-demo APP_ENV_FILE=/etc/maikoresha-demo.env APP_RELEASE="$revision" sh ops/deploy.sh
COMPOSE_FILE=compose.yaml COMPOSE_PROJECT_NAME=maikoresha APP_ENV_FILE=/etc/maikoresha.env APP_RELEASE="$revision" sh ops/deploy.sh
