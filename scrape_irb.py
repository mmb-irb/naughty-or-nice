"""Scrape IRB Barcelona people: current group members and alumni (person pages still online).

Usage: python3 scrape_irb.py CACHE_DIR OUTPUT_CSV
"""
import csv
import html
import json
import re
import sys
import time
import urllib.request
from pathlib import Path

BASE = "https://www.irbbarcelona.org"
UA = "Mozilla/5.0 (santas-list scraper)"
CACHE = Path(sys.argv[1])
OUT = Path(sys.argv[2])
CACHE.mkdir(parents=True, exist_ok=True)


def fetch(path):
    """Fetch a site path (e.g. /en/research/x), cached on disk."""
    f = CACHE / (re.sub(r"[^A-Za-z0-9]+", "_", path).strip("_") + ".html")
    if f.exists():
        return f.read_text()
    req = urllib.request.Request(BASE + path, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as r:
        body = r.read().decode("utf-8")
    f.write_text(body)
    time.sleep(1.0)  # be gentle with the server
    return body


def ld_blocks(h):
    return [json.loads(m) for m in re.findall(r'<script type="application/ld\+json">(.*?)</script>', h, re.S)]


def research_links(h):
    return set(re.findall(r'href="(/en/research/[a-z0-9-]+)"', h))


# 1. Groups
programmes = fetch("/en/research/research-programmes")
group_paths = sorted(set(re.findall(r'<a[^>]+href="(/en/research/[a-z0-9-]+)"', programmes)))
groups = {}  # group path -> (name, set of member paths)
for gp in group_paths:
    h = fetch(gp)
    if "research_group_members_block" not in h:
        continue  # not a group page (programme/strategy pages, person pages...)
    name = html.unescape(re.search(r"<title>(.*?)\s*\|", h, re.S).group(1).strip())
    block = h[h.index("research_group_members_block"):]
    end = block.find("A member of:")
    block = block[:end] if end != -1 else block
    groups[gp] = (name, research_links(block) - {gp})
print(f"{len(groups)} groups", file=sys.stderr)

member_of = {}
for gp, (gname, members) in groups.items():
    for m in members:
        member_of.setdefault(m, []).append(gname)

# 2. Every /research/ page in the sitemap
urls = []
for p in (1, 2, 3):
    sm = fetch(f"/en/sitemap.xml?page={p}")
    urls += re.findall(r"<loc>https://www\.irbbarcelona\.org(/en/research/[^<]+)</loc>", sm)
urls = sorted(set(urls) | set(member_of))
print(f"{len(urls)} research URLs to check", file=sys.stderr)

pages = {}
for i, u in enumerate(urls, 1):  # sequential on purpose: one request at a time
    pages[u] = fetch(u)
    if i % 50 == 0 or i == len(urls):
        print(f"[{i}/{len(urls)}] pages fetched", file=sys.stderr, flush=True)

rows = []
for path, h in pages.items():
    if 'class="node researcher researcher--full' not in h:
        continue
    person = None
    group_ld = None
    for d in ld_blocks(h):
        if d.get("@type") == "ResearchOrganization":
            group_ld = html.unescape(d["name"])
        for item in d.get("@graph", []):
            if item.get("@type") == "ProfilePage":
                person = item["mainEntity"]
    alumni = "researcher--inactive" in h
    left = re.search(r'class="researcher__leftirb"[^>]*>\s*Left IRB Barcelona in ([^<]+?)\s*<', h)
    left_date = left.group(1) if left else ""
    if alumni:
        status, verdict = "alumni", "naughty"
        first = re.sub(r"\s+", " ", html.unescape(person["name"])).strip().split()[0]
        quote = f"Because {first} left IRB Barcelona in {left_date} :(" if left_date else f"Because {first} left IRB Barcelona :("
    else:
        status = "current" if path in member_of else "current (no group)"
        verdict, quote = "", ""  # to be decided
    rows.append({
        "name": re.sub(r"\s+", " ", html.unescape(person["name"])).strip(),
        "job_title": job if isinstance(job := person.get("jobTitle", ""), str) else " - ".join(job),
        "status": status,
        "group": "; ".join(member_of.get(path, [])) or (group_ld or ""),
        "left_date": left_date,
        "list": verdict,
        "quote": quote,
        "url": BASE + path,
    })

# Manual exclusions, reviewed by hand
EXCLUDE = {
    "/en/research/vacant-position",  # not a person
    "/en/research/histology-service",  # not a person
    "/en/research/mouse-mutant-core-facility",  # not a person
    "/en/research/nicholas-simon-berrow",  # old page of Nick Berrow, who is still here
    "/en/research/joan-j-guinovart",  # passed away in 2025, not for a joke list
}
rows = [r for r in rows if r["url"].removeprefix(BASE) not in EXCLUDE]

# One row per name: people often have one page per group they were in.
# A current page wins over alumni pages; among alumni, keep the latest departure date.
by_name = {}
for r in rows:
    by_name.setdefault(r["name"], []).append(r)


def departure_key(r):
    if not r["left_date"]:
        return (0, 0)
    month, year = r["left_date"].split()
    return (int(year), time.strptime(month, "%B").tm_mon)


merged = []
for name, rs in by_name.items():
    current = [r for r in rs if r["status"] != "alumni"]
    if current:
        assert len(current) == 1, f"several current pages for {name}"
        merged.append(current[0])
        continue
    best = dict(max(rs, key=departure_key))
    best["group"] = "; ".join(sorted({g for r in rs for g in r["group"].split("; ") if g}))
    merged.append(best)
print(f"{len(rows) - len(merged)} duplicate pages merged", file=sys.stderr)
rows = merged
for r in rows:
    if r["status"] == "alumni":
        r["name"] += " (alumni)"  # tell them apart from current people with the same name

rows.sort(key=lambda r: (r["status"], r["group"], r["name"]))
with OUT.open("w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0]))
    w.writeheader()
    w.writerows(rows)
print(f"{len(rows)} people -> {OUT}", file=sys.stderr)
