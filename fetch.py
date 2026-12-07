#!/usr/bin/env python3
"""Fetch mandi prices from data.gov.in (Agmarknet) and save them.

Runs on the Oracle server (India IP) twice a day; see server/fetch.sh. Needs DATAGOV_KEY.
Two government datasets, both from Agmarknet:
  - "current daily price" (RES_TODAY): only the newest arrival date, all India
  - "variety-wise daily market prices" (RES_DATE): any arrival date, so it also catches
    late reports (e.g. most of Karnataka) and lets us backfill history
Writes:
  data/latest.json            newest all-India rows + fetch time
  data/days/YYYY-MM-DD.json   rows for published states, one file per arrival date (kept 120 days)
  data/backfill.json          dates already fetched from RES_DATE, with row counts
Rows in a day file are merged, never thrown away, so one bad answer cannot wipe a day.
"""
import json, os, sys, time, glob, datetime, urllib.request, urllib.parse

RES_TODAY = "9ef84268-d588-465a-a308-a864a43d0070"
RES_DATE = "35985678-0d79-46b4-9ed6-6f13308a1d24"
KEY = os.environ.get("DATAGOV_KEY", "").strip()
HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
STATES = json.load(open(os.path.join(HERE, "config.json"), encoding="utf8"))["states"]
KEEP_DAYS = 120
PAGE = int(os.environ.get("DATAGOV_PAGE", "500"))
RECENT = int(os.environ.get("MANDI_RECENT_DAYS", "3"))       # re-check the last N dates every run (late reports)
BACKFILL = int(os.environ.get("MANDI_BACKFILL_DAYS", "6"))   # older dates to fill per run
UA = "Mozilla/5.0 (X11; Linux x86_64) mandi-bhav/1.0 (+https://github.com/shorts-studio-in/mandi)"
MIN_ROWS = 1500  # an all-India day from RES_TODAY is normally 7,000-20,000 rows
IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))


def get(res, offset, limit, filters=None):
    q = {"api-key": KEY, "format": "json", "limit": limit, "offset": offset}
    for k, v in (filters or {}).items():
        q[f"filters[{k}]"] = v
    url = f"https://api.data.gov.in/resource/{res}?{urllib.parse.urlencode(q)}"
    for attempt in range(6):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=120) as r:
                return json.load(r)
        except Exception as e:
            wait = 5 * (attempt + 1)
            print(f"  offset {offset}: {e}; retry in {wait}s", file=sys.stderr, flush=True)
            time.sleep(wait)
    raise RuntimeError(f"API failed at offset {offset}")


def get_all(res, filters=None, label=""):
    first = get(res, 0, PAGE, filters)
    total = int(first.get("total") or 0)
    recs = list(first.get("records") or [])
    while len(recs) < total:
        page = get(res, len(recs), PAGE, filters).get("records") or []
        if not page:
            break
        recs += page
        print(f"  {label}{len(recs)}/{total}", flush=True)
        time.sleep(0.4)
    return total, recs


def num(v):
    try:
        f = float(v)
        return int(f) if f == int(f) else round(f, 2)
    except (TypeError, ValueError):
        return None


def clean(recs):
    """API records (either dataset; field names differ in case) -> [date, state, district, market, commodity, variety, grade, min, max, modal]."""
    rows, bad = [], 0
    for r in recs:
        g = {k.lower(): v for k, v in r.items()}
        mn, mx, md = num(g.get("min_price")), num(g.get("max_price")), num(g.get("modal_price"))
        try:
            d = datetime.datetime.strptime(str(g["arrival_date"]).strip()[:10], "%d/%m/%Y").date().isoformat()
        except Exception:
            bad += 1; continue
        if not md or md < 20 or mn is None or mx is None or mn > mx * 1.001 or not (mn * 0.999 <= md <= mx * 1.001):
            bad += 1; continue  # skip impossible rows (and per-bunch prices under ₹20/quintal) instead of showing them
        s = lambda k: str(g.get(k) or "").strip()
        rows.append([d, s("state"), s("district"), s("market"), s("commodity"), s("variety"), s("grade"), mn, mx, md])
    return rows, bad


def merge_days(rows):
    """Add rows to data/days/<date>.json (published states only); same mandi/crop/variety/grade is replaced."""
    by = {}
    for r in rows:
        if r[1] in STATES:
            by.setdefault(r[0], []).append(r[1:])
    os.makedirs(os.path.join(DATA, "days"), exist_ok=True)
    added = 0
    for d, rr in by.items():
        p = os.path.join(DATA, "days", d + ".json")
        cur = json.load(open(p, encoding="utf8")) if os.path.exists(p) else []
        m = {tuple(x[:6]): x for x in cur}
        before = len(m)
        for x in rr: m[tuple(x[:6])] = x
        added += len(m) - before
        json.dump(sorted(m.values()), open(p, "w", encoding="utf8"), ensure_ascii=False, separators=(",", ":"))
    return by, added


def fetch_date(d):
    """All-India rows of one arrival date from the date-wise dataset."""
    _, recs = get_all(RES_DATE, {"Arrival_Date": d.strftime("%d/%m/%Y")}, label=f"{d} ")
    rows, bad = clean(recs)
    return rows


def main():
    if not KEY:
        raise SystemExit("DATAGOV_KEY is not set")
    now = datetime.datetime.now(IST)
    today = now.date()
    failures = 0

    # 1. newest day, all India
    try:
        total, recs = get_all(RES_TODAY)
        rows, bad = clean(recs)
        print(f"today-feed: API total {total}, kept {len(rows)}, skipped {bad}")
        if len(rows) >= MIN_ROWS:
            latest = max(r[0] for r in rows)
            day_rows = [r for r in rows if r[0] == latest]
            json.dump({"date": latest, "fetched": datetime.datetime.utcnow().isoformat(timespec="seconds") + "Z", "rows": day_rows},
                      open(os.path.join(DATA, "latest.json"), "w", encoding="utf8"), ensure_ascii=False, separators=(",", ":"))
            _, added = merge_days(rows)
            print(f"today-feed: latest {latest}, {added} new rows in published states")
        else:
            print(f"today-feed: only {len(rows)} rows; not used this time")
    except RuntimeError as e:
        failures += 1
        print(f"today-feed failed: {e}")

    # 2. date-wise feed: recent dates (late reports) + some older dates (history)
    bf_path = os.path.join(DATA, "backfill.json")
    done = json.load(open(bf_path)) if os.path.exists(bf_path) else {}
    recent = [today - datetime.timedelta(days=i) for i in range(RECENT)]
    older = [today - datetime.timedelta(days=i) for i in range(RECENT, KEEP_DAYS)]
    todo = recent + [d for d in older if d.isoformat() not in done][:BACKFILL]
    for d in todo:
        try:
            rows = fetch_date(d)
        except RuntimeError as e:
            failures += 1
            print(f"date-feed {d}: failed ({e})")
            continue
        _, added = merge_days(rows)
        done[d.isoformat()] = len(rows)
        print(f"date-feed {d}: {len(rows)} rows all-India, {added} new rows in published states", flush=True)
        json.dump(done, open(bf_path, "w"), indent=0, sort_keys=True)

    # the "updated" time on the site = this run, whenever any data came in
    lp = os.path.join(DATA, "latest.json")
    if os.path.exists(lp) and failures < len(todo) + 1:
        lj = json.load(open(lp, encoding="utf8"))
        lj["fetched"] = datetime.datetime.utcnow().isoformat(timespec="seconds") + "Z"
        json.dump(lj, open(lp, "w", encoding="utf8"), ensure_ascii=False, separators=(",", ":"))

    # keep 120 days
    newest = max([os.path.basename(f)[:10] for f in glob.glob(os.path.join(DATA, "days", "*.json"))] or [today.isoformat()])
    cutoff = (datetime.date.fromisoformat(newest) - datetime.timedelta(days=KEEP_DAYS)).isoformat()
    for f in glob.glob(os.path.join(DATA, "days", "*.json")):
        if os.path.basename(f)[:10] < cutoff:
            os.remove(f)
    if failures and failures >= len(todo) + 1:
        raise SystemExit("every request failed")


if __name__ == "__main__":
    main()
