# Job alert

A small page that lists open positions at a fixed set of companies and marks the new ones.

- `companies.json` — the companies and where each one's vacancies are read from
- `scrape.py` — fetches all sources and writes `docs/jobs.json` (Python standard library only)
- `docs/index.html` — the page; reads `jobs.json`
- `.github/workflows/update.yml` — runs the scraper four times a day and commits the result

## Run locally

```bash
python3 scrape.py
python3 -m http.server 8000 --directory docs
```

## Add a company

Add an entry to `companies.json`. Supported `source.type` values:

| type | needs | used for |
|---|---|---|
| `teamtailor` | `base` (career site URL) | Teamtailor career sites (`/jobs.rss`) |
| `recruitee` | `slug` | `<slug>.recruitee.com` |
| `ashby` | `slug` | `jobs.ashbyhq.com/<slug>` |
| `greenhouse` | `slug` | Greenhouse boards |
| `lever` | `slug` | `jobs.lever.co/<slug>` |
| `workday` | `host`, `tenant`, `site`, optional `q` | Workday (`*.myworkdayjobs.com`) |
| `oracle` | `host`, `site` | Oracle Recruiting Cloud |
| `sfrmk` | `base`, optional `location` | SuccessFactors career sites (`/search/`) |
| `sfunified` | `base`, optional `location` | newer SuccessFactors career sites |
| `jobindex` | `q`, `match` (regex on company name) | fallback: Jobindex search, can miss vacancies |

## Publish on GitHub Pages

Repository → Settings → Pages → "Deploy from a branch" → branch `main`, folder `/docs`.

"Relevant" is a keyword match on the job title (`RELEVANT` in `scrape.py`); "Denmark" is a match on the location text (`DK`).

## Local refresh for Workday sources

Workday career sites rate-limit GitHub's servers, so those companies are also refreshed from a personal computer:
`local-update.sh` runs `python3 scrape.py --types workday` and pushes `docs/jobs.json`. It is started twice a day by a
launchd agent (`~/Library/LaunchAgents/com.job-alert.local.plist`) from a clone in `~/.job-alert`; log in `~/Library/Logs/job-alert.log`.
