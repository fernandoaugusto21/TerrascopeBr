#!/usr/bin/env bash
# Open the release pull requests, develop into main, of the four Terrascope repositories.
#   promote.sh <version> [--dry-run]      e.g. promote.sh 0.23.3
# <version> is the title of the milestone in each repository. A repository whose develop has
# nothing new is skipped. Each pull request joins the milestone, which holds the release until the
# last one is merged, and closes the milestone's open issues. Nothing is merged here: merge them
# in the order printed, each after its checks pass (docs/RELEASING.md, "Branches").
# Needs gh, logged in to an account that can write to the four repositories.
set -euo pipefail
version=${1:?usage: promote.sh <version> [--dry-run]}
dry=${2:-}
[[ "$version" =~ ^0\.[0-9]+(\.[0-9]+)?$ ]] || { echo "not a version like 0.23.3: $version" >&2; exit 2; }
owner=${OWNER:-fernandoaugusto21}

ready=()
for name in Terrascope TerrascopeBrCore TerrascopeRmsp TerrascopeBr; do   # the order of the dependencies
  repo="$owner/$name"
  ahead=$(gh api "repos/$repo/compare/main...develop" --jq .ahead_by)
  if [ "$ahead" = 0 ]; then echo "$name: develop has nothing new"; continue; fi
  waiting=$(gh pr list -R "$repo" --base develop --search "milestone:$version" --json number --jq 'map("#\(.number)") | join(" ")')
  if [ -n "$waiting" ]; then echo "$name: still open into develop: $waiting" >&2; exit 1; fi
  ready+=("$name")
done
[ ${#ready[@]} -gt 0 ] || { echo "nothing to release"; exit 0; }

for name in "${ready[@]}"; do
  repo="$owner/$name"
  open=$(gh pr list -R "$repo" --base main --head develop --json url --jq '.[0].url // ""')
  if [ -n "$open" ]; then echo "$name: $open (already open)"; continue; fi
  closes=$(gh issue list -R "$repo" --milestone "$version" --state open --limit 100 --json number --jq '.[] | "Closes #\(.number)"' 2>/dev/null || true)
  if [ "$dry" = "--dry-run" ]; then
    echo "$name: would open Release $version. ${closes//$'\n'/, }"
    continue
  fi
  number=$(gh api "repos/$repo/milestones?state=all&per_page=100" --jq "map(select(.title == \"$version\"))[0].number // \"\"")
  [ -n "$number" ] || gh api "repos/$repo/milestones" -f "title=$version" --silent
  url=$(gh pr create -R "$repo" --base main --head develop --milestone "$version" --title "Release $version" \
    --body "develop into main for the release $version."$'\n\n'"$closes")
  echo "$name: $url"
done
