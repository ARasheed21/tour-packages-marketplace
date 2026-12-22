#!/usr/bin/env bash
# On a GitHub runner: the Postgres 17 programs, the version Neon runs. The runner has older ones,
# and pg_dump refuses a server newer than itself.
set -euo pipefail
sudo /usr/share/postgresql-common/pgdg/apt.postgresql.org.sh -y >/dev/null
sudo apt-get install -y -qq postgresql-client-17 >/dev/null
echo /usr/lib/postgresql/17/bin >>"$GITHUB_PATH"
/usr/lib/postgresql/17/bin/pg_dump --version
