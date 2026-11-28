"""Watch Catalog GR: bounded catalog ingestion, dry-run by default.

Public snapshots are not written without explicitly confirming publication rights
and API quotas. Never print credentials, raw responses, or request URLs.
"""
import argparse
import datetime as dt
import json
import os
import re
import time
import urllib.parse
import urllib.request
import urllib.error
from pathlib import Path

BASE = "https://api.movieofthenight.com/v4/"
REGION = "gr"
ROOT = Path(__file__).resolve().parents[1]
API_KEY = os.environ.get("MOTN_API_KEY", "").strip()
OMDB_KEY = os.environ.get("OMDB_API_KEY", "").strip()
if OMDB_KEY.startswith(("https://", "http://")):
    OMDB_KEY = urllib.parse.parse_qs(urllib.parse.urlsplit(OMDB_KEY).query).get("apikey", [""])[0].strip()
class Stop(Exception):
    pass

def request(url, params, headers=None):
    req = urllib.request.Request(url + "?" + urllib.parse.urlencode(params), headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=30) as res:
            return json.load(res)
    except urllib.error.HTTPError as exc:
        raise Stop(f"Provider returned HTTP {exc.code}; no retry or publication.") from None
    except Exception:
        raise Stop("Provider request failed; no publication.") from None

def motn(endpoint, params):
    if not API_KEY:
        raise Stop("MOTN_API_KEY missing")
    return request(BASE+endpoint, params, {"X-API-Key":API_KEY,"Accept":"application/json"})

def scan(catalog, limit):
    rows = {}
    cursor = None
    cursors = set()
    for page in range(limit):
        params = {"country":REGION,"catalogs":catalog+".subscription","series_granularity":"show"}
        if cursor:
            params["cursor"] = cursor
        data = motn("shows/search/filters", params)
        shows = data.get("shows")
        if not isinstance(shows,list) or not isinstance(data.get("hasMore"),bool):
            raise Stop("Invalid page schema")
        added = 0
        for show in shows:
            sid = show.get("id")
            if not sid:
                raise Stop("Missing stable show ID")
            options = show.get("streamingOptions",{}).get(REGION,[])
            matching = [o for o in options if o.get("type")=="subscription" and o.get("service",{}).get("id")==catalog]
            if not matching:
                continue
            if sid not in rows:
                added += 1
            rows[sid] = show
        if data["hasMore"] and (not shows or not added):
            raise Stop("Pagination returned no new eligible records")
        if not data["hasMore"]:
            return rows,True,page+1
        cursor = data.get("nextCursor")
        if not cursor or cursor in cursors:
            raise Stop("Missing/repeated cursor")
        cursors.add(cursor)
        time.sleep(0.25)
    return rows,False,limit

def spoken_languages(data):
    raw=data.get("Language","")
    if not isinstance(raw,str): return []
    return list(dict.fromkeys(x.strip() for x in raw.split(",") if x.strip() and x.strip().lower() not in {"n/a","unknown","none","—"}))

def production_countries(data):
    raw=data.get("Country","")
    if not isinstance(raw,str): return []
    return list(dict.fromkeys(x.strip() for x in raw.split(",") if x.strip() and x.strip().lower() not in {"n/a","unknown","none","—"}))

def metadata(show, rating_budget):
    imdb = show.get("imdbId","")
    rating = None
    votes = None
    omdb_runtime = None
    languages = []
    countries = []
    if re.fullmatch(r"tt\d+",imdb or "") and rating_budget[0]>0:
        if not OMDB_KEY:
            raise Stop("OMDB_API_KEY missing")
        rating_budget[0]-=1
        data = request("https://www.omdbapi.com/",{"i":imdb,"apikey":OMDB_KEY})
        if data.get("Response")=="True" and data.get("imdbID")==imdb:
            languages = spoken_languages(data)
            countries = production_countries(data)
            m=re.fullmatch(r"(\d+)\s+min",str(data.get("Runtime","")).strip(),re.I)
            if m and 0<int(m.group(1))<=1000: omdb_runtime=int(m.group(1))
            try:
                candidate=float(data.get("imdbRating",""))
                rating=candidate if 0<=candidate<=10 else None
            except (ValueError,TypeError):
                pass
            try: votes=int(data.get("imdbVotes","").replace(",",""))
            except (ValueError,TypeError): pass
        elif "limit" in str(data.get("Error","")).lower() or "key" in str(data.get("Error","")).lower():
            raise Stop("OMDb quota or credentials rejected")
        time.sleep(0.2)
    show_type = {"movie":"MOVIE","series":"SHOW"}.get(show.get("showType"))
    if not show_type or not show.get("title"):
        raise Stop("Missing title or unsupported show type")
    runtime = show.get("runtime") if show_type=="MOVIE" else omdb_runtime
    if not isinstance(runtime,(int,float)) or not 0<runtime<=1000: runtime=omdb_runtime
    episodes=show.get("episodeCount") if show_type=="SHOW" else None
    if not isinstance(episodes,int) or not 0<episodes<=100000: episodes=None
    minutes=runtime if show_type=="MOVIE" else runtime*episodes if runtime and episodes else None
    options = [o for o in show.get("streamingOptions",{}).get(REGION,[]) if o.get("type")=="subscription"]
    platforms = sorted({o.get("service",{}).get("name") for o in options if o.get("service",{}).get("name")})
    poster = show.get("imageSet",{}).get("verticalPoster",{})
    return {"id":imdb or show["id"],"imdb":imdb,"title":show["title"],"type":show_type,
            "year":show.get("releaseYear") or show.get("firstAirYear"),"rating":rating,"votes":votes,
            "runtimeMinutes":runtime,"episodeCount":episodes,"watchMinutes":minutes,"languages":languages,"countries":countries,
            "genres":[g["name"] for g in show.get("genres",[]) if g.get("name")],
            "poster":poster.get("w240",""),"description":show.get("overview",""),
            "platforms":platforms,"link":next((o["link"] for o in options if o.get("link")),"")}

def snapshot(path, rows, complete):
    payload={"region":"GR","meta":{"complete":complete,"date":dt.datetime.now(dt.timezone.utc).isoformat(),
             "source":"Streaming Availability API by Movie of the Night; IMDb rating via OMDb"},
             "titles":list(rows.values())}
    old = None
    if path.exists():
        old=json.loads(path.read_text(encoding="utf-8"))
    if old and old.get("meta",{}).get("complete"):
        if not complete or len(rows)<0.85*len(old["titles"]):
            raise Stop("Previous complete catalog protected from incomplete or anomalous replacement")
    return json.dumps(payload,ensure_ascii=False,separators=(",",":"))+"\n"

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--pages",type=int,default=2)
    parser.add_argument("--ratings",type=int,default=5)
    parser.add_argument("--publish",action="store_true")
    parser.add_argument("--all-platforms",action="store_true",help="Check the primary services supported in Greece")
    args=parser.parse_args()
    if not 1<=args.pages<=1000 or not 0<=args.ratings<=900:
        raise Stop("Unsafe per-run budget")
    if args.publish and os.environ.get("CATALOG_PUBLICATION_AUTHORIZED")!="yes":
        raise Stop("Public snapshot disabled until provider rights and quota are confirmed")
    ids=["netflix"]
    if args.publish or args.all_platforms:
        country=motn("countries/gr",{})
        services=country.get("services")
        if isinstance(services,dict):
            available=set(services)
        elif isinstance(services,list):
            available={x.get("id") for x in services if isinstance(x,dict)}
        else:
            raise Stop("Unexpected country services schema")
        if "netflix" not in available:
            raise Stop("Netflix is not listed for Greece")
        requested=["netflix","disney","apple","max","prime","mubi","curiosity","crunchyroll","zee5"]
        ids=[x for x in requested if x in available]
        print("Supported requested services:",", ".join(ids))
        print("Not listed by provider:",", ".join(x for x in requested if x not in available) or "none")
    all_shows={}
    membership={}
    finished={}
    for service in ids:
        rows,complete,pages=scan(service,args.pages)
        all_shows.update(rows)
        membership[service]=set(rows)
        finished[service]=complete
        print(f"{service}: {len(rows)} distinct eligible titles in {pages} pages; exhausted={complete}")
    budget=[args.ratings]
    if not args.publish:
        count=0
        rated=0
        for show in list(all_shows.values())[:args.ratings]:
            item=metadata(show,budget)
            count+=1
            rated+=item["rating"] is not None
        print(f"Normalized {count} records; verified IMDb rating present for {rated}. No data exported.")
        return
    if not all(finished.values()):
        raise Stop("At least one catalog is incomplete; no replacement published")
    if len(all_shows)>args.ratings:
        raise Stop("Rating request budget insufficient for complete refresh; no replacement published")
    normalized={sid:metadata(show,budget) for sid,show in all_shows.items()}
    netflix={normalized[sid]["id"]:normalized[sid] for sid in membership["netflix"]}
    other_ids=set().union(*(membership[x] for x in ids if x!="netflix"))
    other={normalized[sid]["id"]:normalized[sid] for sid in other_ids if normalized[sid]["rating"] is not None and normalized[sid]["rating"]>=7}
    if not netflix or not other:
        raise Stop("Empty catalog refused")
    outputs=[(ROOT/"catalog.json",snapshot(ROOT/"catalog.json",netflix,True)),
             (ROOT/"other-catalog.json",snapshot(ROOT/"other-catalog.json",other,True))]
    for path,data in outputs:
        tmp=path.with_suffix(".tmp")
        tmp.write_text(data,encoding="utf-8")
        tmp.replace(path)
    print("Validated output files written.")
if __name__=="__main__":
    try: main()
    except Stop as exc: raise SystemExit(str(exc)) from None
