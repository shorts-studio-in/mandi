#!/usr/bin/env bash
# Runs from cron on the Oracle server: fetch prices, check the site builds, push the data.
# Cloudflare rebuilds the site on every push.
set -euo pipefail
exec 9>/tmp/mandi-fetch.lock
flock -n 9 || { echo "another fetch is running"; exit 0; }
cd "$HOME/mandi"
set -a; . "$HOME/mandi.env"; set +a
[ -n "${DATAGOV_KEY:-}" ] || { echo "DATAGOV_KEY is empty in ~/mandi.env"; exit 1; }
echo "== $(date '+%F %T')"
git checkout -q -- unmapped.json 2>/dev/null || true   # written by every build; never commit the server's copy
git pull -q --rebase --autostash origin main            # keeps data a failed earlier run fetched but did not push
python3 fetch.py
python3 -m py_compile build.py fetch.py && python3 test/check.py > /dev/null
git add data
if git diff --cached --quiet; then echo "no change"; exit 0; fi
git commit -q -m "Prices $(python3 -c 'import json;print(json.load(open("data/latest.json"))["date"])') (Oracle)"
git push -q origin HEAD:main
echo "pushed"
