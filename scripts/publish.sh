#!/usr/bin/env bash
# Commit ./pub as a single orphan commit and force-push it to equities-data,
# so the branch never grows long. History lives inside data/equities/history/*.jsonl.
set -euo pipefail
url="https://x-access-token:${GH_TOKEN}@github.com/${GITHUB_REPOSITORY}.git"
cd pub
[ -d .git ] || git init --quiet
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
cat > README.md <<'MD'
# equities-data

Data written by the `equities` workflow in StRicch/saints-equities (main branch).
This branch is replaced by one fresh commit on every run. Files are in `data/equities/`.
MD
git checkout --quiet --orphan "publish-$$"
git add -A
git commit --quiet -m "data: equities $(date -u +%Y-%m-%dT%H:%M:%SZ)"
git push --quiet --force "$url" "HEAD:refs/heads/equities-data"
echo "Published $(git ls-files | wc -l) files to equities-data"
