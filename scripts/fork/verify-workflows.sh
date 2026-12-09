#!/usr/bin/env bash
# Verify the fork workflows (S22):
#   - every external action is pinned by a full 40-character commit SHA;
#   - each workflow declares a top-level `permissions:` with `contents: read`;
#   - no `pull_request_target` trigger.
# fork-ci.yml must also stay read-only: no write permission anywhere.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"

status=0

fail() {
  echo "ERROR: $*" >&2
  status=1
}

mapfile -t workflows < <(find .github/workflows -maxdepth 1 -type f -name 'fork-*.yml' | sort)
if [[ ${#workflows[@]} -eq 0 ]]; then
  echo "No fork-*.yml workflows found." >&2
  exit 1
fi

for file in "${workflows[@]}"; do
  # 1. Actions must be pinned by a full 40-hex commit SHA.
  while IFS= read -r line; do
    ref="${line#*uses:}"
    ref="${ref%%#*}"
    ref="$(echo "$ref" | tr -d '[:space:]"')"
    [[ -z "$ref" ]] && continue
    [[ "$ref" == ./* ]] && continue
    if [[ ! "$ref" =~ ^[^@]+@[0-9a-f]{40}$ ]]; then
      fail "$file: action not pinned by SHA: $ref"
    fi
  done < <(grep -E '^[[:space:]]*(-[[:space:]]*)?uses:' "$file" || true)

  # 2. Top-level permissions must declare contents: read.
  if ! grep -Eq '^permissions:' "$file"; then
    fail "$file: missing top-level permissions block"
  fi
  if ! grep -Eq '^[[:space:]]+contents:[[:space:]]*read[[:space:]]*$' "$file"; then
    fail "$file: missing top-level 'contents: read'"
  fi

  # 3. No pull_request_target trigger.
  if grep -Eq 'pull_request_target' "$file"; then
    fail "$file: pull_request_target is not allowed"
  fi
done

# 4. fork-ci.yml must be read-only.
ci=".github/workflows/fork-ci.yml"
if [[ -f "$ci" ]]; then
  if grep -Eq 'contents:[[:space:]]*write|write-all|pull-requests:[[:space:]]*write' "$ci"; then
    fail "$ci: write permission found; fork-ci must be read-only"
  fi
fi

if [[ $status -ne 0 ]]; then
  echo "Workflow verification failed." >&2
  exit 1
fi

echo "All fork workflows verified."
