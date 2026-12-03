// Serves the static site. /__probe checks whether data.gov.in answers from Cloudflare (never shows the key).
const RES = "9ef84268-d588-465a-a308-a864a43d0070";
const SAMPLE = "579b464db66ec23bdd000001cdd3946e44ce4aad7209ff7b23ac571b"; // data.gov.in's public sample key
export default {
  async fetch(req, env) {
    const u = new URL(req.url);
    if (u.pathname === "/__probe") {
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
    return env.ASSETS.fetch(req);
  },
};
