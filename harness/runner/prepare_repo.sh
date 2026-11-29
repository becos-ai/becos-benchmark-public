#!/usr/bin/env bash
# Prepare the task repository inside its container before the agent starts (PLAN_prereqs.md P4).
#   prepare_repo.sh <repo_path> <base_commit> <origin_url>
# - checks out base_commit on a single branch; tracked files reset to it
# - keeps untracked files the image provides (prebuilt environments) but hides them from `git add`
#   via .git/info/exclude, so the extracted patch only contains the agent's changes
# - removes every other ref, tag, remote, stash and reflog, then prunes unreachable objects:
#   nothing after base_commit stays reachable through git
# - sets origin to the upstream URL so becos sees the same repository key on every task of a chain
# Writes a JSON report to stdout; exits non-zero if a check fails.
set -euo pipefail
REPO="$1"; BASE="$2"; ORIGIN="$3"
cd "$REPO"
git config --global --add safe.directory "$REPO" >/dev/null 2>&1 || true
git config --global user.email "bench@localhost"; git config --global user.name "bench"
[[ -f .git/shallow ]] && SHALLOW=1 || SHALLOW=0

git cat-file -e "$BASE^{commit}"
git checkout -q -f "$BASE"
git reset -q --hard "$BASE"
git checkout -q -B bench-base "$BASE"

# Hide the image's untracked files from the agent's patch.
mkdir -p .git/info
PRE_UNTRACKED=$(git -c core.quotePath=false ls-files --others --exclude-standard | wc -l | tr -d ' ')
git -c core.quotePath=false ls-files --others --exclude-standard | sed 's|^|/|' >> .git/info/exclude

# Drop everything that could reach the future.
git for-each-ref --format='%(refname)' | while read -r ref; do
  [[ "$ref" == "refs/heads/bench-base" ]] || git update-ref -d "$ref"
done
for r in $(git remote); do git remote remove "$r"; done
git remote add origin "$ORIGIN"
git stash clear 2>/dev/null || true
rm -f .git/FETCH_HEAD .git/ORIG_HEAD .git/MERGE_HEAD .git/packed-refs.bak
git reflog expire --expire=now --all
git -c gc.auto=0 gc -q --prune=now

# Checks.
HEAD_NOW="$(git rev-parse HEAD)"
[[ "$HEAD_NOW" == "$BASE" ]] || { echo "HEAD $HEAD_NOW != $BASE" >&2; exit 3; }
ALL=$(git rev-list --all | wc -l | tr -d ' '); FROM_HEAD=$(git rev-list HEAD | wc -l | tr -d ' ')
[[ "$ALL" == "$FROM_HEAD" ]] || { echo "commits not reachable from HEAD remain ($ALL vs $FROM_HEAD)" >&2; exit 4; }
UNREACHABLE=$(git fsck --unreachable --no-reflogs 2>/dev/null | grep -c '^unreachable commit' || true)
[[ "$UNREACHABLE" == "0" ]] || { echo "$UNREACHABLE unreachable commits remain" >&2; exit 5; }
DIRTY=$(git status --porcelain | wc -l | tr -d ' ')
printf '{"head":"%s","commits":%s,"shallow":%s,"pre_untracked_hidden":%s,"dirty_after":%s}\n' \
  "$HEAD_NOW" "$ALL" "$SHALLOW" "$PRE_UNTRACKED" "$DIRTY"
