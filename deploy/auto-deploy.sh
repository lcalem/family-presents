#!/usr/bin/env bash
#
# Auto-deploy for family-presents, meant to run from cron on the server every few minutes.
#
# When GitHub's master has new commits, it pulls them, rebuilds the production image and
# restarts the site. If the new version doesn't answer, it goes back to the previous one
# and won't retry that commit (push a fix, or remove the "failed" file to retry).
# The server only talks to GitHub: nothing needs to reach it from the internet.
#
#   deploy/auto-deploy.sh --check   # check the setup, deploy nothing
#   deploy/auto-deploy.sh --force   # deploy now, even if already up to date (first setup)
#   deploy/auto-deploy.sh           # deploy if master moved (what cron runs)
#
# Log: ~/.family-presents-deploy/deploy.log      See deploy/README.md for the setup.

set -euo pipefail
export PATH="$PATH:/usr/local/bin:/usr/bin:/bin"

REPO_DIR="${REPO_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
BRANCH="${BRANCH:-master}"
IMAGE="${IMAGE:-gifts_prod}"
DOCKERFILE="${DOCKERFILE:-docker/Dockerfile-nginx-flask}"
COMPOSE_FILE="${COMPOSE_FILE:-docker/docker-compose-prod.yml}"
SERVICE="${SERVICE:-server_prod}"
STATE_DIR="${STATE_DIR:-$HOME/.family-presents-deploy}"
HEALTH_TIMEOUT="${HEALTH_TIMEOUT:-90}"

CHECK_ONLY=0
FORCE=0
case "${1:-}" in
    --check) CHECK_ONLY=1 ;;
    --force) FORCE=1 ;;
    "") ;;
    *) echo "usage: $0 [--check|--force]" >&2; exit 2 ;;
esac

mkdir -p "$STATE_DIR"
LOG="$STATE_DIR/deploy.log"
FAILED="$STATE_DIR/failed"

log() { echo "$(date '+%Y-%m-%d %H:%M:%S') $*" >> "$LOG"; [ "$CHECK_ONLY" = 1 ] && echo "$*" || true; }
fail() { log "ERROR: $*"; echo "family-presents auto-deploy: $*" >&2; exit 1; }

# one run at a time (a slow build can outlast the cron interval)
LOCK="$STATE_DIR/lock"
if ! mkdir "$LOCK" 2>/dev/null; then
    pid="$(cat "$LOCK/pid" 2>/dev/null || true)"
    if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
        exit 0
    fi
    rm -rf "$LOCK"
    mkdir "$LOCK"
fi
echo $$ > "$LOCK/pid"
trap 'rm -rf "$LOCK"' EXIT

# Docker must work for this user (cron runs the script as the user whose crontab it is)
docker_error="$(docker ps -q 2>&1 >/dev/null)" || \
    fail "can't use Docker as $(id -un): $docker_error. Run this script as the user that runs your docker commands (if that's with sudo: sudo $0, and put the cron line in 'sudo crontab -e')"

# Prefer the current "docker compose" over the old "docker-compose": an old docker-compose (1.x)
# can't read the compose file, and doesn't see containers started by the new one. COMPOSE="..." overrides.
if [ -n "${COMPOSE:-}" ]; then
    read -r -a COMPOSE_CMD <<< "$COMPOSE"
elif docker compose version >/dev/null 2>&1; then
    COMPOSE_CMD=(docker compose)
elif command -v docker-compose >/dev/null 2>&1; then
    COMPOSE_CMD=(docker-compose)
else
    fail "neither 'docker compose' nor 'docker-compose' is installed"
fi

compose() { "${COMPOSE_CMD[@]}" -f "$COMPOSE_FILE" "$@"; }

container_id() { compose ps -q "$SERVICE" 2>/dev/null | head -n 1 || true; }

# Like container_id, but says what went wrong instead of "not running"
site_container() {
    local out err="$STATE_DIR/compose-error"
    if ! out="$(compose ps -q "$SERVICE" 2>"$err")"; then
        fail "'${COMPOSE_CMD[*]} -f $COMPOSE_FILE ps' failed: $(tr '\n' ' ' < "$err")"
    fi
    out="$(echo "$out" | head -n 1)"
    if [ -z "$out" ]; then
        # running, but started some other way (another copy of the repo, another project name...)?
        local other
        other="$(docker ps --filter "label=com.docker.compose.service=$SERVICE" \
            --format '{{.Names}} (started from {{.Label "com.docker.compose.project.working_dir"}})' | head -n 1)"
        [ -z "$other" ] || fail "the site runs as container $other, but '${COMPOSE_CMD[*]}' from $REPO_DIR doesn't see it as its own. Was it started from another folder, or with another tool? Run this script from that copy of the repo"
    fi
    echo "$out"
}

healthy() {
    local deadline=$((SECONDS + HEALTH_TIMEOUT)) cid
    while [ "$SECONDS" -lt "$deadline" ]; do
        cid="$(container_id)"
        # the login page doesn't need the database: it answers as soon as the app is up
        if [ -n "$cid" ] && docker exec "$cid" python3 -c \
            "import urllib.request; urllib.request.urlopen('http://127.0.0.1/', timeout=5)" >/dev/null 2>&1; then
            return 0
        fi
        sleep 3
    done
    return 1
}

restart_site() { compose up -d --no-deps --force-recreate "$SERVICE" >> "$LOG" 2>&1; }

cd "$REPO_DIR"

# --- what changed on GitHub
git fetch --quiet origin "$BRANCH" || fail "can't reach GitHub (git fetch failed)"
current="$(git rev-parse HEAD)"
target="$(git rev-parse "origin/$BRANCH")"

if [ "$CHECK_ONLY" = 0 ] && [ "$FORCE" = 0 ]; then
    [ "$current" = "$target" ] && exit 0
    [ -f "$FAILED" ] && [ "$(cat "$FAILED")" = "$target" ] && exit 0  # already failed, wait for a new commit
fi

# --- safety checks
[ "$(git rev-parse --abbrev-ref HEAD)" = "$BRANCH" ] || fail "$REPO_DIR is not on branch $BRANCH"
git diff --quiet && git diff --cached --quiet || fail "$REPO_DIR has local changes to tracked files, not touching it"
git merge-base --is-ancestor HEAD "origin/$BRANCH" || fail "$REPO_DIR has commits that aren't on GitHub, can't fast-forward"

# Gift images live in $PROJECT_HOME/shared_images, mounted into the container. Restarting with
# another PROJECT_HOME would show every gift with the default image, so reuse the running one.
cid="$(site_container)" || exit 1
if [ -n "$cid" ]; then
    mounted="$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/app/images"}}{{.Source}}{{end}}{{end}}' "$cid")"
    case "$mounted" in
        */shared_images) ;;
        *) fail "the running site keeps its images in '$mounted', not in a shared_images folder: set PROJECT_HOME by hand" ;;
    esac
    PROJECT_HOME="${PROJECT_HOME:-${mounted%/shared_images}}"
    [ "$mounted" = "$PROJECT_HOME/shared_images" ] || \
        fail "PROJECT_HOME=$PROJECT_HOME but the running site uses $mounted: fix PROJECT_HOME"
else
    [ -n "${PROJECT_HOME:-}" ] || fail "the site isn't running and PROJECT_HOME isn't set: can't tell where gift images are"
fi
export PROJECT_HOME

if [ "$CHECK_ONLY" = 1 ]; then
    log "check: using '${COMPOSE_CMD[*]}', repo $REPO_DIR on $BRANCH, images in $PROJECT_HOME/shared_images, site container ${cid:-not running}"
    if [ "$current" = "$target" ]; then
        log "check: up to date with GitHub ($(git log -1 --format='%h %s'))"
    else
        log "check: would deploy $(git log --oneline HEAD..origin/"$BRANCH" | wc -l | tr -d ' ') new commit(s), up to $(git log -1 --format='%h %s' origin/"$BRANCH")"
    fi
    [ -n "$cid" ] && { healthy && log "check: site answers" || log "check: WARNING the site doesn't answer right now"; }
    log "check: all good"
    exit 0
fi

# --- deploy
log "deploying $(git log -1 --format='%h %s' "$target") (was $(git rev-parse --short "$current"))"
git merge --ff-only --quiet "origin/$BRANCH"

have_previous=0
if docker image inspect "$IMAGE:latest" >/dev/null 2>&1; then
    docker tag "$IMAGE:latest" "$IMAGE:previous"
    have_previous=1
fi

if ! docker build -t "$IMAGE:latest" -f "$DOCKERFILE" . >> "$LOG" 2>&1; then
    git reset --hard --quiet "$current"
    echo "$target" > "$FAILED"
    fail "build failed for $(git rev-parse --short "$target"), the site wasn't touched (details in $LOG)"
fi

restart_site || true
if healthy; then
    rm -f "$FAILED"
    docker image prune -f >/dev/null 2>&1 || true
    log "deployed $(git rev-parse --short HEAD), site answers"
    exit 0
fi

# --- the new version doesn't answer: go back to the previous one
log "new version doesn't answer after ${HEALTH_TIMEOUT}s, rolling back"
docker logs --tail 50 "$(container_id)" >> "$LOG" 2>&1 || true
git reset --hard --quiet "$current"
echo "$target" > "$FAILED"
if [ "$have_previous" = 1 ]; then
    docker tag "$IMAGE:previous" "$IMAGE:latest"
    restart_site || true
    if healthy; then
        fail "deploy of $(git rev-parse --short "$target") failed, rolled back to $(git rev-parse --short "$current") (details in $LOG)"
    fi
    fail "deploy of $(git rev-parse --short "$target") failed AND the rollback doesn't answer either: the site is down (details in $LOG)"
fi
fail "deploy of $(git rev-parse --short "$target") failed and there was no previous image to go back to: the site is down"
