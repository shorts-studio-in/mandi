#!/usr/bin/env bash
# Runs from cron on the Oracle server: fetch prices, check the site builds, push the data.
# Cloudflare rebuilds the site on every push.
set -euo pipefail
cd "$HOME/mandi"
set -a; . "$HOME/mandi.env"; set +a
[ -n "${DATAGOV_KEY:-}" ] || { echo "DATAGOV_KEY is empty in ~/mandi.env"; exit 1; }
echo "== $(date '+%F %T')"
git pull -q --rebase origin main
python3 fetch.py
python3 build.py > /dev/null
git add data unmapped.json
if git diff --cached --quiet; then echo "no change"; exit 0; fi
git commit -q -m "Prices $(python3 -c 'import json;print(json.load(open("data/latest.json"))["date"])') (Oracle)"
git push -q origin HEAD:main
echo "pushed"
