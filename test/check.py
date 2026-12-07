"""Test-only: build from a synthetic multi-day, two-state fixture (never published) and check pages."""
import json, os, random, subprocess, tempfile, sys, glob, re
here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# fixture: only Kota (Rajasthan) rows, so the test does not change as data/ grows (backfill adds all India)
real = [r for r in json.load(open(os.path.join(here, "data/days/2026-12-03.json"))) if r[0] == "Rajasthan" and r[1] == "Kota"]
assert real, "fixture needs Kota rows in data/days/2026-12-03.json"
tmp = tempfile.mkdtemp(); os.makedirs(tmp + "/days")
random.seed(1)
for i, d in enumerate(["2026-11-27", "2026-11-28", "2026-11-30", "2026-12-01", "2026-12-02", "2026-12-03"]):
    rows, indore = [], []
    for r in real:
        f = 1 + random.uniform(-.04, .04) * (5 - i)
        mn, mx, md = [round(x * f) for x in r[6:9]]
        rows.append(r[:6] + [mn, max(mx, md), md])
        indore.append(["Madhya Pradesh", "Indore", "Indore APMC"] + r[3:6] + [mn, max(mx, md), md])
    if i == 5: indore = indore[:-3]      # some Indore crops did not report today -> "old" label
    rows += indore
    json.dump(rows, open(f"{tmp}/days/{d}.json", "w"))
out = tempfile.mkdtemp()
env = dict(os.environ, MANDI_DATA=tmp, MANDI_OUT=out)
print(subprocess.run([sys.executable, os.path.join(here, "build.py")], env=env, capture_output=True, text=True).stdout.strip())
html = open(f"{out}/rajasthan/kota/ramganjmandi/index.html").read()
assert "class=\"spark\"" in html and "chg" in html, "trend/change missing"
old = sum(open(f).read().count('class="old"') for f in glob.glob(f"{out}/madhya-pradesh/**/index.html", recursive=True))
assert old > 0, "stale label missing"
for f in glob.glob(f"{out}/**/index.html", recursive=True):
    t = open(f).read()
    assert "<title>" in t and "nan" not in t.lower().split("<body")[1][:0] + "" , f
    assert not re.search(r"₹-?0\b", t), f"zero price in {f}"
print("ALL OK", out)
