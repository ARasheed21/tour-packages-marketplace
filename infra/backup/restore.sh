#!/usr/bin/env bash
# Put a copy made by backup.sh into an EMPTY database, and check that everything arrived.
#
#   TARGET_URL=... BACKUP_PASSPHRASE=... restore.sh <file.tar.gpg>
#
# It never overwrites: a target that has tables is refused. See docs/runbooks/backups.md.
set -euo pipefail
umask 077

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
file="${1:?Usage: restore.sh <file.tar.gpg>}"
: "${TARGET_URL:?is not set}" "${BACKUP_PASSPHRASE:?is not set}"

if [[ "$TARGET_URL" == *-pooler.* ]]; then
  echo "TARGET_URL is Neon's pooled address. Copy it with connection pooling off." >&2
  exit 1
fi

# shellcheck source=infra/backup/checked-address.sh
. "$here/checked-address.sh"
TARGET_URL="$(checked_address "$TARGET_URL")"

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

tables="$(psql -XqAt -v ON_ERROR_STOP=1 -d "$TARGET_URL" -c "
  SELECT count(*) FROM pg_catalog.pg_tables
  WHERE schemaname NOT LIKE 'pg\_%' AND schemaname NOT LIKE 'neon%'
    AND schemaname <> 'information_schema'")"
if [[ "$tables" != 0 ]]; then
  echo "The target database already has $tables tables. Restore into a new, empty one." >&2
  exit 1
fi

gpg --batch --quiet --pinentry-mode loopback --decrypt --passphrase-fd 3 \
  --output "$work/backup.tar" "$file" 3<<<"$BACKUP_PASSPHRASE"
tar -C "$work" -xf "$work/backup.tar" database.dump fingerprint.txt

# All or nothing: an error leaves the target empty.
# What Postgres says can quote a row, so only the parts that name tables are printed.
if ! pg_restore --no-owner --no-acl --exit-on-error --single-transaction \
  --dbname="$TARGET_URL" "$work/database.dump" 2>"$work/errors.txt"; then
  echo "pg_restore failed, and the target is still empty:" >&2
  grep -oE 'COPY failed for table "[a-z_]+"|extension "[a-z_]+" is not available|violates [a-z -]+ constraint "[a-z0-9_]+"|permission denied [a-z ]+|connection to server|server version' \
    "$work/errors.txt" | sort -u | sed 's/^/  /' >&2 || true
  exit 1
fi

psql -Xq -v ON_ERROR_STOP=1 -d "$TARGET_URL" -f "$here/fingerprint.sql" >"$work/restored.txt"
if ! diff "$work/fingerprint.txt" "$work/restored.txt" >"$work/differences.txt"; then
  echo "The restored database differs from the original in:" >&2
  awk '/^[<>]/ {print "  " $2 " " $3}' "$work/differences.txt" | sort -u >&2
  exit 1
fi
if ! grep -q '^table ' "$work/restored.txt"; then
  echo "The copy has no tables." >&2
  exit 1
fi

# Only after the comparison, because this changes the database.
psql -Xq -v ON_ERROR_STOP=1 -d "$TARGET_URL" -f "$here/after-restore.sql"
awk '/^table/ {tables++; rows += $3} END {print "Restored and compared: " tables " tables, " rows " rows, all the same"}' \
  "$work/restored.txt"
