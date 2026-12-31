#!/usr/bin/env bash
# Can we go back? The version that is live fills a database, the new version's migrations run on
# it, and the live version then has to work with it. That is what a rollback does.
#
#   DATABASE=postgresql://user:password@localhost:5432/empty old_code.sh <folder of the live version>
#
# Needs uv and an empty database on this machine, with pgvector.
set -euo pipefail

old="$(cd "${1:?Usage: old_code.sh <folder of the live version>}" && pwd)/backend"
new="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../backend" && pwd)"
: "${DATABASE:?is not set}"
if [[ ! "$DATABASE" =~ ^postgresql://([^@/]*@)?(localhost|127\.0\.0\.1)(:[0-9]+)?/[^/?]+$ ]]; then
  echo "DATABASE must be on this machine." >&2
  exit 1
fi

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

port="${PORT:-8124}"
if curl -s -o /dev/null "http://127.0.0.1:$port/"; then
  echo "Something else already answers on port $port." >&2
  exit 1
fi
# Nothing inherited, and no key of any outside service. It replaces the shell it runs in, so that $!
# is the API itself.
become() {
  local folder="$1"
  shift
  cd "$folder" && exec env -i PATH="$PATH" HOME="$HOME" \
    ENVIRONMENT=test \
    DATABASE_URL="${DATABASE/#postgresql:/postgresql+asyncpg:}" \
    JWT_SECRET=only-for-this-test-only-for-this-test \
    BOOKING_EXPIRY_INTERVAL_SECONDS=0 \
    MEDIA_ROOT="$work/media" MEDIA_LOCAL_PRIVATE_ROOT="$work/private" \
    "$folder/.venv/bin/python" "$@"
}

for folder in "$old" "$new"; do
  (cd "$folder" && uv sync --frozen --no-dev --quiet)
done

echo "== The live version fills the database"
(become "$old" scripts/migrate.py)
(become "$old" scripts/seed.py)
echo "== The new version's migrations"
(become "$new" scripts/migrate.py)
echo "== The live version again"
(become "$old" scripts/migrate.py)
become "$old" -m uvicorn app.main:create_app --factory \
  --host 127.0.0.1 --port "$port" --no-access-log >"$work/api.log" 2>&1 &
api=$!
for _ in $(seq 120); do
  if curl -fsS -o /dev/null "http://127.0.0.1:$port/ready" 2>/dev/null; then ready=yes; break; fi
  kill -0 "$api" 2>/dev/null || break
  sleep 0.5
done
# Its own short test, if it has one: a newer one may ask for what this version never had.
smoke="$old/scripts/smoke.py"
[[ -f "$smoke" ]] || smoke="$new/scripts/smoke.py"
# Still ours, and not another one that has the port.
if [[ "${ready:-}" != yes ]] || ! kill -0 "$api" 2>/dev/null || ! python3 "$smoke" "http://127.0.0.1:$port" --write; then
  tail -n 40 "$work/api.log"
  cat >&2 <<'WHY'
The version that is live doesn't work with the database after these migrations, so there would be no
way back. Split the change: add the new part now, and remove the old one in a later release.
WHY
  exit 1
fi
