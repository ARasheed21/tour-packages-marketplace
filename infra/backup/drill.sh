#!/usr/bin/env bash
# Practise the restore, and time it: put a copy into an empty, throwaway database, start the API
# on it, and ask the API questions.
#
#   TARGET_URL=... BACKUP_PASSPHRASE=... drill.sh <file.tar.gpg>
#
# Needs what restore.sh needs, and uv. DRILL_STARTED (seconds since 1970) counts the steps before
# this one too. It prints counts and times only: the copy holds people's names and addresses.
set -euo pipefail
umask 077

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
file="${1:?Usage: drill.sh <file.tar.gpg>}"
: "${TARGET_URL:?is not set}" "${BACKUP_PASSPHRASE:?is not set}"

# Only on this machine: the drill signs in as somebody, which the live data must never see.
if [[ ! "$TARGET_URL" =~ ^postgresql://([^@/]*@)?(localhost|127\.0\.0\.1)(:[0-9]+)?/[^/?]+$ ]]; then
  echo "TARGET_URL must be a database on this machine." >&2
  exit 1
fi

# These could still lead psql to another server than the one in the address.
unset PGHOST PGHOSTADDR PGPORT PGSERVICE PGSERVICEFILE PGOPTIONS

work="$(mktemp -d)"
api=""
finish() {
  if [[ -n "$api" ]]; then
    kill "$api" 2>/dev/null || true
    wait "$api" 2>/dev/null || true
  fi
  rm -rf "$work"
}
trap finish EXIT

started="${DRILL_STARTED:-$(date +%s)}"
last="$started"
report=""
step() {
  local now
  now="$(date +%s)"
  report+="| $1 | $((now - last)) s |"$'\n'
  last="$now"
}
step "Get the copy and the programs"

"$here/restore.sh" "$file"
unset BACKUP_PASSPHRASE
step "Restore it and compare every table"

# An environment of its own, with nothing inherited. Without the addresses and keys of the email
# services, the payment company, the AI and the photo storage, it can't reach any of them, and
# the background work that would use them is off as well.
port=8123
# Not backend/.venv, where a developer has the test tools.
export UV_PROJECT_ENVIRONMENT="$work/venv"
python="$UV_PROJECT_ENVIRONMENT/bin/python"
run=(env -i PATH="$PATH" HOME="$HOME" PYTHONPATH="$here/../../backend"
  ENVIRONMENT=test
  DATABASE_URL="${TARGET_URL/#postgresql:/postgresql+asyncpg:}"
  JWT_SECRET="$(head -c 32 /dev/urandom | base64)"
  NOTIFICATIONS_WORKER=off
  BOOKING_EXPIRY_INTERVAL_SECONDS=0
  PAYMENTS=off
  SEARCH_AI=off
  MEDIA_ROOT="$work/media")

cd "$here/../../backend"
uv sync --frozen --no-dev --quiet
# Its log stays in the throwaway folder: it could name people.
log="$work/api.log"
"${run[@]}" "$python" scripts/migrate.py >"$log" 2>&1 ||
  { echo "The migrations failed: $(tail -n 1 "$log" | cut -d: -f1)" >&2; exit 1; }
"${run[@]}" "$python" -m uvicorn app.main:create_app --factory \
  --host 127.0.0.1 --port "$port" --no-access-log >"$log" 2>&1 &
api=$!
for _ in $(seq 120); do
  if curl -fsS -o /dev/null "http://127.0.0.1:$port/ready" 2>/dev/null; then ready=yes; break; fi
  kill -0 "$api" 2>/dev/null || break
  sleep 0.5
done
if [[ "${ready:-}" != yes ]] || ! kill -0 "$api" 2>/dev/null; then
  echo "The API did not start on the restored database." >&2
  exit 1
fi
step "Apply newer migrations and start the API"

"${run[@]}" "$python" "$here/drill_questions.py" "http://127.0.0.1:$port"
step "Ask it questions"

total=$((last - started))
{
  echo "| Step | Time |"
  echo "| --- | --- |"
  printf '%s' "$report"
  echo "| **Together** | **$((total / 60)) min $((total % 60)) s** |"
} | tee -a "${GITHUB_STEP_SUMMARY:-/dev/null}"
