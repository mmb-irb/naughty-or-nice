"""For each current person in people.csv: pick good/naughty at random and find their latest paper.

Papers come from the Europe PMC API (Google Scholar has no API and blocks scripts),
restricted to IRB Barcelona affiliations. Also attaches a description of the person's group.

Usage: python3 fetch_papers.py PEOPLE_CSV PAGE_CACHE_DIR EPMC_CACHE_DIR OUTPUT_JSON
"""
import csv
import glob
import html
import json
import random
import re
import sys
import time
import unicodedata
import urllib.parse
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

PEOPLE, PAGES, EPMC, OUT = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4])
EPMC.mkdir(parents=True, exist_ok=True)
API = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
AFF = '(AFF:"IRB Barcelona" OR AFF:"Institute for Research in Biomedicine")'
SEED = 2026  # fixed so the good/naughty draw is reproducible


def epmc(query, count_only=False):
    """Search Europe PMC. Sorting makes empty searches very slow (~20 s), so count hits first."""
    suffix = "_count" if count_only else ""
    f = EPMC / (re.sub(r"[^A-Za-z0-9]+", "_", query).strip("_") + suffix + ".json")
    if f.exists():
        return json.loads(f.read_text())
    if count_only:
        params = urllib.parse.urlencode({"query": query, "format": "json", "pageSize": 1})
    else:
        params = urllib.parse.urlencode({
            "query": query, "format": "json", "resultType": "core",
            "pageSize": 5, "sort": "P_PDATE_D desc",
        })
    req = urllib.request.Request(f"{API}?{params}", headers={"User-Agent": "santas-list-script"})
    # Agreed exception to the no-fallback rule: Europe PMC is flaky, retry and let the caller skip.
    for attempt in range(1, 4):
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                data = json.load(r)
            break
        except (TimeoutError, urllib.error.URLError) as e:
            if attempt == 3:
                raise
            print(f"  retry {attempt} for {query!r}: {e}", file=sys.stderr, flush=True)
            time.sleep(5)
    f.write_text(json.dumps(data))
    time.sleep(1.0)  # be gentle with the API
    return data


def latest_paper(name):
    toks = name.split()
    surnames = [toks[-1]] + ([toks[1]] if len(toks) > 2 else [])
    for surname in surnames:
        query = f'AUTH:"{surname} {toks[0][0]}" AND {AFF}'
        full = EPMC / (re.sub(r"[^A-Za-z0-9]+", "_", query).strip("_") + ".json")
        if not full.exists() and epmc(query, count_only=True)["hitCount"] == 0:
            continue
        res = epmc(query)["resultList"]["result"]
        with_abstract = [r for r in res if r.get("abstractText")]
        if with_abstract:
            p = with_abstract[0]
            abstract = re.sub(r"<[^>]+>", "", html.unescape(p["abstractText"]))
            return {"title": re.sub(r"<[^>]+>", "", p["title"]), "year": p.get("pubYear", ""),
                    "abstract": abstract[:1200]}
    return None


def group_descriptions():
    """Group/facility name -> short description, from the cached site pages."""
    out = {}
    for f in glob.glob(str(PAGES / "en_research_*.html")):
        h = Path(f).read_text()
        title = re.search(r"<title>(.*?)\s*\|", h, re.S)
        if not title:
            continue
        name = html.unescape(title.group(1).strip())
        if "research-group--full" in h:
            text = html.unescape(re.sub(r"<[^>]+>", " ", h[h.find("research-group--full"):]))
            text = re.sub(r"\s+", " ", text)
            m = re.search(r"Research interests (.{50,700}?\.)\s", text)
            if m:
                out[name] = m.group(1)
                continue
        meta = re.search(r'<meta name="description" content="([^"]{50,})"', h)
        if meta and "researcher--full" not in h:
            out[name] = html.unescape(meta.group(1))[:700]
    return out


people = [r for r in csv.DictReader(open(PEOPLE)) if r["status"] != "alumni"]
people.sort(key=lambda r: r["url"])
rng = random.Random(SEED)
verdicts = ["good"] * (len(people) // 2) + ["naughty"] * (len(people) - len(people) // 2)
rng.shuffle(verdicts)
# A couple of naughty people get the (lab-themed) serial killer joke
serial_killers = set(rng.sample([p["url"] for p, v in zip(people, verdicts) if v == "naughty"], 2))

descs = group_descriptions()
done = 0
failed = []


def process(item):
    global done
    p, verdict = item
    groups = [g for g in p["group"].split("; ") if g]
    try:
        paper = latest_paper(unicodedata.normalize("NFC", p["name"]))
        found = f'paper {paper["year"]}' if paper else "no paper"
    except (TimeoutError, urllib.error.URLError) as e:  # agreed exception: skip and go on
        paper, found = None, f"FAILED ({e}), falls back to group description"
        failed.append(p["name"])
    done += 1
    print(f"[{done}/{len(people)}] {p['name']}: {found}", file=sys.stderr, flush=True)
    return {
        "url": p["url"], "name": p["name"], "job_title": p["job_title"], "group": p["group"],
        "list": verdict,
        "serial_killer": p["url"] in serial_killers,
        "paper": paper,
        "group_description": " ".join(descs.get(g, "") for g in groups).strip(),
    }


with ThreadPoolExecutor(2) as ex:  # two requests at a time
    out = list(ex.map(process, zip(people, verdicts)))
if failed:
    print(f"{len(failed)} people failed (no paper): {', '.join(failed)}", file=sys.stderr)
OUT.write_text(json.dumps(out, indent=1, ensure_ascii=False))
n_paper = sum(1 for o in out if o["paper"])
n_desc = sum(1 for o in out if not o["paper"] and o["group_description"])
print(f"{len(out)} people: {n_paper} with paper, {n_desc} only group description, "
      f"{len(out) - n_paper - n_desc} with nothing", file=sys.stderr)
