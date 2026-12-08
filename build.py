#!/usr/bin/env python3
"""Build the static mandi-price site from data/days/*.json into site/.

Every page is built twice: Hindi at the root, English under /en/ (same paths after the prefix).
Pages:
  /                              home: key crops today, states
  /<state>/                      state: districts, crops in the state
  /<state>/<district>/           district: where-to-sell comparison + all rates
  /<state>/<district>/<mandi>/   mandi: every crop, change since last report, 15-report trend
  /bhav/<crop>/                  crop, all states
  /bhav/<crop>/<state>/          crop in one state, every mandi ranked
Only real rows from Agmarknet are shown. A mandi's row is "current" if reported in the last WINDOW days.
"""
import json, os, re, glob, shutil, datetime, statistics, html, sys
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("MANDI_DATA", os.path.join(HERE, "data"))
OUT = os.environ.get("MANDI_OUT", os.path.join(HERE, "site"))
CFG = json.load(open(os.path.join(HERE, "config.json"), encoding="utf8"))
NM = json.load(open(os.path.join(HERE, "names.json"), encoding="utf8"))
MSP = json.load(open(os.path.join(HERE, "msp.json"), encoding="utf8"))
BASE = CFG["base"].rstrip("/")
NAMES = {"hi": (CFG["name"], CFG["short"]), "en": (CFG.get("name_en", "Today's Mandi Prices"), CFG.get("short_en", "Mandi Prices"))}
LANG, P = "hi", ""          # set per build pass: language and URL prefix
NAME, SHORT = NAMES["hi"]
WINDOW = 21          # days a report stays "current"
TREND = 15           # reports shown in a trend line
HIST = 60            # reports kept for the crop x mandi history chart
VER = datetime.date.today().strftime("%Y%m%d")
E = lambda s: html.escape(str(s), quote=True)
MONTHS = ["जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर"]
DAYS = ["सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार"]
MONTHS_EN = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]
DAYS_EN = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]

CAT = {os.path.basename(f)[:-5]: json.load(open(f, encoding="utf8")) for f in sorted(glob.glob(os.path.join(HERE, "i18n", "*.json")))}
LANGS = ["hi", "en"] + sorted(CAT)            # hi = site root, others under /<code>/
# Regional languages cover their own state only (keeps the site under Cloudflare's 20,000-file limit):
# /kn/ has the home, crop and MSP pages plus every Karnataka page, built from Karnataka rows.
REGION = {"kn": "karnataka"}
BUILT = {}                                      # regional lang -> set of language-neutral paths it has
has_page = lambda l, path: l not in REGION or l == LANG or path in BUILT.get(l, ()) or path == "/__PATH__/"
LABEL = {"hi": "हिंदी", "en": "English", **{k: v["label"] for k, v in CAT.items()}}
LOCALE = {"hi": "hi_IN", "en": "en_IN", **{k: v["locale"] for k, v in CAT.items()}}
FONT_EXTRA = {"kn": "&family=Noto+Sans+Kannada:wght@400;600;800", "ta": "&family=Noto+Sans+Tamil:wght@400;600;800", "te": "&family=Noto+Sans+Telugu:wght@400;600;800"}
pfx = lambda lang: "" if lang == "hi" else "/" + lang

def C(key, default=None):   # catalogue value for the current (non hi/en) language
    return CAT.get(LANG, {}).get(key, default)

def T(hi, en, key=None, args=()):  # pick the text for the current language
    if LANG == "hi": return hi
    if LANG == "en" or key is None: return en
    tr = CAT[LANG]["ui"].get(key)
    return tr.format(*args) if tr else en
unmapped = defaultdict(set)

def hdate(iso, wd=False):
    d = datetime.date.fromisoformat(iso)
    M, D = (MONTHS, DAYS) if LANG == "hi" else (C("months", MONTHS_EN), C("days", DAYS_EN))
    s = f"{d.day} {M[d.month - 1]} {d.year}"
    return f"{D[d.weekday()]}, {s}" if wd else s

def sdate(iso):
    d = datetime.date.fromisoformat(iso)
    return f"{d.day} {(MONTHS if LANG == 'hi' else C('months', MONTHS_EN))[d.month - 1]}"

def inr(n):
    n = round(n)
    s = str(abs(n))
    if len(s) > 3:
        s = _grp(s[:-3]) + "," + s[-3:]
    return ("-" if n < 0 else "") + "₹" + s

def _grp(h):  # Indian grouping for the part above thousands
    out = []
    while len(h) > 2:
        out.insert(0, h[-2:]); h = h[:-2]
    if h: out.insert(0, h)
    return ",".join(out)

def slug(s):
    s = re.sub(r"\((f&v|f & v)\)", " fv ", s.lower())
    s = re.sub(r"\bapmc\b|\buzhavar sandhai\b", "", s)
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-") or "x"

SKIP_PAREN = {"whole", "common", "dhan", "raw", "with husk", "split", "f&v"}
def crop_en(c):
    base = re.sub(r"\(.*?\)", "", c).strip() or c
    first = re.findall(r"\((.*?)\)", c)
    extra = next((x for x in first if x.strip().lower() not in SKIP_PAREN and x.strip().lower() not in base.lower()), "")
    return f"{base} ({extra.strip()})" if extra and len(extra) < 28 else base

def crop_name(c):
    if c in NM["crops"]: return NM["crops"][c]
    unmapped["crops"].add(c)
    base = re.sub(r"\(.*?\)", "", c).strip() or c
    return [base, slug(base)]

def dist_name(d):
    if d in NM["districts"]: return NM["districts"][d]
    unmapped["districts"].add(d); return d

def mandi_name(m, lang="hi"):
    base = re.sub(r"\s*APMC\s*$", "", m).strip()
    kind = ""
    if re.search(r"\(F\s*&\s*V\)", base, re.I): kind = " फल-सब्ज़ी मंडी" if lang == "hi" else CAT.get(lang, {}).get("kind_fv", " (Fruit & Veg)")
    elif re.search(r"\(Grain\)", base, re.I): kind = " अनाज मंडी" if lang == "hi" else CAT.get(lang, {}).get("kind_grain", " (Grain)")
    base = re.sub(r"\s*\(.*?\)\s*", " ", base).strip()
    if lang != "hi": return base + kind
    if base in NM["markets"]: return NM["markets"][base] + kind
    unmapped["markets"].add(base)
    return base + kind

def variety_note(c, v):
    if not v or v.lower() in ("other", "local", "faq", "non-faq") or v.lower() in c.lower(): return ""
    return v

def mc(n):
    if C("mandi_one"): return (C("mandi_one") if n == 1 else C("mandi_many")).format(n)
    if LANG != "hi": return f"{n} mandi" if n == 1 else f"{n} mandis"
    return f"{n} मंडी" if n == 1 else f"{n} मंडियाँ"

def avg_of(n): return T(f"{n} मंडियों का औसत", f"average of {mc(n)}", "average of {0}", (mc(n),))

def med(xs): return statistics.median(xs) if xs else 0

# ---------------------------------------------------------------- data
MIN_MODAL = 20  # ₹/quintal; anything lower is a unit mistake in the source (0.2 ₹/kg)


def load():
    files = sorted(glob.glob(os.path.join(DATA, "days", "*.json")))
    if not files: raise SystemExit("no data in data/days/")
    hist = defaultdict(list)           # key -> [(date, min, max, modal)]
    for f in files:
        d = os.path.basename(f)[:10]
        for st, di, mk, co, va, gr, mn, mx, md in json.load(open(f, encoding="utf8")):
            if st not in CFG["states"]: continue
            if md < MIN_MODAL: continue   # per-bunch / per-piece reports (e.g. ₹6 for methi), not ₹ per quintal
            hist[(st, di, mk, co, va, gr)].append((d, mn, mx, md))
    latest = max(os.path.basename(f)[:10] for f in files)
    cut = (datetime.date.fromisoformat(latest) - datetime.timedelta(days=WINDOW)).isoformat()
    rows = []
    for k, h in hist.items():
        h.sort()
        if h[-1][0] < cut: continue
        st, di, mk, co, va, gr = k
        d, mn, mx, md = h[-1]
        prev = h[-2][3] if len(h) > 1 else None
        hn, cs = crop_name(co)
        sc = CFG["states"][st]
        rows.append(dict(st=st, di=di, mk=mk, co=co, va=va, gr=gr, d=d, mn=mn, mx=mx, md=md, prev=prev,
                         trend=[x[3] for x in h[-TREND:]], tdates=[x[0] for x in h[-TREND:]], hist=h[-HIST:],
                         sth_hi=sc[0], sth_en=sc[2] if len(sc) > 2 else st, sts=sc[1],
                         dih_hi=dist_name(di), dih_en=di, dis=slug(di),
                         mkh_hi=mandi_name(mk), mkh_en=mandi_name(mk, "en"), mks=slug(mk),
                         ch_hi=hn, ch_en=crop_en(co), cs=cs, vn=variety_note(co, va)))
    return rows, latest

# ---------------------------------------------------------------- page shell
def page(path, title, desc, body, crumbs=(), share="", ret=False):
    """path is language-neutral ("/rajasthan/"); the English copy is written under /en/."""
    home = P + "/"
    nav = "".join(f'<a href="{h}">{x}</a>' for h, x in [(home, T("होम", "Home", "Home")), (P + "/bhav/", T("सभी फ़सलें", "All crops", "All crops")), (P + "/msp/", "MSP"), (home + "#states", T("राज्य", "States", "States"))])
    nav += "".join(f'<a class="lang" href="{pfx(l)}{path}" hreflang="{l}" lang="{l}">{LABEL[l]}</a>' for l in LANGS if l != LANG and has_page(l, path))
    cr = ""
    if crumbs:
        items = [(home, T("होम", "Home", "Home"))] + [((P + h) if h else None, t) for h, t in crumbs]
        cr = f'<nav class="crumbs pad" aria-label="{T("आप यहाँ हैं", "You are here", "You are here")}"><div class="wrap">' + " › ".join(
            f'<a href="{h}">{E(t)}</a>' if h else f"<span>{E(t)}</span>" for h, t in items) + "</div></nav>"
        ld = {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
            {"@type": "ListItem", "position": i + 1, "name": t, "item": BASE + (h or P + path)} for i, (h, t) in enumerate(items)]}
        cr += f'<script type="application/ld+json">{json.dumps(ld, ensure_ascii=False)}</script>'
    ads = f'<script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client={CFG["ads"]}" crossorigin="anonymous"></script>' if CFG["ads"] else ""
    gc = f'<script data-goatcounter="https://{CFG["goatcounter"]}.goatcounter.com/count" async src="//gc.zgo.at/count.js"></script>' if CFG["goatcounter"] else ""
    wa = f'<a href="{E(CFG["whatsapp"])}" target="_blank" rel="noopener">{T("WhatsApp चैनल", "WhatsApp channel", "WhatsApp channel")}</a>' if CFG["whatsapp"] else ""
    alt = "".join(f'<link rel="alternate" hreflang="{l}" href="{BASE}{pfx(l)}{path}">' for l in LANGS if has_page(l, path)) + f'<link rel="alternate" hreflang="x-default" href="{BASE}{path}">'
    src = T("<b>स्रोत:</b> Agmarknet, कृषि एवं किसान कल्याण मंत्रालय, भारत सरकार (data.gov.in)। भाव मंडी द्वारा रिपोर्ट किए अनुसार, ₹ प्रति क्विंटल। भाव गुणवत्ता, नमी और किस्म के अनुसार बदलते हैं; बेचने से पहले अपनी मंडी में पुष्टि करें।",
            "<b>Source:</b> Agmarknet, Ministry of Agriculture &amp; Farmers Welfare, Government of India (data.gov.in). Prices as reported by each mandi, ₹ per quintal. Prices vary with quality, moisture and variety; confirm at your mandi before selling.", "<b>Source:</b> Agmarknet, Ministry of Agriculture &amp; Farmers Welfare, Government of India (data.gov.in). Prices as reported by each mandi, ₹ per quintal. Prices vary with quality, moisture and variety; confirm at your mandi before selling.")
    doc = f"""<!doctype html><html lang="{LANG}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>{E(title)}</title><meta name="description" content="{E(desc)}"><link rel="canonical" href="{BASE}{P}{path}">{alt}
<meta property="og:title" content="{E(title)}"><meta property="og:description" content="{E(desc)}"><meta property="og:url" content="{BASE}{P}{path}"><meta property="og:type" content="website"><meta property="og:locale" content="{LOCALE[LANG]}">
<meta name="theme-color" content="#12402a"><link rel="icon" href="/favicon.svg" type="image/svg+xml">
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Mukta:wght@400;600;800&family=Teko:wght@500;600{FONT_EXTRA.get(LANG, '')}&display=swap" rel="stylesheet">
<link rel="stylesheet" href="/assets/m.css?v={VER}">{ads}</head><body>
<header class="top pad"><div class="wrap"><a class="brand" href="{home}">{LOGO}<span>{E(NAME)}</span></a><nav class="nav">{nav}</nav></div></header>
{cr}<main>{body}</main>
<footer class="foot pad"><div class="wrap">
<p>{src}</p>
<p class="links"><a href="{P}/about/">{T('हमारे बारे में', 'About', 'About')}</a><a href="{P}/privacy/">{T('गोपनीयता', 'Privacy', 'Privacy')}</a>{wa}<span>© {datetime.date.today().year} {E(SHORT)}</span></p>
</div></footer>{gc}<script src="/assets/m.js?v={VER}" defer></script></body></html>"""
    if ret: return doc
    full = P + path
    p = os.path.join(OUT, full.strip("/"), "index.html") if full.endswith("/") else os.path.join(OUT, full.strip("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "w", encoding="utf8").write(doc)
    PAGES.append(full)

LOGO = '<svg width="28" height="28" viewBox="0 0 30 30" aria-hidden="true"><rect x="2" y="5" width="26" height="18" rx="2" fill="#f2c230"/><path d="M6 23v5M24 23v5" stroke="#f2c230" stroke-width="2.5"/><path d="M7 11h9M7 16h6M19 11h4M19 16h4" stroke="#12402a" stroke-width="2.2" stroke-linecap="round"/></svg>'
PAGES = []

UPDATED = None   # (date iso, "HH:MM") of the last fetch, India time

def updated_line():
    if not UPDATED: return ""
    d, hm = UPDATED
    txt = T(f"अपडेट: {sdate(d)}, {hm}", f"Updated: {sdate(d)}, {hm} IST", None)
    if C("updated"): txt = C("updated").format(f"{sdate(d)}, {hm}")
    return f'<p class="upd">{txt}</p>'

def board(h1, sub, rates_html=""):
    return f'<section class="board pad"><div class="wrap"><h1>{h1}</h1><p class="sub">{sub}</p>{updated_line()}{rates_html}</div></section>'

def rate_cards(items):  # items: [(name, value, note, href)]
    if not items: return ""
    return '<div class="rates">' + "".join(
        f'<a class="rate" href="{h}"><span class="n">{E(n)}</span><span class="v">{inr(v)}</span><span class="m">{E(m)}</span></a>' for n, v, m, h in items) + "</div>"

def change(r):
    if r["prev"] is None or r["prev"] == r["md"]: return '<span class="chg same">–</span>' if r["prev"] is not None else ""
    d = r["md"] - r["prev"]
    return f'<span class="chg {"up" if d > 0 else "dn"}">{"▲" if d > 0 else "▼"} {inr(abs(d))}</span>'

def spark(r):
    t = r["trend"]
    if len(t) < 3: return ""
    lo, hi = min(t), max(t); W, H = 96, 26
    rng = (hi - lo) or 1
    pts = " ".join(f"{i * W / (len(t) - 1):.1f},{H - 3 - (v - lo) / rng * (H - 6):.1f}" for i, v in enumerate(t))
    return f'<svg class="spark" width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" aria-label="{T(f"पिछले {len(t)} भाव: {inr(lo)} से {inr(hi)}", f"last {len(t)} prices: {inr(lo)} to {inr(hi)}", "last {0} prices: {1} to {2}", (len(t), inr(lo), inr(hi),))}"><polyline points="{pts}" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/></svg>'

def when(r, latest):
    return "" if r["d"] == latest else f'<span class="old">{T(sdate(r["d"]) + " का भाव", "price of " + sdate(r["d"]), "price of {0}", (sdate(r["d"]),)) if not C("price_of") else C("price_of").format(sdate(r["d"]))}</span>'

def mk_url(r): return f'{P}/{r["sts"]}/{r["dis"]}/{r["mks"]}/'
def di_url(r): return f'{P}/{r["sts"]}/{r["dis"]}/'
def rate_url(r): return f'{P}/rate/{r["cs"]}/{r["sts"]}/{r["dis"]}/{r["mks"]}/'
def cs_url(r): return f'{P}/bhav/{r["cs"]}/{r["sts"]}/'

def table(rows, latest, cols, filt=None, search=True, share_title=""):
    """cols: list of 'crop','mandi','place','min','max','modal','chg','trend'"""
    head = C("head") or ({"crop": "Crop", "mandi": "Mandi", "place": "Mandi", "min": "Min", "max": "Max", "modal": "Modal price", "chg": "Change", "trend": "Trend"} if LANG == "en" else
            {"crop": "फ़सल", "mandi": "मंडी", "place": "मंडी", "min": "न्यूनतम", "max": "अधिकतम", "modal": "औसत भाव", "chg": "पिछले से", "trend": "रुझान"})
    num = {"min", "max", "modal", "chg"}
    th = "".join(f'<th class="{"num " if c in num else ""}c-{c}">{head[c]}</th>' for c in cols)
    tr = []
    for r in rows:
        cells = []
        for c in cols:
            if c == "crop": v = f'<a href="{rate_url(r)}">{E(r["ch"])}</a>' + (f'<span class="mk">{E(r["vn"])}</span>' if r["vn"] else "") + when(r, latest)
            elif c == "mandi": v = f'<a href="{rate_url(r)}">{E(r["mkh"])}</a>' + (f'<span class="mk">{E(r["vn"])}</span>' if r["vn"] else "") + when(r, latest)
            elif c == "place": v = f'<a href="{rate_url(r)}">{E(r["mkh"])}</a><span class="mk">{E(r["dih"])}, {E(r["sth"])}</span>' + when(r, latest)
            elif c == "min": v = inr(r["mn"])
            elif c == "max": v = inr(r["mx"])
            elif c == "modal": v = f'{inr(r["md"])}<span class="kg">₹{r["md"] / 100:.2f}{T("/किलो", "/kg", "/kg")}</span>'
            elif c == "chg": v = change(r)
            elif c == "trend": v = spark(r)
            cells.append(f'<td class="{"num " if c in num else ""}c-{c}">{v}</td>')
        s = E(f'{r["ch"]} {r["co"]} {r["mkh"]} {r["mk"]} {r["dih"]}'.lower())
        tr.append(f'<tr data-f="{E(r["mks"])}" data-s="{s}" data-w="{E(r["ch"] + " (" + r["mkh"] + "): " + inr(r["md"]))}">' + "".join(cells) + "</tr>")
    tabs = ""
    if filt:
        tabs = f'<div class="tabs" role="group" aria-label="{T("मंडी चुनें", "Choose mandi", "Choose mandi")}"><button type="button" data-k="" aria-pressed="true">{T("सभी", "All", "All")}</button>' + "".join(
            f'<button type="button" data-k="{E(k)}" aria-pressed="false">{E(l)}</button>' for k, l in filt) + "</div>"
    srch = f'<label class="lbl" for="q">{T("फ़सल या मंडी खोजें", "Search crop or mandi", "Search crop or mandi")}</label><input id="q" class="search" type="search" placeholder="{T("जैसे: सरसों, गेहूं, लहसुन", "e.g. mustard, wheat, onion", "e.g. mustard, wheat, onion")}" autocomplete="off">' if search else ""
    return (f'<div class="ft" data-title="{E(share_title)}">{tabs}{srch}<div class="scroll"><table><thead><tr>{th}</tr></thead><tbody>{"".join(tr)}</tbody></table></div>'
            f'<p class="empty" hidden>{T("इस खोज से कोई भाव नहीं मिला।", "No prices match this search.", "No prices match this search.")}</p><p><a class="share" href="#" data-share>{T("WhatsApp पर भाव भेजें", "Share prices on WhatsApp", "Share prices on WhatsApp")}</a></p></div>')

# ---------------------------------------------------------------- comparison picture
def compare(rows):
    """'Where to sell': crops reported by 2+ mandis in this set; one lane per mandi, own scale per crop."""
    by = defaultdict(lambda: defaultdict(list))
    for r in rows: by[(r["ch"], r["cs"])][r["mkh"]].append(r)
    out = []
    for (c, cs), mk in by.items():
        if len(mk) < 2: continue
        lanes = []
        for m, rr in mk.items():
            lanes.append((m, min(x["mn"] for x in rr), max(x["mx"] for x in rr), med([x["md"] for x in rr]), rr[0]))
        lanes.sort(key=lambda x: -x[3])
        lanes = lanes[:6]
        lo, hi = min(x[1] for x in lanes), max(x[2] for x in lanes)
        pad = (hi - lo) * .08 or hi * .03
        L, R = lo - pad, hi + pad
        p = lambda v: (v - L) / (R - L) * 100
        best, gap = lanes[0], lanes[0][3] - lanes[1][3]
        ls = []
        for i, (m, a, b, md, r) in enumerate(lanes):
            x = p(md); tx = "-8%" if x < 20 else "-92%" if x > 80 else "-50%"
            ls.append(f'<div class="lane{" best" if i == 0 else ""}" style="top:{i * 34 + 18}px"><span class="seg" style="left:{p(a):.2f}%;width:{max(p(b) - p(a), .6):.2f}%"></span>'
                      f'<span class="pt" style="left:{x:.2f}%"></span><span class="lb" style="left:{x:.2f}%;transform:translateX({tx})">{E(m)} {inr(md)}</span></div>')
        verdict = f'<b>{E(best[0])}</b>' + ((f'{inr(gap)} ' + T("ज़्यादा प्रति क्विंटल", "more per quintal", "more per quintal")) if gap > 0 else T("बराबर भाव", "same price", "same price"))
        out.append((len(mk), f'<div class="row"><div class="crop"><a href="{cs_url(best[4])}">{E(c)}</a></div><div class="track" style="--h:{len(lanes) * 34 + 10}px">{"".join(ls)}</div><div class="verdict">{verdict}</div></div>'))
    if not out: return ""
    out.sort(key=lambda x: -x[0])
    return (f'<section class="pad"><div class="wrap"><h2>{T("कहाँ बेचें? आज किस मंडी में बेहतर भाव", "Where to sell? Which mandi pays more today", "Where to sell? Which mandi pays more today")}</h2>'
            f'<p class="lede">{T("हर फ़सल का अपना पैमाना। रेखा = न्यूनतम से अधिकतम, गोला = औसत (मॉडल) भाव। पीला = सबसे ऊँचा औसत भाव।", "Each crop has its own scale. Line = min to max, dot = modal price. Yellow = highest modal price.", "Each crop has its own scale. Line = min to max, dot = modal price. Yellow = highest modal price.")}</p>'
            '<div class="cmp">' + "".join(x[1] for x in out[:14]) + "</div></div></section>")

def bars(items, unit=""):  # [(label, sub, value, href)] horizontal bars, html rows
    if not items: return ""
    hi = max(v for _, _, v, _ in items) or 1
    return '<div class="bars">' + "".join(
        f'<a class="bar{" lead" if i == 0 else ""}" href="{h}"><span class="bl">{E(l)}<small>{E(s)}</small></span><span class="bt"><i style="width:{v / hi * 100:.1f}%"></i></span><span class="bv">{inr(v)}</span></a>'
        for i, (l, s, v, h) in enumerate(items)) + "</div>"


# ---------------------------------------------------------------- MSP
def msp_of(cs):
    m = MSP["crops"].get(cs)
    if not m: return None
    season = MSP["seasons"][m["season"]]
    label = season.get(LANG) or (C("seasons") or {}).get(m["season"]) or season["en"]
    note = m.get("note_" + LANG, "") if LANG in ("hi", "en") else ""
    return m["msp"], label, note, season["source"]

def msp_gap(v, msp, short=False):
    d = round(v - msp)
    pct = d / msp * 100
    if d == 0: return '<span class="gap">' + T("MSP के बराबर", "at MSP", "at MSP") + "</span>"
    if short: return f'<span class="gap {"up" if d > 0 else "dn"}">{"+" if d > 0 else "−"}{inr(abs(d))}<span class="mk">{abs(pct):.0f}%</span></span>'
    cls = "up" if d > 0 else "dn"
    word = T("MSP से ऊपर", "above MSP", "above MSP") if d > 0 else T("MSP से नीचे", "below MSP", "below MSP")
    return f'<span class="gap {cls}">{inr(abs(d))} ({abs(pct):.0f}%) {word}</span>'

def msp_box(cs, today, where=""):
    m = msp_of(cs)
    if not m: return ""
    msp, season, note, src = m
    lo, hi = min(msp, today) * .85, max(msp, today) * 1.15
    p = lambda v: (v - lo) / (hi - lo) * 100
    label = T(f"सरकारी MSP ({season})", f"Government MSP ({season})", "Government MSP ({0})", (season,)) + (f" · {E(note)}" if note else "")
    today_lbl = T("आज का औसत", "Today's average", "Today's average")
    note_txt = T("पीली रेखा = MSP, काली = आज का मंडी औसत (मॉडल भाव का मध्य मान)। MSP सरकारी ख़रीद का न्यूनतम भाव है; मंडी का भाव रोज़ बदलता है।",
                 "Yellow mark = MSP, dark mark = today's mandi average (median of modal prices). MSP is the floor for government procurement; mandi prices change daily.",
                 "Yellow mark = MSP, dark mark = today's mandi average (median of modal prices). MSP is the floor for government procurement; mandi prices change daily.")
    src_lbl = T("स्रोत", "Source", "Source")
    return (f'<div class="msp" role="group" aria-label="MSP"><div class="ml">{label}</div>'
            f'<div class="mv"><b>{inr(msp)}</b><span>{today_lbl}{E(where)}: <b>{inr(today)}</b></span>{msp_gap(today, msp)}</div>'
            f'<div class="scale" aria-hidden="true"><i class="f" style="left:{p(msp):.1f}%"></i><i class="t" style="left:{p(today):.1f}%"></i></div>'
            f'<small>{note_txt} <a href="{src}" rel="noopener" target="_blank">{src_lbl}</a></small></div>')

# ---------------------------------------------------------------- build
def use_lang(lang, rows):
    global LANG, P, NAME, SHORT
    LANG, P = lang, pfx(lang)
    NAME, SHORT = NAMES[lang] if lang in NAMES else (CAT[lang]["name"], CAT[lang]["short"])
    cat = CAT.get(lang, {})
    for r in rows:
        if lang in ("hi", "en"):
            for k in ("ch", "sth", "dih", "mkh"): r[k] = r[f"{k}_{lang}"]
        else:
            r["ch"] = cat.get("crops", {}).get(r["cs"]) or r["ch_en"]
            r["sth"] = cat.get("states", {}).get(r["sts"]) or r["sth_en"]
            r["dih"] = r["dih_en"]
            r["mkh"] = mandi_name(r["mk"], lang)

def build_lang(rows, latest):
    L = hdate(latest, True)
    sd = sdate(latest)
    by_st = defaultdict(list); by_crop = defaultdict(list)
    for r in rows:
        by_st[r["sts"]].append(r); by_crop[r["cs"]].append(r)
    nmandi = lambda rr: len({(r["sts"], r["dis"], r["mks"]) for r in rr})
    avg = lambda rr: inr(med([r["md"] for r in rr]))
    PRICES = T("भाव", "prices", "prices")
    QTL = T("₹ प्रति क्विंटल", "₹ per quintal", "₹ per quintal")
    crop_rank = sorted(by_crop, key=lambda c: -nmandi(by_crop[c]))

    # ---- home
    cards = [(by_crop[c][0]["ch"], med([r["md"] for r in by_crop[c]]), avg_of(nmandi(by_crop[c])), f"{P}/bhav/{c}/") for c in crop_rank[:8]]
    states = sorted(by_st, key=lambda s: -len(by_st[s]))
    sg = "".join(f'<a class="tile" href="{P}/{s}/"><b>{E(by_st[s][0]["sth"])}</b><span>{mc(nmandi(by_st[s]))} · {len(by_st[s])} {PRICES}</span></a>' for s in states)
    cl = "".join(f'<a href="{P}/bhav/{c}/">{E(by_crop[c][0]["ch"])}</a>' for c in sorted(by_crop, key=lambda c: by_crop[c][0]["ch"]))
    top3 = ", ".join(by_crop[c][0]["ch"] for c in crop_rank[:4])
    body = board(T("आज का मंडी भाव", "Today's mandi prices", "Today's mandi prices"), f"<b>{L}</b> · {mc(nmandi(rows))} · {len(rows)} {PRICES} · {QTL}", rate_cards(cards))
    body += f'<section class="pad" id="states"><div class="wrap"><h2>{T("अपना राज्य चुनें", "Choose your state", "Choose your state")}</h2><div class="tiles">{sg}</div></div></section>'
    body += f'<section class="pad"><div class="wrap"><h2>{T("फ़सल के अनुसार भाव", "Prices by crop", "Prices by crop")}</h2><div class="chips">{cl}</div><p class="more" style="margin-top:16px"><a href="{P}/msp/">{T("किन फ़सलों का भाव आज MSP से नीचे है? देखें →", "Which crops are below MSP today? See →", "Which crops are below MSP today? See →")}</a></p></div></section>'
    page("/", T(f"आज का मंडी भाव {sd} – {top3} के ताज़ा भाव", f"Mandi prices today {sd} – {top3} rates", "Mandi prices today {0} – {1} rates", (sd, top3,)),
         T(f"{L} के ताज़ा मंडी भाव: {nmandi(rows)} मंडियों से सरकारी आँकड़े। हर मंडी, हर फ़सल का न्यूनतम, अधिकतम और औसत भाव।",
           f"Latest mandi prices for {L}: official data from {mc(nmandi(rows))} across India. Min, max and modal price for every crop in every mandi.", "Latest mandi prices for {0}: official data from {1} across India. Min, max and modal price for every crop in every mandi.", (L, mc(nmandi(rows)),)), body)

    # ---- crop index
    cl2 = "".join(f'<a class="tile" href="{P}/bhav/{c}/"><b>{E(by_crop[c][0]["ch"])}</b><span>{mc(nmandi(by_crop[c]))} · {T("औसत", "avg", "avg")} {avg(by_crop[c])}</span></a>' for c in crop_rank)
    ALL = T("सभी फ़सलें", "All crops", "All crops")
    page("/bhav/", T("सभी फ़सलों के आज के मंडी भाव", "Today's mandi prices for all crops", "Today's mandi prices for all crops"),
         T(f"{L}: सभी फ़सलों के ताज़ा मंडी भाव, राज्य और मंडी के अनुसार।", f"{L}: latest mandi prices for every crop, by state and mandi.", "{0}: latest mandi prices for every crop, by state and mandi.", (L,)),
         board(ALL, f"<b>{L}</b> · {len(by_crop)} {T('फ़सलें', 'crops', 'crops')}") + f'<section class="pad"><div class="wrap"><div class="tiles">{cl2}</div></div></section>', [(None, ALL)])

    # ---- state pages
    for s, rr in by_st.items():
        sth = rr[0]["sth"]
        by_d = defaultdict(list)
        for r in rr: by_d[r["dis"]].append(r)
        tiles = "".join(f'<a class="tile" href="{P}/{s}/{d}/"><b>{E(x[0]["dih"])}</b><span>{mc(nmandi(x))} · {len(x)} {PRICES}</span></a>' for d, x in sorted(by_d.items(), key=lambda kv: kv[1][0]["dih"]))
        bc = defaultdict(list)
        for r in rr: bc[r["cs"]].append(r)
        crops = sorted(bc, key=lambda c: -nmandi(bc[c]))
        cards = [(bc[c][0]["ch"], med([r["md"] for r in bc[c]]), avg_of(nmandi(bc[c])), f"{P}/bhav/{c}/{s}/") for c in crops[:4]]
        trs = "".join(
            f'<tr><td><a href="{P}/bhav/{c}/{s}/">{E(bc[c][0]["ch"])}</a></td><td class="num">{nmandi(bc[c])}</td><td class="num">{avg(bc[c])}</td>'
            f'<td class="num">{inr(max(bc[c], key=lambda r: r["md"])["md"])}<span class="mk">{E(max(bc[c], key=lambda r: r["md"])["mkh"])}</span></td></tr>' for c in crops)
        five = ", ".join(bc[c][0]["ch"] for c in crops[:5])
        body = board(T(f"{E(sth)} मंडी भाव आज", f"{E(sth)} mandi prices today", "{0} mandi prices today", (E(sth),)), f"<b>{L}</b> · {mc(nmandi(rr))} · {len(rr)} {PRICES}", rate_cards(cards))
        body += f'<section class="pad"><div class="wrap"><h2>{T("ज़िला चुनें", "Choose district", "Choose district")}</h2><div class="tiles">{tiles}</div></div></section>'
        body += (f'<section class="pad"><div class="wrap"><h2>{T(f"{E(sth)} में फ़सलों के भाव", f"Crop prices in {E(sth)}", "Crop prices in {0}", (E(sth),))}</h2><p class="lede">'
                 + T("औसत = सभी मंडियों के औसत भाव का मध्य मान। फ़सल पर टैप करें, हर मंडी का भाव देखें।", "Average = median of the modal prices of all mandis. Tap a crop to see every mandi.", "Average = median of the modal prices of all mandis. Tap a crop to see every mandi.")
                 + f'</p><div class="scroll"><table><thead><tr><th>{T("फ़सल", "Crop", "Crop")}</th><th class="num">{T("मंडियाँ", "Mandis", "Mandis")}</th><th class="num">{T("औसत भाव", "Average", "Average")}</th><th class="num">{T("सबसे ऊँचा", "Highest", "Highest")}</th></tr></thead><tbody>{trs}</tbody></table></div></div></section>')
        page(f"/{s}/", T(f"{sth} मंडी भाव आज {sd} – सभी ज़िलों के ताज़ा भाव", f"{sth} mandi prices today {sd} – all districts", "{0} mandi prices today {1} – all districts", (sth, sd,)),
             T(f"{L}: {sth} की {nmandi(rr)} मंडियों के ताज़ा भाव। {five} और अन्य फ़सलें।", f"{L}: latest prices from {mc(nmandi(rr))} in {sth}. {five} and more.", "{0}: latest prices from {1} in {2}. {3} and more.", (L, mc(nmandi(rr)), sth, five,)), body, [(None, sth)])

        # ---- district pages
        for d, dr in by_d.items():
            dih = dr[0]["dih"]
            mks = sorted({(r["mks"], r["mkh"]) for r in dr}, key=lambda x: x[1])
            dc = defaultdict(list)
            for r in dr: dc[r["cs"]].append(r)
            dcr = sorted(dc, key=lambda c: -nmandi(dc[c]))
            cards = [(dc[c][0]["ch"], max(r["md"] for r in dc[c]), max(dc[c], key=lambda r: r["md"])["mkh"], f"{P}/bhav/{c}/{s}/") for c in dcr[:4]]
            mt = "".join(f'<a class="tile" href="{P}/{s}/{d}/{k}/"><b>{E(n)}</b><span>{sum(1 for r in dr if r["mks"] == k)} {PRICES}</span></a>' for k, n in mks)
            three = ", ".join(dc[c][0]["ch"] for c in dcr[:3])
            body = board(T(f"{E(dih)} मंडी भाव आज", f"{E(dih)} mandi prices today", "{0} mandi prices today", (E(dih),)), f"<b>{L}</b> · {mc(len(mks))} · {len(dr)} {PRICES} · {QTL}", rate_cards(cards))
            body += compare(dr)
            body += (f'<section class="pad"><div class="wrap"><h2>{T(f"{E(dih)} ज़िले के सभी भाव", f"All prices in {E(dih)} district", "All prices in {0} district", (E(dih),))}</h2><p class="lede">'
                     + T("मंडी चुनें या फ़सल का नाम लिखें। किलो का भाव = क्विंटल भाव ÷ 100।", "Pick a mandi or type a crop name. Price per kg = price per quintal ÷ 100.", "Pick a mandi or type a crop name. Price per kg = price per quintal ÷ 100.") + "</p>"
                     + table(sorted(dr, key=lambda r: (r["ch"], -r["md"])), latest, ["crop", "min", "max", "modal"], filt=mks if len(mks) > 1 else None,
                             share_title=T(f"{dih} मंडी भाव, {sd} (₹/क्विंटल)", f"{dih} mandi prices, {sd} (₹/quintal)", "{0} mandi prices, {1} (₹/quintal)", (dih, sd,)))
                     + f'<h2 style="margin-top:28px">{T(f"{E(dih)} की मंडियाँ", f"Mandis in {E(dih)}", "Mandis in {0}", (E(dih),))}</h2><div class="tiles">{mt}</div></div></section>')
            page(f"/{s}/{d}/", T(f"{dih} मंडी भाव आज {sd} – {three} का भाव", f"{dih} mandi prices today {sd} – {three}", "{0} mandi prices today {1} – {2}", (dih, sd, three,)),
                 T(f"{L}: {dih} ({sth}) की {len(mks)} मंडियों के ताज़ा भाव। कहाँ बेचें, किस मंडी में ज़्यादा भाव, सरकारी आँकड़े।",
                   f"{L}: latest prices from {mc(len(mks))} in {dih}, {sth}. Where to sell and which mandi pays more, from official data.", "{0}: latest prices from {1} in {2}, {3}. Where to sell and which mandi pays more, from official data.", (L, mc(len(mks)), dih, sth,)), body, [(f"/{s}/", sth), (None, dih)])

            # ---- mandi pages
            for k, n in mks:
                mr = sorted([r for r in dr if r["mks"] == k], key=lambda r: r["ch"])
                cards = [(r["ch"], r["md"], (r["vn"] or T("औसत भाव", "modal price", "modal price")), cs_url(r)) for r in sorted(mr, key=lambda r: -len(by_crop[r["cs"]]))[:4]]
                body = board(T(f"{E(n)} मंडी भाव आज", f"{E(n)} mandi prices today", "{0} mandi prices today", (E(n),)), f"<b>{E(dih)}, {E(sth)}</b> · {L} · {len(mr)} {PRICES}", rate_cards(cards))
                body += (f'<section class="pad"><div class="wrap"><h2>{T(f"{E(n)} के सभी भाव", f"All prices at {E(n)}", "All prices at {0}", (E(n),))}</h2><p class="lede">'
                         + T(f'"पिछले से" = इस मंडी की पिछली रिपोर्ट से बदलाव। रुझान = पिछली {TREND} रिपोर्ट तक।', f'"Change" = since this mandi\'s previous report. Trend = last {TREND} reports.', "\"Change\" = since this mandi's previous report. Trend = last {0} reports.", (TREND,)) + "</p>"
                         + table(mr, latest, ["crop", "min", "max", "modal", "chg", "trend"], search=len(mr) > 8, share_title=T(f"{n} मंडी भाव, {sd} (₹/क्विंटल)", f"{n} mandi prices, {sd} (₹/quintal)", "{0} mandi prices, {1} (₹/quintal)", (n, sd,)))
                         + f'<p class="more"><a href="{P}/{s}/{d}/">{T(f"{E(dih)} की दूसरी मंडियों के भाव देखें →", f"See other mandis in {E(dih)} →", "See other mandis in {0} →", (E(dih),))}</a></p></div></section>')
                c3 = ", ".join(r["ch"] for r in mr[:3]); c5 = ", ".join(r["ch"] for r in mr[:5])
                page(f"/{s}/{d}/{k}/", T(f"{n} मंडी भाव आज {sd} – {c3}", f"{n} mandi prices today {sd} – {c3}", "{0} mandi prices today {1} – {2}", (n, sd, c3,)),
                     T(f"{L}: {n} मंडी ({dih}, {sth}) में {c5} के ताज़ा भाव, पिछली रिपोर्ट से बदलाव के साथ।", f"{L}: latest prices of {c5} at {n} mandi ({dih}, {sth}), with change since the last report.", "{0}: latest prices of {1} at {2} mandi ({3}, {4}), with change since the last report.", (L, c5, n, dih, sth,)), body,
                     [(f"/{s}/", sth), (f"/{s}/{d}/", dih), (None, n)])

    # ---- crop pages
    for c, cr in by_crop.items():
        ch = cr[0]["ch"]
        bs = defaultdict(list)
        for r in cr: bs[r["sts"]].append(r)
        top = sorted(cr, key=lambda r: -r["md"])[:10]
        sts = sorted(bs, key=lambda s: -nmandi(bs[s]))
        cards = [(bs[s][0]["sth"], med([r["md"] for r in bs[s]]), avg_of(nmandi(bs[s])), f"{P}/bhav/{c}/{s}/") for s in sts[:4]]
        body = board(T(f"{E(ch)} का भाव आज", f"{E(ch)} price today", "{0} price today", (E(ch),)), f"<b>{L}</b> · {mc(nmandi(cr))} · {T('औसत', 'average', 'average')} {avg(cr)} {T('प्रति क्विंटल', 'per quintal', 'per quintal')}", rate_cards(cards))
        mb = msp_box(c, med([r["md"] for r in cr]), T(" (सभी मंडियाँ)", " (all mandis)", " (all mandis)"))
        if mb: body += f'<section class="pad"><div class="wrap">{mb}</div></section>'
        body += (f'<section class="pad"><div class="wrap"><h2>{T(f"आज {E(ch)} का सबसे ऊँचा भाव कहाँ", f"Where {E(ch)} fetches the most today", "Where {0} fetches the most today", (E(ch),))}</h2><p class="lede">'
                 + T(f"औसत (मॉडल) भाव के अनुसार ऊपर की {len(top)} मंडियाँ। किस्म और गुणवत्ता से भाव अलग होते हैं।", f"Top {len(top)} mandis by modal price. Prices differ by variety and quality.", "Top {0} mandis by modal price. Prices differ by variety and quality.", (len(top),)) + "</p>"
                 + bars([(r["mkh"], f'{r["dih"]}, {r["sth"]}' + (f' · {r["vn"]}' if r["vn"] else ""), r["md"], rate_url(r)) for r in top]) + "</div></section>")
        body += (f'<section class="pad"><div class="wrap"><h2>{T("राज्य के अनुसार", "By state", "By state")}</h2><div class="tiles">' + "".join(
            f'<a class="tile" href="{P}/bhav/{c}/{s}/"><b>{E(bs[s][0]["sth"])}</b><span>{mc(nmandi(bs[s]))} · {T("औसत", "avg", "avg")} {avg(bs[s])}</span></a>' for s in sts) + "</div></div></section>")
        page(f"/bhav/{c}/", T(f"{ch} का भाव आज {sd} – सभी मंडियों के ताज़ा भाव", f"{ch} price today {sd} – all mandis", "{0} price today {1} – all mandis", (ch, sd,)),
             T(f"{L}: {ch} का आज का मंडी भाव। {nmandi(cr)} मंडियों से सरकारी आँकड़े, सबसे ऊँचा भाव कहाँ।", f"{L}: today's mandi price of {ch}. Official data from {mc(nmandi(cr))}, and where the price is highest.", "{0}: today's mandi price of {1}. Official data from {2}, and where the price is highest.", (L, ch, mc(nmandi(cr)),)),
             body, [("/bhav/", ALL), (None, ch)])
        for s, sr in bs.items():
            sth = sr[0]["sth"]
            sr = sorted(sr, key=lambda r: -r["md"])
            body = board(T(f"{E(sth)} में {E(ch)} का भाव आज", f"{E(ch)} price in {E(sth)} today", "{0} price in {1} today", (E(ch), E(sth),)),
                         f"<b>{L}</b> · {mc(nmandi(sr))} · {T('औसत', 'average', 'average')} {avg(sr)} · {T('सबसे ऊँचा', 'highest', 'highest')} {inr(sr[0]['md'])} ({E(sr[0]['mkh'])})")
            mb = msp_box(c, med([r["md"] for r in sr]), f" ({sth})")
            if mb: body += f'<section class="pad"><div class="wrap">{mb}</div></section>'
            body += (f'<section class="pad"><div class="wrap"><h2>{T("सबसे ऊँचे भाव वाली मंडियाँ", "Mandis with the highest price", "Mandis with the highest price")}</h2>' + bars([(r["mkh"], r["dih"] + (f' · {r["vn"]}' if r["vn"] else ""), r["md"], rate_url(r)) for r in sr[:12]]) + "</div></section>")
            body += (f'<section class="pad"><div class="wrap"><h2>{T(f"{E(sth)} की सभी मंडियों में {E(ch)}", f"{E(ch)} in every mandi of {E(sth)}", "{0} in every mandi of {1}", (E(ch), E(sth),))}</h2>'
                     + table(sr, latest, ["place", "min", "max", "modal", "chg"], search=len(sr) > 8, share_title=T(f"{sth} में {ch} का भाव, {sd} (₹/क्विंटल)", f"{ch} price in {sth}, {sd} (₹/quintal)", "{0} price in {1}, {2} (₹/quintal)", (ch, sth, sd,)))
                     + "</div></section>")
            page(f"/bhav/{c}/{s}/", T(f"{sth} में {ch} का भाव आज {sd} – मंडी के अनुसार", f"{ch} price in {sth} today {sd} – by mandi", "{0} price in {1} today {2} – by mandi", (ch, sth, sd,)),
                 T(f"{L}: {sth} की {nmandi(sr)} मंडियों में {ch} का आज का भाव। सबसे ऊँचा {inr(sr[0]['md'])} {sr[0]['mkh']} में।",
                   f"{L}: today's {ch} price in {mc(nmandi(sr))} of {sth}. Highest {inr(sr[0]['md'])} at {sr[0]['mkh']}.", "{0}: today's {1} price in {2} of {3}. Highest {4} at {5}.", (L, ch, mc(nmandi(sr)), sth, inr(sr[0]['md']), sr[0]['mkh'],)), body,
                 [("/bhav/", ALL), (f"/bhav/{c}/", ch), (None, sth)])

    # ---- MSP vs mandi price
    mrows = []
    for cs_, m in MSP["crops"].items():
        if cs_ not in by_crop: continue
        cr = by_crop[cs_]; v = med([r["md"] for r in cr]); msp, season, note, _ = msp_of(cs_)
        mrows.append((v - msp, f'<tr><td><a href="{P}/bhav/{cs_}/">{E(cr[0]["ch"])}</a>' + (f'<span class="mk">{E(note)}</span>' if note else "")
                     + f'<span class="mk">{season}</span></td><td class="num">{inr(msp)}</td><td class="num">{inr(v)}<span class="mk">{mc(nmandi(cr))}</span></td><td class="num c-msp">{msp_gap(v, msp, True)}</td></tr>'))
    mrows.sort(key=lambda x: x[0])
    MSPT = T("MSP बनाम आज का मंडी भाव", "MSP vs today's mandi price", "MSP vs today's mandi price")
    if mrows:
        below = sum(1 for g, _ in mrows if g < 0)
        mb = (f'<section class="pad"><div class="wrap"><p class="lede">' + T(
                f"सरकार हर सीज़न {len(MSP['crops'])} फ़सलों का न्यूनतम समर्थन मूल्य (MSP) तय करती है। नीचे हर फ़सल का MSP और आज देश भर की मंडियों का औसत भाव है। आज {len(mrows)} में से {below} फ़सलें MSP से नीचे बिक रही हैं।",
                f"The government fixes a Minimum Support Price (MSP) for {len(MSP['crops'])} crops each season. Below is each crop's MSP next to today's average price across India's mandis. Today {below} of {len(mrows)} crops are trading below MSP.", "The government fixes a Minimum Support Price (MSP) for {0} crops each season. Below is each crop's MSP next to today's average price across India's mandis. Today {1} of {2} crops are trading below MSP.", (len(MSP['crops']), below, len(mrows),))
              + f'</p><div class="scroll"><table><thead><tr><th>{T("फ़सल", "Crop", "Crop")}</th><th class="num">MSP</th><th class="num">{T("आज का औसत", "Today", "Today")}</th><th class="num">{T("अंतर", "Difference", "Difference")}</th></tr></thead><tbody>'
              + "".join(r for _, r in mrows) + "</tbody></table></div><p class=\"lede\" style=\"margin-top:12px\">"
              + T("मंडी औसत = आज सभी मंडियों के मॉडल भाव का मध्य मान। अपनी मंडी का भाव देखने के लिए फ़सल पर टैप करें। MSP: खरीफ़ 2026-27 (13 मई 2026) और रबी 2027-28 (30 सितंबर 2026), केंद्रीय मंत्रिमंडल।",
                  "Mandi average = median of today's modal prices across all mandis. Tap a crop for your mandi's price. MSP: Kharif 2026-27 (13 May 2026) and Rabi 2027-28 (30 Sep 2026), Union Cabinet.", "Mandi average = median of today's modal prices across all mandis. Tap a crop for your mandi's price. MSP: Kharif 2026-27 (13 May 2026) and Rabi 2027-28 (30 Sep 2026), Union Cabinet.")
              + "</p></div></section>")
        page("/msp/", T(f"MSP बनाम आज का मंडी भाव {sd} – किन फ़सलों का भाव MSP से नीचे", f"MSP vs mandi price today {sd} – which crops sell below MSP", "MSP vs mandi price today {0} – which crops sell below MSP", (sd,)),
             T(f"{L}: {len(mrows)} फ़सलों का सरकारी MSP और आज का मंडी भाव एक साथ। गेहूं, धान, सरसों, चना, सोयाबीन, कपास और अन्य।",
               f"{L}: government MSP and today's mandi price side by side for {len(mrows)} crops: wheat, paddy, mustard, gram, soybean, cotton and more.", "{0}: government MSP and today's mandi price side by side for {1} crops: wheat, paddy, mustard, gram, soybean, cotton and more.", (L, len(mrows),)),
             board(MSPT, f"<b>{L}</b> · ₹ {T('प्रति क्विंटल', 'per quintal', 'per quintal')}") + mb, [(None, "MSP")])

    # ---- static pages
    ABOUT = T("हमारे बारे में", "About", "About")
    about_hi = f"""<p>{E(NAME)} पर देश की मंडियों के रोज़ के भाव सरल हिंदी में मिलते हैं, ताकि किसान, व्यापारी और आढ़ती फ़सल बेचने से पहले भाव देख सकें।</p>
<h2>भाव कहाँ से आते हैं</h2><p>सारे भाव भारत सरकार के कृषि एवं किसान कल्याण मंत्रालय के Agmarknet पोर्टल से आते हैं, जो data.gov.in पर खुले आँकड़ों के रूप में मिलते हैं। हम भाव में कोई बदलाव नहीं करते। जो पंक्तियाँ असंभव हों (जैसे औसत भाव न्यूनतम से कम), उन्हें नहीं दिखाते।</p>
<h2>कब अपडेट होते हैं</h2><p>मंडियाँ अपने भाव शाम तक भेजती हैं। यह साइट रोज़ शाम और सुबह अपने-आप नई जानकारी लेती है। जिस मंडी ने आज भाव नहीं भेजा, वहाँ आख़िरी रिपोर्ट की तारीख़ साफ़ लिखी होती है।</p>
<h2>ध्यान रखें</h2><p>भाव ₹ प्रति क्विंटल में हैं। "औसत भाव" वह भाव है जिस पर उस दिन सबसे ज़्यादा माल बिका (मॉडल भाव)। फ़सल की किस्म, नमी और गुणवत्ता से भाव बदलता है, इसलिए बेचने से पहले अपनी मंडी में पुष्टि करें।</p>"""
    about_en = f"""<p>{E(NAME)} shows the daily prices of mandis across India in plain language, so farmers, traders and commission agents can check rates before selling.</p>
<h2>Where the prices come from</h2><p>All prices come from Agmarknet, the portal of the Ministry of Agriculture &amp; Farmers Welfare, Government of India, published as open data on data.gov.in. We do not change any price. Rows that are impossible (for example a modal price below the minimum) are left out.</p>
<h2>When they update</h2><p>Mandis send their prices by evening. This site fetches new data automatically every evening and morning. If a mandi has not reported today, the date of its last report is shown clearly.</p>
<h2>Please note</h2><p>Prices are in ₹ per quintal. The "modal price" is the price at which most produce was sold that day. Variety, moisture and quality change the price, so confirm at your mandi before selling.</p>"""
    page("/about/", f"{ABOUT} – {NAME}", T("मंडी भाव कहाँ से आते हैं और कैसे अपडेट होते हैं।", "Where the mandi prices come from and how they update.", "Where the mandi prices come from and how they update."),
         board(ABOUT, "") + f'<section class="pad prose"><div class="wrap">{about_hi if LANG == "hi" else about_en if LANG == "en" else C("about", about_en).format(name=E(NAME))}</div></section>', [(None, ABOUT)])
    PRIV = T("गोपनीयता", "Privacy", "Privacy")
    page("/privacy/", f"{PRIV} – {NAME}", T("गोपनीयता नीति", "Privacy policy", "Privacy policy"),
         board(PRIV, "") + '<section class="pad prose"><div class="wrap"><p>' + T(
             "इस साइट पर कोई खाता या लॉगिन नहीं है और हम आपका नाम, फ़ोन या पता नहीं माँगते। विज़िट गिनने के लिए बिना कुकी वाला सरल काउंटर इस्तेमाल हो सकता है। विज्ञापन दिखाने वाली सेवाएँ (जैसे Google AdSense) अपनी नीति के अनुसार कुकी इस्तेमाल कर सकती हैं।",
             "This site has no accounts or logins, and we never ask for your name, phone or address. A simple cookie-free counter may be used to count visits. Ad services (such as Google AdSense) may use cookies under their own policies.", "This site has no accounts or logins, and we never ask for your name, phone or address. A simple cookie-free counter may be used to count visits. Ad services (such as Google AdSense) may use cookies under their own policies.")
         + "</p></div></section>", [(None, PRIV)])
    if LANG == "hi":
        page("/404.html", f"पेज नहीं मिला – {NAME}", "पेज नहीं मिला",
             board("यह पेज नहीं मिला / Page not found", 'शायद इस मंडी से हाल में भाव नहीं आए। ' + " · ".join(f'<a href="{pfx(l)}/" style="color:#f2c230">{LABEL[l]}</a>' for l in LANGS)))
        PAGES.remove("/404.html")


# ---------------------------------------------------------------- crop x mandi pages (rendered by worker.js)
RATE_STR = {
 "hi": {"h1": "{mandi} में {crop} का भाव आज", "title": "{mandi} में {crop} का भाव आज {date} – {price}/क्विंटल",
        "desc": "{date}: {mandi} ({district}, {state}) में {crop} का औसत भाव {price}, न्यूनतम {min}, अधिकतम {max} प्रति क्विंटल। पिछली {n} रिपोर्ट का रुझान।",
        "modal": "औसत भाव", "min": "न्यूनतम", "max": "अधिकतम", "chg": "पिछली रिपोर्ट से", "hist": "भाव का इतिहास", "last": "पिछली {n} रिपोर्ट, ₹ प्रति क्विंटल",
        "date": "तारीख़", "others": "{mandi} में दूसरी फ़सलें", "near": "{district} की दूसरी मंडियों में {crop}", "mandi_link": "{mandi} के सभी भाव →",
        "state_link": "{state} की सभी मंडियों में {crop} →", "old": "आख़िरी रिपोर्ट: {date}", "msp": "MSP ({season}): {msp}", "above": "MSP से ऊपर", "below": "MSP से नीचे",
        "per_q": "₹ प्रति क्विंटल", "kg": "/किलो", "home": "होम", "one": "सिर्फ़ एक रिपोर्ट है; रुझान अगली रिपोर्ट से दिखेगा।"},
 "en": {"h1": "{crop} price in {mandi} today", "title": "{crop} price in {mandi} today {date} – {price}/quintal",
        "desc": "{date}: {crop} modal price {price} at {mandi} ({district}, {state}); min {min}, max {max} per quintal. Trend of the last {n} reports.",
        "modal": "Modal price", "min": "Min", "max": "Max", "chg": "Since last report", "hist": "Price history", "last": "Last {n} reports, ₹ per quintal",
        "date": "Date", "others": "Other crops at {mandi}", "near": "{crop} in other mandis of {district}", "mandi_link": "All prices at {mandi} →",
        "state_link": "{crop} in every mandi of {state} →", "old": "Last reported: {date}", "msp": "MSP ({season}): {msp}", "above": "above MSP", "below": "below MSP",
        "per_q": "₹ per quintal", "kg": "/kg", "home": "Home", "one": "Only one report so far; the trend appears from the next report."},
}

def write_rate_data(rows, latest):
    """Per-mandi JSON + a page shell and strings per language; worker.js renders /<lang>/rate/<crop>/<state>/<district>/<mandi>/."""
    out = os.path.join(OUT, "r")
    names = defaultdict(dict)                      # row id -> lang -> (ch, sth, dih, mkh)
    meta = {}
    for lang in LANGS:
        use_lang(lang, rows)
        for r in rows: names[id(r)][lang] = (r["ch"], r["sth"], r["dih"], r["mkh"])
        st = dict(RATE_STR.get(lang) or {**RATE_STR["en"], **CAT[lang].get("rate", {})})
        st["months"] = MONTHS if lang == "hi" else C("months", MONTHS_EN)
        st["updated"] = updated_line()
        st["prefix"] = P
        msp_lbl = {}
        for cs in MSP["crops"]:
            m = msp_of(cs)
            if m: msp_lbl[cs] = [m[0], m[1]]
        st["mspv"] = msp_lbl
        os.makedirs(out, exist_ok=True)
        json.dump(st, open(os.path.join(out, f"_t.{lang}.json"), "w", encoding="utf8"), ensure_ascii=False, separators=(",", ":"))
        shell = page("/__PATH__/", "__TITLE__", "__DESC__", "__BODY__", ret=True)
        open(os.path.join(out, f"_shell.{lang}.html"), "w", encoding="utf8").write(shell)
    use_lang("hi", rows)
    by_m = defaultdict(list)
    for r in rows: by_m[(r["sts"], r["dis"], r["mks"])].append(r)
    by_d = defaultdict(list)
    for r in rows: by_d[(r["sts"], r["dis"])].append(r)
    urls = []
    for (st, di, mk), mr in by_m.items():
        others = {}
        for r in by_d[(st, di)]:
            others.setdefault(r["mks"], {l: names[id(r)][l][3] for l in LANGS})
        crops = []
        for r in sorted(mr, key=lambda r: names[id(r)]["en"][0]):
            near = sorted({(x["mks"], x["md"]) for x in by_d[(st, di)] if x["cs"] == r["cs"] and x["mks"] != mk}, key=lambda t: (-t[1], t[0]))[:6]
            crops.append({"cs": r["cs"], "vn": r["vn"], "ch": {l: names[id(r)][l][0] for l in LANGS},
                          "h": [[d, mn, mx, md] for d, mn, mx, md in r["hist"]], "near": [list(t) for t in near]})
            urls.append(f'/rate/{r["cs"]}/{st}/{di}/{mk}/')
        r0 = mr[0]
        doc = {"sts": st, "dis": di, "mks": mk, "latest": latest,
               "n": {l: {"sth": names[id(r0)][l][1], "dih": names[id(r0)][l][2], "mkh": names[id(r0)][l][3]} for l in LANGS},
               "others": others, "crops": crops}
        p = os.path.join(out, st, di)
        os.makedirs(p, exist_ok=True)
        json.dump(doc, open(os.path.join(p, mk + ".json"), "w", encoding="utf8"), ensure_ascii=False, separators=(",", ":"))
    return sorted(set(urls))

def build():
    global UPDATED
    rows, latest = load()
    try:
        f = json.load(open(os.path.join(DATA, "latest.json"), encoding="utf8"))["fetched"]
        t = datetime.datetime.fromisoformat(f.replace("Z", "+00:00")) + datetime.timedelta(hours=5, minutes=30)
        UPDATED = (t.date().isoformat(), t.strftime("%H:%M"))
    except Exception:
        UPDATED = None
    if os.path.isdir(OUT): shutil.rmtree(OUT)
    os.makedirs(OUT)
    shutil.copytree(os.path.join(HERE, "assets"), os.path.join(OUT, "assets"))
    for f in ("favicon.svg", "_headers", "robots.txt"):
        if os.path.exists(os.path.join(HERE, "static", f)): shutil.copy(os.path.join(HERE, "static", f), OUT)
    for lang in sorted(LANGS, key=lambda l: l not in REGION):   # regional first, so the others know which pages exist
        lrows = [r for r in rows if r["sts"] == REGION[lang]] if lang in REGION else rows
        if not lrows:
            BUILT[lang] = set(); continue
        n0 = len(PAGES)
        use_lang(lang, lrows)
        build_lang(lrows, latest)
        if lang in REGION:
            BUILT[lang] = {p[len(pfx(lang)):] for p in PAGES[n0:]}
    rate_urls = write_rate_data(rows, latest)
    use_lang("hi", rows)
    locs = [f"{BASE}{p}" for p in PAGES]
    locs += [f"{BASE}{pfx(l)}{u}" for u in rate_urls for l in LANGS
             if l not in REGION or u.split("/")[3] == REGION[l]]
    # sitemap index: Google allows at most 50,000 URLs per sitemap file
    parts = [locs[i:i + 40000] for i in range(0, len(locs), 40000)]
    for i, part in enumerate(parts, 1):
        open(os.path.join(OUT, f"sitemap-{i}.xml"), "w", encoding="utf8").write(
            '<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
            + "".join(f"<url><loc>{u}</loc><lastmod>{latest}</lastmod></url>" for u in part) + "</urlset>")
    open(os.path.join(OUT, "sitemap.xml"), "w", encoding="utf8").write(
        '<?xml version="1.0" encoding="UTF-8"?><sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        + "".join(f"<sitemap><loc>{BASE}/sitemap-{i}.xml</loc><lastmod>{latest}</lastmod></sitemap>" for i in range(1, len(parts) + 1))
        + "</sitemapindex>")
    open(os.path.join(OUT, "robots.txt"), "w").write(f"User-agent: *\nAllow: /\nSitemap: {BASE}/sitemap.xml\n")
    if CFG["ads"]:   # AdSense needs ads.txt at the site root to authorise the account
        open(os.path.join(OUT, "ads.txt"), "w").write(f"google.com, {CFG['ads'].replace('ca-', '')}, DIRECT, f08c47fec0942fa0\n")
    json.dump({k: sorted(v) for k, v in unmapped.items()}, open(os.path.join(HERE, "unmapped.json"), "w", encoding="utf8"), ensure_ascii=False, indent=1)
    states = len({r["sts"] for r in rows}); crops = len({r["cs"] for r in rows})
    print(f"rate pages: {len(rate_urls)} x {len(LANGS)} languages (worker)")
    print(f"built {len(PAGES)} pages ({', '.join(LANGS)}) for {latest}: {len(rows)} rows, {states} states, {crops} crops; unmapped: " + ", ".join(f"{k} {len(v)}" for k, v in unmapped.items()))

if __name__ == "__main__":
    build()
