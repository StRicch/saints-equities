#!/usr/bin/env bash
# Copy the current equities-data branch into ./pub so previous files and history are kept.
set -euo pipefail
url="https://x-access-token:${GH_TOKEN}@github.com/${GITHUB_REPOSITORY}.git"
rm -rf pub
if git ls-remote --exit-code --heads "$url" equities-data >/dev/null 2>&1; then
  git clone --quiet --depth 1 --branch equities-data --single-branch "$url" pub
  echo "Loaded previous data: $(find pub/data -type f | wc -l) files"
else
  mkdir -p pub/data/equities
  echo "No equities-data branch yet: starting fresh"
fi
