"""Personal IMDb cross-reference. Run locally; never commit generated output.
Downloads official free datasets, matches only exact IMDb IDs, writes local JSON.
"""
import argparse
import csv
import datetime as dt
import gzip
import io
import json
import re
import tempfile
import urllib.request
from pathlib import Path

BASE = "https://datasets.imdbws.com/"
CATALOG = "https://dspy1975.github.io/netflix-catalog-gr/catalog-view.html"
ID = re.compile(r"tt[0-9]+")
def open_data(name, folder):
    return gzip.open(folder / (name + ".tsv.gz"), "rt", encoding="utf-8", newline="")
def number(value):
    return int(value) if value.isdigit() else None
def match(folder, ids):
    records = {}
    with open_data("title.ratings", folder) as f:
        for row in csv.DictReader(f, delimiter="\t"):
            i = row["tconst"]
            if i in ids:
                r = float(row["averageRating"])
                v = number(row["numVotes"])
                if 0 <= r <= 10 and v is not None:
                    records.setdefault(i, {}).update(rating=r, votes=v)
    with open_data("title.basics", folder) as f:
        for row in csv.DictReader(f, delimiter="\t"):
            i = row["tconst"]
            if i not in ids: continue
            m = records.setdefault(i, {})
            y = number(row["startYear"])
            runtime = number(row["runtimeMinutes"])
            if y is not None: m["year"] = y
            if runtime is not None and runtime > 0: m["runtime"] = runtime
            if row["genres"] != "\\N": m["genres"] = row["genres"].split(",")
    episodes = {}
    with open_data("title.episode", folder) as f:
        for row in csv.DictReader(f, delimiter="\t"):
            i = row["parentTconst"]
            if i not in ids: continue
            e = episodes.setdefault(i, [0, set()])
            e[0] += 1
            season = number(row["seasonNumber"])
            if season is not None: e[1].add(season)
    for i, (count, seasons) in episodes.items():
        records.setdefault(i, {}).update(episodeCount=count, seasonCount=len(seasons))
    return records

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", type=Path, default=Path.home() / "Downloads" / "watch-imdb-personal.json")
    p.add_argument("--datasets", type=Path, help="Optional directory containing the three official gzip files.")
    args = p.parse_args()
    with urllib.request.urlopen(CATALOG, timeout=90) as res:
        markup = res.read().decode("utf-8")
    ids = set(re.findall(r'data-title-id="(tt[0-9]+)"', markup))
    if not ids: raise SystemExit("No IMDb IDs in catalog; existing data left untouched.")
    root = Path(__file__).resolve().parents[1]
    out = args.output.expanduser().resolve()
    if out == root or root in out.parents: raise SystemExit("Output must stay outside the public repository.")
    with tempfile.TemporaryDirectory() as tmp:
        folder = args.datasets or Path(tmp)
        if not args.datasets:
            for name in ("title.ratings", "title.basics", "title.episode"):
                url = BASE + name + ".tsv.gz"
                dest = folder / (name + ".tsv.gz")
                with urllib.request.urlopen(url, timeout=120) as res, dest.open("wb") as f:
                    import shutil
                    shutil.copyfileobj(res, f)
        records = match(folder, ids)
    if not records: raise SystemExit("No verified matches; no output.")
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp")
    tmp.write_text(json.dumps({"schema":"watch-imdb-personal-v1","date":dt.datetime.now(dt.timezone.utc).isoformat(),"records":records},ensure_ascii=False,separators=(",",":")),encoding="utf-8")
    tmp.replace(out)
    print(f"Matched {len(records)} / {len(ids)} exact IDs; saved privately: {out}")
if __name__ == "__main__": main()
