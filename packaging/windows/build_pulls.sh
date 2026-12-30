#!/usr/bin/env bash
# build_pulls.sh RELEASES_JSON OUT_JSON
#
# Writes to OUT_JSON the pull requests in this build and not in the previous release's, as a JSON list
# of {"repo", "number", "title", "branch", "head_repo", "body", "url", "milestone"} (milestone: its title, or null):
# core, TerrascopeBrCore, this plugin, TerrascopeRmsp, each in merge order. RELEASES_JSON is
# `gh release list --json name,tagName`. Used by the milestone gate (names job) and by the release name
# (publish job), so both see the same pull requests.
#
# Environment: GH_TOKEN, CORE_REPO, BRCORE_REPO, REPO (this repository), RMSP_REPO, and the commits of
# the build: CORE_SHA, BRCORE_SHA, BR_SHA, RMSP_SHA.
set -euo pipefail
script="$(dirname "$0")/release_name.py"
releases=$1
out=$2
fields='{repo: $repo, number, title, branch: .head.ref, head_repo: .head.repo.full_name, body, url: .html_url, milestone: .milestone.title}'
previous=$(python3 "$script" previous --releases "$releases")
if [ -z "$previous" ]; then
  echo "[]" > "$out"
  exit 0
fi
messages=$(mktemp)
# "-" for a package the previous tag does not name (a release made before the split).
read -r previous_core previous_br previous_brcore previous_rmsp <<< "$previous"
for pair in "$CORE_REPO $previous_core $CORE_SHA" "$BRCORE_REPO $previous_brcore $BRCORE_SHA" \
            "$REPO $previous_br $BR_SHA" "$RMSP_REPO $previous_rmsp $RMSP_SHA"; do
  read -r repo base head <<< "$pair"
  if [ "$base" = "-" ]; then
    # No previous build of this package (its first release): the pull requests merged into its
    # main, oldest first. Not its commit history: a repository split out of another one keeps
    # that one's "Merge pull request #N" messages, whose numbers are not its own.
    gh api "repos/$repo/pulls?state=closed&base=main&sort=created&direction=asc&per_page=100" \
      --jq ".[] | select(.merged_at) | ${fields//\$repo/\"$repo\"}"
    continue
  fi
  gh api "repos/$repo/compare/$base...$head" --jq '[.commits[].commit.message]' > "$messages"
  for number in $(python3 "$script" pulls --messages "$messages"); do
    gh api "repos/$repo/pulls/$number" --jq "${fields//\$repo/\"$repo\"}"
  done
done | jq -s . > "$out"
