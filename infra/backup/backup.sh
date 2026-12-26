#!/usr/bin/env bash
# Copy a Postgres database into one encrypted file, and prove the file works by restoring it.
#
#   SOURCE_URL=... SCRATCH_URL=... BACKUP_PASSPHRASE=... backup.sh <folder>
#
# SOURCE_URL is only read. SCRATCH_URL is an empty, throwaway database for the test restore.
# Needs the Postgres 17 client programs and gpg. See docs/runbooks/backups.md.
set -euo pipefail
umask 077

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
out="${1:?Usage: backup.sh <folder>}"
: "${SOURCE_URL:?is not set}" "${SCRATCH_URL:?is not set}" "${BACKUP_PASSPHRASE:?is not set}"

if [[ "$SOURCE_URL" == *-pooler.* ]]; then
  echo "SOURCE_URL is Neon's pooled address. Copy it with connection pooling off." >&2
  exit 1
fi
if ((${#BACKUP_PASSPHRASE} < 20)); then
  echo "BACKUP_PASSPHRASE must have 20 characters or more." >&2
  exit 1
fi

# shellcheck source=infra/backup/checked-address.sh
. "$here/checked-address.sh"
SOURCE_URL="$(checked_address "$SOURCE_URL")"

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
mkdir -p "$out"

# One transaction stays open for the whole copy. The dump and the fingerprint both read its
# snapshot, so people can keep using the website meanwhile and the two still agree.
coproc SOURCE { psql -XqAt -v ON_ERROR_STOP=1 -d "$SOURCE_URL"; }
# shellcheck disable=SC2153  # coproc sets it
source_pid=$SOURCE_PID
exec {to_source}>&"${SOURCE[1]}" {from_source}<&"${SOURCE[0]}"
cat >&"$to_source" <<'SQL'
SET statement_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SELECT pg_export_snapshot();
SQL
if ! read -r -t 120 snapshot <&"$from_source"; then
  echo "Could not read the source database." >&2
  exit 1
fi

# Neon's own schemas and extensions are left out: another Postgres does not have them.
# So are the contents of four tables. analytics_salts holds the daily secret of the visit codes,
# which we promise to delete after the day. analytics_events is large, anyone can add to it, and
# its daily totals are in the copy. search_entries is made again from the tours, and
# search_answers holds what visitors typed, which we promise to delete after 30 days.
pg_dump --format=custom --no-owner --no-acl --snapshot="$snapshot" \
  --exclude-schema='neon*' --exclude-extension='neon*' \
  --exclude-table-data='public.analytics_salts' --exclude-table-data='public.analytics_events' \
  --exclude-table-data='public.search_entries' --exclude-table-data='public.search_answers' \
  --file="$work/database.dump" --dbname="$SOURCE_URL"

printf '\\o %s\n\\i %s\n\\o\n\\echo done\n' "$work/fingerprint.txt" "$here/fingerprint.sql" >&"$to_source"
if ! read -r -t 600 answer <&"$from_source" || [[ "$answer" != "done" ]]; then
  echo "Could not read every table of the source database." >&2
  exit 1
fi
printf 'COMMIT;\n\\q\n' >&"$to_source"
wait "$source_pid"

name="database-$(date -u +%Y-%m-%dT%H%MZ).tar.gpg"
tar -C "$work" -cf "$work/backup.tar" database.dump fingerprint.txt
gpg --batch --quiet --yes --pinentry-mode loopback --symmetric --cipher-algo AES256 \
  --passphrase-fd 3 --output "$work/$name" "$work/backup.tar" 3<<<"$BACKUP_PASSPHRASE"

# The encrypted file itself is what gets tested. It only reaches the folder if that works.
TARGET_URL="$SCRATCH_URL" "$here/restore.sh" "$work/$name"
mv "$work/$name" "$out/$name"
echo "Saved $name ($(du -h "$out/$name" | cut -f1))"
