#!/bin/bash
# Collects once. While the market is open it then repeats every 5 minutes.
# Usage: loop.sh <data folder>   (needs GITHUB_TOKEN and GITHUB_REPOSITORY)
set -u
here=$(cd "$(dirname "$0")" && pwd)
out=$1
started=$(date +%s)
cd "$out" || exit 1
git init -q -b data
git config user.name 'price-collector'
git config user.email '41898282+github-actions[bot]@users.noreply.github.com'
remote="https://x-access-token:${GITHUB_TOKEN}@github.com/${GITHUB_REPOSITORY}.git"
git commit -q --allow-empty -m start

save() { # always one commit, so the repository stays small
  git add -A
  git commit -q --amend -m "Prices and news $(date -u +%FT%H:%MZ)"
  for n in 1 2 3; do git push -q --force "$remote" data && return 0; sleep 5; done
  echo 'could not save this round'; return 1
}

ok=0
while true; do
  round=$(date +%s)
  if python3 -u "$here/collect.py" . && save; then ok=1; fi
  # Carry on only during market hours (9:10 am to 3:36 pm IST, Monday to Friday)
  now=$(TZ=Asia/Kolkata date +%H%M); day=$(TZ=Asia/Kolkata date +%u)
  if [ "$day" -gt 5 ] || [ "$now" -lt 0910 ] || [ "$now" -gt 1536 ]; then break; fi
  # Market holiday: no price from today well after opening time
  if [ "$now" -gt 0945 ] && ! python3 "$here/traded_today.py" quotes.json; then echo 'market closed today'; break; fi
  # One job may run for 6 hours at most; the next scheduled one takes over
  if [ $(( $(date +%s) - started )) -gt 19200 ]; then break; fi
  wait=$(( 300 - ($(date +%s) - round) )); [ "$wait" -gt 0 ] && sleep "$wait"
done
[ "$ok" = 1 ]
