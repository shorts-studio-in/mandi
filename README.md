# आज का मंडी भाव

Daily mandi prices in simple Hindi, from the Government of India's Agmarknet data (data.gov.in).

## How it runs (no daily work)
1. **GitHub Action** `.github/workflows/fetch.yml` runs at 19:10 and 08:10 IST: `fetch.py` downloads all-India prices, keeps the published states in `data/days/` (120 days), and commits.
2. **Cloudflare** (Workers, connected to this repo) rebuilds on every push: build command `python3 build.py`, deploy command `npx wrangler deploy`. Output is `site/`.

## Setup (once)
- GitHub → repo Settings → Secrets and variables → Actions → New secret `DATAGOV_KEY` = your data.gov.in API key.
- Cloudflare → Workers & Pages → Create → Import a repository → this repo. Build command `python3 build.py`, deploy command `npx wrangler deploy`.
- Add the custom domain in Cloudflare, then set `base` in `config.json`.
- Optional in `config.json`: `ads` (AdSense client id), `goatcounter` (code), `whatsapp` (channel link), more `states`.

## Files
- `fetch.py`: API → `data/latest.json` + `data/days/YYYY-MM-DD.json` rows `[state, district, market, commodity, variety, grade, min, max, modal]`. Refuses to save if fewer than 1,500 rows came back; skips impossible rows.
- `build.py`: every page in Hindi (root) and English (/en/): home, state, district (where-to-sell comparison), mandi (change + trend), crop, crop-in-state; sitemap.
- `names.json`: Hindi names for crops, districts, markets. Anything missing is listed in `unmapped.json` after each build, shown in English until added.
- `test/check.py`: builds from a synthetic multi-day fixture (never published) and checks trend, stale labels and prices.
