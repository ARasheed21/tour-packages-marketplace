#!/usr/bin/env bash
# May this commit go live? Only if it is on main, ahead of live, and passed CI and Staging there.
#
#   GITHUB_REPOSITORY=owner/name may_release.sh [commit]
#
# Needs a clone with all branches, and gh. Writes `commit=…` and `live=…` to GITHUB_OUTPUT.
set -euo pipefail

no() {
  echo "Not released: $1" >&2
  exit 1
}

commit="${1:-$(git rev-parse origin/main)}"
[[ "$commit" =~ ^[0-9a-f]{40}$ ]] || no "give the whole commit, 40 characters."
git cat-file -e "$commit^{commit}" 2>/dev/null || no "there is no commit $commit."
git merge-base --is-ancestor "$commit" origin/main || no "$commit is not on main."
live="$(git rev-parse origin/live)"
[[ "$commit" != "$live" ]] || no "$commit is live already."
git merge-base --is-ancestor "$live" "$commit" ||
  no "$commit is older than what is live. To go back, see docs/runbooks/rollback.md."

for workflow in ci.yml staging.yml; do
  # The newest run of this commit on main. One that was started again counts with its last result.
  result="$(gh api -X GET "repos/$GITHUB_REPOSITORY/actions/workflows/$workflow/runs" \
    -f head_sha="$commit" -f branch=main -f per_page=1 \
    --jq '.workflow_runs[0] | if . == null then "never ran" else (.conclusion // .status) end')"
  [[ "$result" == success ]] || no "$workflow for $commit: $result."
  echo "ok  $workflow"
done

echo "Going live:"
git log --format='  %h %s' "$live..$commit"
{ echo "commit=$commit"; echo "live=$live"; } >> "${GITHUB_OUTPUT:-/dev/null}"
