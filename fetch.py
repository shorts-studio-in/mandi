#!/usr/bin/env python3
"""Fetch today's mandi prices from data.gov.in (Agmarknet) and save them.

Runs in GitHub Actions (see .github/workflows/fetch.yml). Needs the secret DATAGOV_KEY.
Writes:
  data/latest.json          all-India rows of the newest arrival date (compact arrays)
  data/days/YYYY-MM-DD.json  rows for the states we publish, one file per arrival date (kept 120 days)
Safety: if the API returns too little, nothing is overwritten and the job fails loudly.
"""
import json, os, sys, time, glob, datetime, urllib.request, urllib.parse

RES = "9ef84268-d588-465a-a308-a864a43d0070"
API = f"https://api.data.gov.in/resource/{RES}"
KEY = os.environ.get("DATAGOV_KEY", "").strip()
HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
STATES = json.load(open(os.path.join(HERE, "config.json"), encoding="utf8"))["states"]
KEEP_DAYS = 120
PAGE = int(os.environ.get("DATAGOV_PAGE", "500"))
UA = "Mozilla/5.0 (X11; Linux x86_64) mandi-bhav/1.0 (+https://github.com/shorts-studio-in/mandi)"
MIN_ROWS = 1500  # an all-India day is normally 10,000-20,000 rows

def get(offset, limit):
    q = urllib.parse.urlencode({"api-key": KEY, "format": "json", "limit": limit, "offset": offset})
    for attempt in range(6):
        try:
            req = urllib.request.Request(f"{API}?{q}", headers={"User-Agent": UA, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=120) as r:
                return json.load(r)
        except Exception as e:
            wait = 5 * (attempt + 1)
            print(f"offset {offset}: {e}; retry in {wait}s", file=sys.stderr, flush=True)
            time.sleep(wait)
    raise SystemExit(f"API failed at offset {offset}")

def num(v):
    try:
        f = float(v)
        return int(f) if f == int(f) else round(f, 2)
    except (TypeError, ValueError):
        return None

def main():
    if not KEY:
        raise SystemExit("DATAGOV_KEY is not set")
    first = get(0, PAGE)
    total = int(first.get("total") or 0)
    recs = list(first.get("records") or [])
    step = PAGE
    while len(recs) < total:
        page = get(len(recs), step).get("records") or []
        if not page:
            break
        recs += page
        print(f"  {len(recs)}/{total}", flush=True)
        time.sleep(0.4)
    print(f"API total {total}, fetched {len(recs)}")
    if len(recs) < MIN_ROWS:
        raise SystemExit(f"only {len(recs)} rows; keeping yesterday's data")

    rows, bad = [], 0
    for r in recs:
        mn, mx, md = num(r.get("min_price")), num(r.get("max_price")), num(r.get("modal_price"))
        try:
            d = datetime.datetime.strptime(r["arrival_date"], "%d/%m/%Y").date().isoformat()
        except Exception:
            bad += 1; continue
        if not md or md <= 0 or mn is None or mx is None or mn > mx * 1.001 or not (mn * 0.999 <= md <= mx * 1.001):
            bad += 1; continue  # skip impossible rows instead of showing them
        rows.append([d, r.get("state", "").strip(), r.get("district", "").strip(), r.get("market", "").strip(),
                     r.get("commodity", "").strip(), r.get("variety", "").strip(), r.get("grade", "").strip(), mn, mx, md])
    print(f"kept {len(rows)}, skipped {bad} invalid")

    latest = max(r[0] for r in rows)
    day_rows = [r for r in rows if r[0] == latest]
    os.makedirs(os.path.join(DATA, "days"), exist_ok=True)
    json.dump({"date": latest, "fetched": datetime.datetime.utcnow().isoformat(timespec="seconds") + "Z",
               "rows": day_rows}, open(os.path.join(DATA, "latest.json"), "w", encoding="utf8"), ensure_ascii=False, separators=(",", ":"))

    # history per arrival date, only for published states
    by = {}
    for r in rows:
        if r[1] in STATES:
            by.setdefault(r[0], []).append(r[1:])  # [state, district, market, commodity, variety, grade, min, max, modal]
    for d, rr in by.items():
        json.dump(rr, open(os.path.join(DATA, "days", d + ".json"), "w", encoding="utf8"), ensure_ascii=False, separators=(",", ":"))
    cutoff = (datetime.date.fromisoformat(latest) - datetime.timedelta(days=KEEP_DAYS)).isoformat()
    for f in glob.glob(os.path.join(DATA, "days", "*.json")):
        if os.path.basename(f)[:10] < cutoff:
            os.remove(f)
    print(f"latest {latest}: {len(day_rows)} rows all-India, {sum(len(v) for v in by.values())} in published states")

if __name__ == "__main__":
    main()
