#!/bin/bash
# Refresh the Workday-based companies from this computer and push the result.
# GitHub's servers are rate-limited by those career sites; a home connection usually is not.
# Meant to be run by launchd from a clone outside ~/Documents (see README).
set -u
export PATH="$HOME/miniconda3/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
cd "$(dirname "$0")" || exit 1
echo "=== $(date '+%Y-%m-%d %H:%M:%S') ==="
git fetch -q origin && git reset -q --hard origin/main || { echo "git sync failed"; exit 1; }
python3 scrape.py --types workday || { echo "scrape failed"; exit 1; }
git add docs/jobs.json
if git diff --cached --quiet; then echo "no change"; exit 0; fi
git -c user.name="job-alert (local)" -c user.email="job-alert@users.noreply.github.com" commit -q -m "Update job list (local, Workday sources)"
git push -q origin HEAD:main && echo "pushed" || { echo "push failed (remote changed meanwhile); will retry next run"; git reset -q --hard origin/main; }
