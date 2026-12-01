#!/bin/sh
# Exercise the forced command with a local Git origin and a recording deploy script.
set -eu
handler="$(pwd)/ops/ci-deploy.sh"
fixture_parent=$(cd "${TMPDIR:-/tmp}" && pwd -P)
fixture=$(mktemp -d "$fixture_parent/maikoresha-deploy.XXXXXXXX")
case "$(cd "$fixture" && pwd -P)" in "$fixture_parent"/maikoresha-deploy.*) ;; *) exit 1 ;; esac
trap 'rm -rf "$fixture"' EXIT
export DEPLOY_TEST_LOG="$fixture/releases"
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
mkdir -p "$fixture/origin/ops"
git -C "$fixture/origin" init -q -b main
cat > "$fixture/origin/ops/deploy.sh" <<'SCRIPT'
printf '%s %s %s %s\n' "$APP_RELEASE" "$COMPOSE_PROJECT_NAME" "$APP_ENV_FILE" "$COMPOSE_FILE" >> "$DEPLOY_TEST_LOG"
SCRIPT
git -C "$fixture/origin" add ops
git -C "$fixture/origin" -c user.name=CI -c user.email=ci@example.invalid commit -qm fixture
git clone -q "$fixture/origin" "$fixture/checkout"
revision=$(git -C "$fixture/checkout" rev-parse HEAD)

request() (
    export SSH_ORIGINAL_COMMAND="$1"
    cd() { [ "$1" = /srv/maikoresha ] && command cd "$fixture/checkout"; }
    . "$handler"
)

if request deploy; then exit 1; fi
if request "deploy invalid"; then exit 1; fi
request 'deploy 0000000000000000000000000000000000000000'
[ ! -e "$DEPLOY_TEST_LOG" ]
request "deploy $revision"
printf '%s\n' "$revision maikoresha-demo /etc/maikoresha-demo.env compose.yaml:compose.demo.yaml" \
    "$revision maikoresha /etc/maikoresha.env compose.yaml" > "$fixture/expected"
diff "$fixture/expected" "$DEPLOY_TEST_LOG"

printf '\n' >> "$fixture/checkout/ops/deploy.sh"
if request "deploy $revision"; then exit 1; fi
git -C "$fixture/checkout" restore ops/deploy.sh
mkdir -p "$fixture/checkout/config"
echo 'config/local.py' >> "$fixture/checkout/.git/info/exclude"
touch "$fixture/checkout/config/local.py"
if request "deploy $revision"; then exit 1; fi
diff "$fixture/expected" "$DEPLOY_TEST_LOG"
