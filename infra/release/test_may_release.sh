#!/usr/bin/env bash
# may_release.sh against a small repository and a pretended GitHub.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

# gh answers what the test wrote for this workflow, and fails like the real one without network.
mkdir "$work/bin"
cat > "$work/bin/gh" <<'GH'
#!/usr/bin/env bash
workflow="$(grep -o '[a-z]*\.yml' <<< "$*")"
cat "$ANSWERS/$workflow" 2>/dev/null || exit 1
GH
chmod +x "$work/bin/gh"
export PATH="$work/bin:$PATH" ANSWERS="$work" GITHUB_REPOSITORY=owner/name

git init -q -b main "$work/origin"
cd "$work/origin"
git config user.email test@example.com
git config user.name Test
save() { git commit -q --allow-empty -m "$1"; git rev-parse HEAD; }
older="$(save older)"
live="$(save live)"
git branch live
next="$(save next)"
newest="$(save newest)"
git checkout -q -b other live
elsewhere="$(save elsewhere)"
git checkout -q main
git clone -q "$work/origin" "$work/clone"
cd "$work/clone"

failed=0
expect() { # name, yes or no, commit
  local got=yes
  : > "$work/output"
  GITHUB_OUTPUT="$work/output" "$here/may_release.sh" "$3" >"$work/said" 2>&1 || got=no
  [[ "$got" == yes ]] || [[ ! -s "$work/output" ]] || got="no, but it named a commit"
  if [[ "$got" == "$2" ]]; then echo "ok    $1"; else echo "WRONG $1: $got"; cat "$work/said"; failed=1; fi
}
says() { echo "$1" > "$work/ci.yml"; echo "$2" > "$work/staging.yml"; }

says success success
expect "a commit that passed" yes "$next"
expect "the newest one, when none is given" yes ""
grep -q "commit=$newest" "$work/output" || { echo "WRONG: not the newest"; failed=1; }
expect "what is live already" no "$live"
expect "older than live" no "$older"
expect "on another branch" no "$elsewhere"
expect "a short name" no "${next:0:12}"
expect "a branch's name" no main
expect "an option" no "--help"
expect "a commit that doesn't exist" no 0123456789012345678901234567890123456789
says success failure;      expect "staging failed" no "$next"
says success in_progress;  expect "staging still runs" no "$next"
says success "never ran";  expect "staging never ran" no "$next"
says success cancelled;    expect "staging was cancelled" no "$next"
says failure success;      expect "CI failed" no "$next"
rm "$work/ci.yml";         expect "GitHub doesn't answer" no "$next"
exit "$failed"
