// Serves the static site, and renders crop x mandi pages (/rate/<crop>/<state>/<district>/<mandi>/,
// also under /en/ and /kn/) from the per-mandi JSON that build.py writes to /r/.
// /__probe checks whether data.gov.in answers from Cloudflare (never shows the key).
const RES = "9ef84268-d588-465a-a308-a864a43d0070";
const SAMPLE = "579b464db66ec23bdd000001cdd3946e44ce4aad7209ff7b23ac571b"; // data.gov.in's public sample key
const RATE = /^\/(?:([a-z]{2})\/)?rate\/([a-z0-9-]+)\/([a-z0-9-]+)\/([a-z0-9-]+)\/([a-z0-9-]+)(\/?)$/;

export default {
  async fetch(req, env) {
    const u = new URL(req.url);
    if (u.pathname === "/__probe") return probe(req, env);
    const m = u.pathname.match(RATE);
    if (m) {
      if (!m[6]) return Response.redirect(u.origin + u.pathname + "/" + u.search, 301);
      try {
        const res = await ratePage(env, u, m[1] || "hi", m[2], m[3], m[4], m[5]);
        if (res) return res;
      } catch (e) {
        console.log("rate page error", u.pathname, String(e));
      }
      const nf = await env.ASSETS.fetch(new Request(new URL("/404.html", u)));
      return new Response(nf.body, { status: 404, headers: { "content-type": "text/html; charset=utf-8" } });
    }
    return env.ASSETS.fetch(req);
  },
};

const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fill = (tpl, o) => tpl.replace(/\{(\w+)\}/g, (_, k) => (k in o ? o[k] : `{${k}}`));

function inr(n) {
  n = Math.round(n);
  let s = String(Math.abs(n));
  if (s.length > 3) {
    let h = s.slice(0, -3), out = [];
    while (h.length > 2) { out.unshift(h.slice(-2)); h = h.slice(0, -2); }
    if (h) out.unshift(h);
    s = out.join(",") + "," + s.slice(-3);
  }
  return (n < 0 ? "-" : "") + "₹" + s;
}

async function asset(env, u, path, type) {
  const r = await env.ASSETS.fetch(new Request(new URL(path, u)));
  if (!r.ok) return null;
  return type === "json" ? r.json() : r.text();
}

async function ratePage(env, u, lang, cs, st, di, mk) {
  const [doc, t, shell] = await Promise.all([
    asset(env, u, `/r/${st}/${di}/${mk}.json`, "json"),
    asset(env, u, `/r/_t.${lang}.json`, "json"),
    asset(env, u, `/r/_shell.${lang}.html`, "text"),
  ]);
  if (!doc || !t || !shell) return null;
  const vars = doc.crops.filter((c) => c.cs === cs);
  if (!vars.length) return null;

  const P = t.prefix, n = doc.n[lang];
  const day = (iso) => { const [y, mo, d] = iso.split("-").map(Number); return `${d} ${t.months[mo - 1]} ${y}`; };
  const sday = (iso) => { const [, mo, d] = iso.split("-").map(Number); return `${d} ${t.months[mo - 1]}`; };
  const crop = vars[0].ch[lang];
  const main = vars.reduce((a, b) => (b.h.length > a.h.length ? b : a));
  const last = main.h[main.h.length - 1];       // [date, min, max, modal]
  const o = { crop: esc(crop), mandi: esc(n.mkh), district: esc(n.dih), state: esc(n.sth) };

  let body = "";
  // breadcrumbs
  const crumbs = [[`${P}/`, t.home], [`${P}/${st}/`, n.sth], [`${P}/${st}/${di}/`, n.dih], [`${P}/${st}/${di}/${mk}/`, n.mkh], [null, crop]];
  body += `<nav class="crumbs pad" aria-label="breadcrumb"><div class="wrap">` +
    crumbs.map(([h, x]) => (h ? `<a href="${h}">${esc(x)}</a>` : `<span>${esc(x)}</span>`)).join(" › ") + `</div></nav>`;
  const ld = { "@context": "https://schema.org", "@type": "BreadcrumbList", itemListElement: crumbs.map(([h, x], i) => ({ "@type": "ListItem", position: i + 1, name: x, item: u.origin + (h || u.pathname) })) };
  body += `<script type="application/ld+json">${JSON.stringify(ld).replace(/</g, "\\u003c")}</script>`;

  // board with today's figures
  const prev = main.h.length > 1 ? main.h[main.h.length - 2][3] : null;
  const chg = prev == null ? "–" : (last[3] - prev === 0 ? "0" : `${last[3] > prev ? "▲" : "▼"} ${inr(Math.abs(last[3] - prev))}`);
  body += `<section class="board pad"><div class="wrap"><h1>${fill(t.h1, o)}</h1>` +
    `<p class="sub"><b>${esc(n.dih)}, ${esc(n.sth)}</b> · ${esc(day(last[0]))} · ${esc(t.per_q)}</p>${t.updated}` +
    (last[0] !== doc.latest ? `<p class="upd">${esc(fill(t.old, { date: day(last[0]) }))}</p>` : "") +
    `<div class="rates">` +
    [[t.modal, inr(last[3]), `₹${(last[3] / 100).toFixed(2)}${t.kg}`], [t.min, inr(last[1]), ""], [t.max, inr(last[2]), ""], [t.chg, chg, ""]]
      .map(([k, v, s]) => `<div class="rate"><span class="n">${esc(k)}</span><span class="v">${esc(v)}</span><span class="m">${esc(s)}</span></div>`).join("") +
    `</div></div></section>`;

  // MSP line
  const msp = t.mspv[cs];
  if (msp) {
    const d = Math.round(last[3] - msp[0]);
    const gap = d === 0 ? "" : ` <span class="gap ${d > 0 ? "up" : "dn"}">${inr(Math.abs(d))} ${esc(d > 0 ? t.above : t.below)}</span>`;
    body += `<section class="pad"><div class="wrap"><div class="msp"><div class="mv"><b>${esc(fill(t.msp, { season: msp[1], msp: inr(msp[0]) }))}</b>${gap}</div></div></div></section>`;
  }

  // history: chart + table per variety
  for (const v of vars) {
    body += `<section class="pad"><div class="wrap"><h2>${esc(t.hist)}${v.vn ? ` · ${esc(v.vn)}` : ""}</h2>`;
    body += `<p class="lede">${esc(fill(t.last, { n: v.h.length }))}</p>`;
    body += v.h.length > 1 ? chart(v.h, sday) : `<p class="lede">${esc(t.one)}</p>`;
    const rows = v.h.slice(-30).reverse().map((r) =>
      `<tr><td>${esc(day(r[0]))}</td><td class="num">${inr(r[1])}</td><td class="num">${inr(r[2])}</td><td class="num"><b>${inr(r[3])}</b></td></tr>`).join("");
    body += `<div class="scroll"><table><thead><tr><th>${esc(t.date)}</th><th class="num">${esc(t.min)}</th><th class="num">${esc(t.max)}</th><th class="num">${esc(t.modal)}</th></tr></thead><tbody>${rows}</tbody></table></div></div></section>`;
  }

  // same crop in nearby mandis
  if (main.near.length) {
    body += `<section class="pad"><div class="wrap"><h2>${fill(t.near, o)}</h2><div class="tiles">` +
      main.near.map(([k, md]) => `<a class="tile" href="${P}/rate/${cs}/${st}/${di}/${k}/"><b>${esc((doc.others[k] || {})[lang] || k)}</b><span>${inr(md)}</span></a>`).join("") + `</div></div></section>`;
  }
  // other crops at this mandi
  const seen = new Set([cs]);
  const others = doc.crops.filter((c) => !seen.has(c.cs) && seen.add(c.cs));
  if (others.length) {
    body += `<section class="pad"><div class="wrap"><h2>${fill(t.others, o)}</h2><div class="chips">` +
      others.map((c) => `<a href="${P}/rate/${c.cs}/${st}/${di}/${mk}/">${esc(c.ch[lang])}</a>`).join("") + `</div>` +
      `<p class="more" style="margin-top:16px"><a href="${P}/${st}/${di}/${mk}/">${fill(t.mandi_link, o)}</a> · <a href="${P}/bhav/${cs}/${st}/">${fill(t.state_link, o)}</a></p></div></section>`;
  }

  const sd = sday(last[0]);
  const title = fill(t.title, { crop, mandi: n.mkh, date: sd, price: inr(last[3]) });
  const desc = fill(t.desc, { crop, mandi: n.mkh, district: n.dih, state: n.sth, date: day(last[0]), price: inr(last[3]), min: inr(last[1]), max: inr(last[2]), n: main.h.length });
  const path = `/rate/${cs}/${st}/${di}/${mk}/`;
  const html = shell.split("/__PATH__/").join(path).split("__TITLE__").join(esc(title)).split("__DESC__").join(esc(desc)).replace("__BODY__", body);
  return new Response(html, { headers: { "content-type": "text/html; charset=utf-8", "cache-control": "public, max-age=900" } });
}

// Modal price line over a min-max band, India-style rupee labels.
function chart(h, sday) {
  const W = 480, H = 240, L = 72, R = 10, T = 14, B = 34;
  const lo = Math.min(...h.map((r) => r[1])), hi = Math.max(...h.map((r) => r[2]));
  const pad = (hi - lo) * 0.08 || hi * 0.05 || 1;
  const y0 = lo - pad, y1 = hi + pad;
  const x = (i) => L + (i * (W - L - R)) / Math.max(1, h.length - 1);
  const y = (v) => T + ((y1 - v) * (H - T - B)) / (y1 - y0);
  const band = h.map((r, i) => `${x(i).toFixed(1)},${y(r[2]).toFixed(1)}`).concat(h.slice().reverse().map((r, j) => `${x(h.length - 1 - j).toFixed(1)},${y(r[1]).toFixed(1)}`)).join(" ");
  const line = h.map((r, i) => `${x(i).toFixed(1)},${y(r[3]).toFixed(1)}`).join(" ");
  const ticks = [y0 + (y1 - y0) * 0.1, (y0 + y1) / 2, y1 - (y1 - y0) * 0.1];
  const grid = ticks.map((v) => `<line x1="${L}" x2="${W - R}" y1="${y(v).toFixed(1)}" y2="${y(v).toFixed(1)}" class="g"/><text x="${L - 6}" y="${(y(v) + 4).toFixed(1)}" text-anchor="end">${inr(Math.round(v / 10) * 10)}</text>`).join("");
  const lastI = h.length - 1;
  const xl = `<text x="${L}" y="${H - 8}">${esc(sday(h[0][0]))}</text><text x="${W - R}" y="${H - 8}" text-anchor="end">${esc(sday(h[lastI][0]))}</text>`;
  const dot = `<circle cx="${x(lastI).toFixed(1)}" cy="${y(h[lastI][3]).toFixed(1)}" r="4.5" class="d"/>`;
  return `<div class="chart"><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(`${sday(h[0][0])} – ${sday(h[lastI][0])}: ${inr(h[0][3])} → ${inr(h[lastI][3])}`)}">` +
    `${grid}<polygon points="${band}" class="b"/><polyline points="${line}" class="l"/>${dot}${xl}</svg></div>`;
}

async function probe(req, env) {
  const out = { colo: req.cf && req.cf.colo, visitor_country: req.cf && req.cf.country, own_key: !!env.DATAGOV_KEY };
  const key = env.DATAGOV_KEY || SAMPLE;
  for (const [name, url] of [["api", `https://api.data.gov.in/resource/${RES}?api-key=${key}&format=json&limit=1`], ["agmarknet", "https://agmarknet.gov.in/"]]) {
    const t = Date.now();
    try {
      const r = await fetch(url, { headers: { "user-agent": "Mozilla/5.0 mandi-bhav" } });
      const txt = await r.text();
      const m = txt.match(/"total":\s*"?(\d+)/), d = txt.match(/"arrival_date":\s*"([^"]+)"/);
      out[name] = { status: r.status, ms: Date.now() - t, total: m ? +m[1] : null, date: d ? d[1] : null };
    } catch (e) { out[name] = { error: String(e).slice(0, 200), ms: Date.now() - t }; }
  }
  return new Response(JSON.stringify(out, null, 1), { headers: { "content-type": "application/json", "cache-control": "no-store" } });
}
