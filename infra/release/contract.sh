#!/usr/bin/env bash
# Does the new description of the API break the one that is live?
#
#   contract.sh <live openapi.json> <new openapi.json>
#
# 0: no. 1: yes, and it says what. Anything else: it couldn't compare them. Needs Docker.
set -euo pipefail
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
cp "$1" "$work/live.json"
cp "$2" "$work/new.json"
chmod -R a+rX "$work"
status=0
docker run --rm -v "$work:/specs:ro" tufin/oasdiff:v1.46.0 \
  breaking /specs/live.json /specs/new.json --fail-on ERR --format text >"$work/changes.txt" || status=$?
cat "$work/changes.txt"
if [[ -n "${GITHUB_STEP_SUMMARY:-}" ]]; then
  { echo "### Breaking changes of the API"; echo '```'; cat "$work/changes.txt"; echo '```'; } >>"$GITHUB_STEP_SUMMARY"
fi
exit "$status"
