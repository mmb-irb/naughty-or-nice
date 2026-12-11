"""Build the final Santa's list: people.csv + good/naughty draw + quotes written for current people.

Usage: python3 build_list.py PEOPLE_CSV QUOTES_INPUT_JSON QUOTES_DIR OUTPUT_CSV
QUOTES_DIR holds quotes_*.json files, each a list of {"url": ..., "quote": ...}.
"""
import csv
import glob
import json
import sys

people_csv, inputs_json, quotes_dir, out_csv = sys.argv[1:5]

inputs = {p["url"]: p for p in json.load(open(inputs_json))}
quotes = {}
for f in sorted(glob.glob(f"{quotes_dir}/quotes_*.json")):
    for q in json.load(open(f)):
        assert q["url"] not in quotes, f"duplicate quote for {q['url']}"
        assert q["url"] in inputs, f"quote for unknown person {q['url']}"
        quotes[q["url"]] = q["quote"].strip()

rows = list(csv.DictReader(open(people_csv)))
for r in rows:
    if r["status"] == "alumni":
        continue
    assert r["url"] in quotes, f"no quote for {r['name']} ({r['url']})"
    r["list"] = inputs[r["url"]]["list"]
    r["quote"] = quotes[r["url"]]

missing = set(inputs) - set(quotes)
assert not missing, f"{len(missing)} people without quote"

with open(out_csv, "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0]))
    w.writeheader()
    w.writerows(rows)
counts = {}
for r in rows:
    counts[r["list"]] = counts.get(r["list"], 0) + 1
print(f"{len(rows)} people -> {out_csv}: {counts}", file=sys.stderr)
