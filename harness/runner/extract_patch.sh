#!/usr/bin/env bash
# Print the agent's changes relative to base_commit as a git diff (SWE-bench model_patch).
#   extract_patch.sh <repo_path> <base_commit>
# Includes new files; image-provided untracked files were excluded by prepare_repo.sh.
set -euo pipefail
REPO="$1"; BASE="$2"
cd "$REPO"
git add -A >/dev/null 2>&1
git diff --cached --no-color --no-ext-diff "$BASE"
git reset -q >/dev/null 2>&1 || true
