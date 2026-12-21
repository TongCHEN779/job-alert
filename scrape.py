#!/usr/bin/env python3
"""Fetch open positions for the companies in companies.json and write docs/jobs.json.

Standard library only. Run:  python3 scrape.py
Each company has a "source" describing where its vacancies are read from:
  teamtailor / recruitee / ashby / greenhouse / lever / workday / oracle / sfrmk  -> the company's own recruiting system
  jobindex                                                               -> Jobindex search feed (fallback, less complete)
"""
import datetime as dt
import html
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(ROOT, "docs", "jobs.json")
UA = {"User-Agent": "Mozilla/5.0 (compatible; job-alert/1.0)", "Accept": "*/*", "Accept-Language": "en"}

# Titles that look relevant to an ML / optimization research profile.
RELEVANT = re.compile(
    r"machine learning|\bML\b|\bAI\b|artificial intelligence|deep learning|data scien|research|scientist|"
    r"algorithm|optimi[sz]ation|computer vision|signal processing|\bDSP\b|\bNLP\b|\bLLM\b|applied math|"
    r"quantitative|\bquant\b|statistic|modell?ing|simulation|\bPhD\b|postdoc|perception|speech|audio ai|"
    r"neural|embedded ai|edge ai|model compression",
    re.I,
)
DK = re.compile(
    r"denmark|danmark|\bDK\b|copenhagen|k[øo]benhavn|kbh|aarhus|århus|odense|aalborg|ballerup|lyngby|herlev|"
    r"br[øo]ndby|br[øo]nsh[øo]j|sm[øo]rum|aller[øo]d|lynge|vedb[æa]k|h[øo]rsholm|roskilde|s[øo]borg|gladsaxe|"
    r"struer|virum|n[æa]rum|hiller[øo]d|taastrup|frederiksberg|valby|glostrup|kgs\.",
    re.I,
)


def get(url, data=None, headers=None, timeout=30, tries=2):
    h = dict(UA)
    h.update(headers or {})
    last = None
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=h), timeout=timeout) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(5 + 15 * i)
    raise last


def clean(s):
    return re.sub(r"\s+", " ", html.unescape(s or "")).strip()


def iso(s):
    """Best-effort date -> YYYY-MM-DD ('' when unknown)."""
    if not s:
        return ""
    s = str(s).strip()
    m = re.match(r"(\d{4}-\d{2}-\d{2})", s)
    if m:
        return m.group(1)
    for fmt in ("%a, %d %b %Y %H:%M:%S %z", "%a, %d %b %Y %H:%M:%S %Z", "%d %b %Y"):
        try:
            return dt.datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            pass
    return ""


# ---------------------------------------------------------------- adapters
def teamtailor(src):
    root = ET.fromstring(get(src["base"].rstrip("/") + "/jobs.rss"))
    ns = {"tt": "https://teamtailor.com/locations"}
    out = []
    for it in root.iter("item"):
        locs = []
        for loc in it.iter("{https://teamtailor.com/locations}location"):
            parts = [clean(loc.findtext("tt:city", "", ns)), clean(loc.findtext("tt:country", "", ns))]
            locs.append(", ".join(p for p in parts if p))
        remote = clean(it.findtext("remoteStatus", ""))
        out.append({"title": clean(it.findtext("title")), "url": clean(it.findtext("link")),
                    "location": "; ".join(dict.fromkeys(l for l in locs if l)) or remote,
                    "posted": iso(it.findtext("pubDate"))})
    return out


def recruitee(src):
    j = json.loads(get(f"https://{src['slug']}.recruitee.com/api/offers/"))
    out = []
    for o in j.get("offers", []):
        loc = ", ".join(p for p in [o.get("city"), o.get("country")] if p) or o.get("location", "")
        out.append({"title": clean(o.get("title")), "url": o.get("careers_url", ""), "location": clean(loc),
                    "posted": iso(o.get("published_at") or o.get("created_at"))})
    return out


def ashby(src):
    j = json.loads(get(f"https://api.ashbyhq.com/posting-api/job-board/{src['slug']}"))
    return [{"title": clean(o.get("title")), "url": o.get("jobUrl", ""), "location": clean(o.get("location")),
             "posted": iso(o.get("publishedAt"))} for o in j.get("jobs", [])]


def greenhouse(src):
    j = json.loads(get(f"https://boards-api.greenhouse.io/v1/boards/{src['slug']}/jobs"))
    return [{"title": clean(o.get("title")), "url": o.get("absolute_url", ""),
             "location": clean((o.get("location") or {}).get("name")), "posted": iso(o.get("updated_at"))}
            for o in j.get("jobs", [])]


def lever(src):
    j = json.loads(get(f"https://api.lever.co/v0/postings/{src['slug']}?mode=json"))
    out = []
    for o in j:
        ts = o.get("createdAt")
        posted = dt.datetime.utcfromtimestamp(ts / 1000).date().isoformat() if ts else ""
        out.append({"title": clean(o.get("text")), "url": o.get("hostedUrl", ""),
                    "location": clean((o.get("categories") or {}).get("location")), "posted": posted})
    return out


def workday(src):
    api = f"https://{src['host']}/wday/cxs/{src['tenant']}/{src['site']}/jobs"
    out, offset = [], 0
    while offset < 200:
        body = json.dumps({"limit": 20, "offset": offset, "searchText": src.get("q", ""), "appliedFacets": {}}).encode()
        j = json.loads(get(api, body, {"Content-Type": "application/json", "Accept": "application/json"}))
        posts = j.get("jobPostings", [])
        for p in posts:
            out.append({"title": clean(p.get("title")),
                        "url": f"https://{src['host']}/en-US/{src['site']}{p.get('externalPath', '')}",
                        "location": clean(p.get("locationsText")), "posted": "",
                        "posted_text": clean(p.get("postedOn"))})
        offset += 20
        if len(posts) < 20:
            break
    return out


def oracle(src):
    out, offset = [], 0
    while offset < 1000:
        url = (f"https://{src['host']}/hcmRestApi/resources/latest/recruitingCEJobRequisitions?onlyData=true"
               f"&expand=requisitionList.secondaryLocations"
               f"&finder=findReqs;siteNumber={src['site']},limit=100,offset={offset},sortBy=POSTING_DATES_DESC")
        j = json.loads(get(url, headers={"Accept": "application/json"}))
        rows = [r for item in j.get("items", []) for r in item.get("requisitionList", [])]
        for r in rows:
            out.append({"title": clean(r.get("Title")),
                        "url": f"https://{src['host']}/hcmUI/CandidateExperience/en/sites/{src['site']}/job/{r.get('Id')}",
                        "location": clean(r.get("PrimaryLocation")), "posted": iso(r.get("PostedDate"))})
        offset += 100
        if len(rows) < 100:
            break
    return out


def jobindex(src):
    raw = get("https://www.jobindex.dk/jobsoegning.rss?q=" + urllib.parse.quote(src["q"])).decode("latin-1")
    raw = re.sub(r'encoding="[^"]+"', 'encoding="utf-8"', raw, count=1)
    root = ET.fromstring(raw.encode("utf-8"))
    pat = re.compile(src["match"], re.I)
    out = []
    for it in root.iter("item"):
        title = clean(it.findtext("title"))
        desc = clean(re.sub(r"<[^>]+>", " ", html.unescape(it.findtext("description") or "")))
        # Jobindex is a full-text search: keep only ads that name the company near the top.
        if not pat.search(title) and not pat.search(desc[:400]):
            continue
        out.append({"title": title, "url": clean(it.findtext("link")), "location": "Denmark",
                    "posted": iso(it.findtext("pubDate"))})
    return out


def sfrmk(src):
    """SAP SuccessFactors career site (careers.<company>.com/search/...)."""
    base = src["base"].rstrip("/")
    out, seen, start, total = [], set(), 0, None
    while start < 300:
        page = get(f"{base}/search/?q={urllib.parse.quote(src.get('q', ''))}"
                   f"&locationsearch={urllib.parse.quote(src.get('location', ''))}&startrow={start}").decode("utf-8", "ignore")
        if total is None:
            m = re.search(r"of\s+(?:<b>)?(\d+)(?:</b>)?\s+(?:Jobs|Results)", page, re.I)
            total = int(m.group(1)) if m else 0
        links = list(re.finditer(r'<a[^>]*class="jobTitle-link[^"]*"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', page, re.S))
        new = 0
        for m in links:
            href = html.unescape(m.group(1))
            if href in seen:
                continue
            seen.add(href)
            new += 1
            tail = page[m.end():m.end() + 2500]
            loc = re.search(r'(?:jobLocation|location-value)[^>]*>\s*([^<]+?)\s*<', tail)
            date = re.search(r'(?:jobDate|date-value)[^>]*>\s*([^<]+?)\s*<', tail)
            out.append({"title": clean(re.sub(r"<[^>]+>", "", m.group(2))), "url": base + href,
                        "location": (clean(loc.group(1)) if loc else "") or src.get("location", ""), "posted": iso(clean(date.group(1))) if date else ""})
        if not new or (total and len(out) >= total):
            break
        start += new
    return out


def sfunified(src):
    """SAP SuccessFactors 'unified' career site (jobs.<company>.com/search?...), JSON API."""
    base = src["base"].rstrip("/")
    locale = src.get("locale", "en_GB")
    out, page = [], 0
    while page < 30:
        body = json.dumps({"locale": locale, "pageNumber": page, "sortBy": "", "keywords": src.get("q", ""),
                           "location": src.get("location", ""), "facetFilters": {}, "brand": "", "skills": [],
                           "categoryId": 0, "alertId": "", "rcmCandidateId": ""}).encode()
        j = json.loads(get(base + "/services/recruiting/v1/jobs", body,
                           {"Content-Type": "application/json", "Accept": "application/json"}))
        rows = j.get("jobSearchResult", [])
        for r in rows:
            r = r.get("response", r)
            d = r.get("unifiedStandardStart", "")
            m = re.match(r"(\d{2})/(\d{2})/(\d{4})", d)
            loc = ", ".join(p for p in [r.get("city", ""), " ".join(r.get("jobLocationCountry") or [])] if p)
            out.append({"title": clean(r.get("unifiedStandardTitle")),
                        "url": f"{base}/job/{r.get('unifiedUrlTitle') or r.get('urlTitle')}/{r.get('id')}-{locale}",
                        "location": clean(loc), "posted": f"{m.group(3)}-{m.group(2)}-{m.group(1)}" if m else ""})
        page += 1
        if not rows or len(out) >= j.get("totalJobs", 0):
            break
    return out


ADAPTERS = {f.__name__: f for f in (teamtailor, recruitee, ashby, greenhouse, lever, workday, oracle, sfrmk, sfunified, jobindex)}


# ---------------------------------------------------------------- main
def main():
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--types", help="comma-separated source types to fetch (e.g. workday); other companies keep their last result")
    only = {t.strip() for t in (ap.parse_args().types or "").split(",") if t.strip()}
    companies = json.load(open(os.path.join(ROOT, "companies.json"), encoding="utf-8"))
    prev_status = {}
    today = dt.date.today().isoformat()
    prev, known = {}, set()
    if os.path.exists(OUT):
        try:
            old_data = json.load(open(OUT, encoding="utf-8"))
            prev = {j["url"]: j for j in old_data.get("jobs", [])}
            prev_status = {c["name"]: c for c in old_data.get("companies", [])}
            # Companies already fetched successfully once; a newly added company starts as a baseline, not as "new".
            known = {c["name"] for c in old_data.get("companies", []) if c.get("ok")} | {j["company"] for j in prev.values()}
        except Exception:  # noqa: BLE001
            prev, known = {}, set()

    # Fetch everything first; sources that fail (often a rate limit) get two more rounds after a pause.
    results = {}
    pending = [c for c in companies if not only or c["source"]["type"] in only]
    for rnd in range(3):
        if not pending:
            break
        if rnd:
            time.sleep(60 * rnd)
        failed = []
        for c in pending:
            src = c["source"]
            try:
                results[c["name"]] = (ADAPTERS[src["type"]](src), "")
            except Exception as e:  # noqa: BLE001
                results[c["name"]] = (None, f"{type(e).__name__}: {e}"[:200])
                failed.append(c)
            time.sleep(0.5)
        pending = failed

    jobs, status = [], []
    for c in companies:
        src = c["source"]
        if c["name"] not in results:
            # Not fetched in this run (--types): carry the last result over unchanged.
            jobs.extend(j for j in prev.values() if j["company"] == c["name"])
            if c["name"] in prev_status:
                status.append(prev_status[c["name"]])
            continue
        found, err = results[c["name"]]
        if found is None:
            # Keep what we knew, so a temporary outage does not make jobs look "new" again later.
            kept = [j for j in prev.values() if j["company"] == c["name"]]
            jobs.extend(kept)
            status.append({"name": c["name"], "category": c["category"], "city": c["city"], "careers": c["careers"],
                           "source": src["type"], "ok": False, "error": err, "count": len(kept)})
            print(f"FAIL {c['name']}: {err}", file=sys.stderr)
            continue
        seen = set()
        n = 0
        for j in found:
            if not j["title"] or not j["url"] or j["url"] in seen:
                continue
            seen.add(j["url"])
            old = prev.get(j["url"], {})
            is_dk = bool(DK.search(j.get("location", ""))) or src["type"] == "jobindex"
            if src.get("dk_only") and not is_dk:
                continue  # large international boards: keep only the Danish vacancies
            j.update(company=c["name"], category=c["category"], dk=is_dk,
                     relevant=bool(RELEVANT.search(j["title"])),
                     first_seen=old.get("first_seen", "") if old else (today if c["name"] in known else ""))
            jobs.append(j)
            n += 1
        status.append({"name": c["name"], "category": c["category"], "city": c["city"], "careers": c["careers"],
                       "source": src["type"], "ok": True, "error": "", "count": n})
        print(f"ok   {c['name']}: {n}")

    jobs.sort(key=lambda j: (j.get("first_seen") or "", j.get("posted") or ""), reverse=True)
    data = {"updated": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "companies": status, "jobs": jobs}
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    print(f"{len(jobs)} jobs, {sum(1 for s in status if not s['ok'])} sources failed -> {OUT}")


if __name__ == "__main__":
    main()
