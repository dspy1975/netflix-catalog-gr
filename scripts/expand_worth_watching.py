"""Resumable private Worth Watching expansion; never writes into the checkout.

Run with the existing MOTN_API_KEY / OMDB_API_KEY and a private state directory.
Each invocation has a shared bounded request budget. No production publication.
"""
import argparse
import json
import re
from pathlib import Path
from import_catalog import motn, metadata, request, Stop, OMDB_KEY, ROOT
from render_catalog_views import render

SERVICES = ("disney", "apple", "prime", "mubi", "curiosity", "crunchyroll", "zee5", "hbo", "max")
ID = re.compile(r"tt\d+")

def save(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    tmp.replace(path)

def initialize():
    raw = motn("countries/gr", {}).get("services")
    if isinstance(raw, dict):
        available = set(raw)
    elif isinstance(raw, list):
        available = {x.get("id") for x in raw if isinstance(x, dict)}
    else:
        raise Stop("Invalid country services response")
    active = [s for s in SERVICES if s in available]
    if not active:
        raise Stop("No requested other platforms available")
    return {"services": {s: {"cursor": "", "seen": [], "done": False} for s in active},
            "titles": {}, "unmatched": 0}

def ingest(state, sid, data):
    progress = state["services"][sid]
    shows, more = data.get("shows"), data.get("hasMore")
    if not isinstance(shows, list) or type(more) is not bool:
        raise Stop("Invalid catalog response")
    cursor = data.get("nextCursor") if more else ""
    if more and (not shows or not cursor or cursor == progress["cursor"] or cursor in progress["seen"]):
        raise Stop("Pagination stalled")
    additions = {}
    unmatched = 0
    for show in shows:
        options = show.get("streamingOptions", {}).get("gr", [])
        links = [o for o in options if o.get("type") == "subscription" and o.get("service", {}).get("id") == sid]
        if not links:
            continue
        ident = show.get("imdbId") or ""
        if not ID.fullmatch(ident):
            unmatched += 1
            continue
        title = metadata(show, [0])
        title["id"] = title["imdb"] = ident
        title["platforms"] = sorted({o["service"]["name"] for o in links if o["service"].get("name")})
        if not title["platforms"]:
            raise Stop("Missing platform name")
        title["link"] = next((o["link"] for o in links if o.get("link")), "")
        previous = additions.get(ident) or state["titles"].get(ident)
        if previous:
            title["platforms"] = sorted(set(previous["platforms"] + title["platforms"]))
            title["link"] = previous["link"] or title["link"]
            title["rating"] = previous.get("rating")
            title["rating_checked"] = previous.get("rating_checked", False)
        else:
            title["rating_checked"] = False
        additions[ident] = title
    state["titles"].update(additions)
    state["unmatched"] += unmatched
    if cursor:
        progress["seen"].append(cursor)
    progress.update(cursor=cursor, done=not more)

def check_rating(title):
    if not OMDB_KEY:
        raise Stop("OMDb key missing")
    ident = title["imdb"]
    data = request("https://www.omdbapi.com/", {"i": ident, "apikey": OMDB_KEY})
    if data.get("Response") != "True":
        if str(data.get("Error", "")).strip().lower() not in {"movie not found!", "movie not found"}:
            raise Stop("OMDb request rejected; preserve checkpoint")
        title.update(rating=None, rating_checked=True)
        return
    if data.get("imdbID") != ident:
        raise Stop("OMDb returned a different IMDb ID")
    raw = data.get("imdbRating")
    if raw == "N/A":
        rating = None
    else:
        try:
            rating = float(raw)
        except (TypeError, ValueError):
            raise Stop("Unrecognized IMDb rating") from None
        if not 0 <= rating <= 10:
            raise Stop("Invalid IMDb rating")
    title.update(rating=rating, rating_checked=True)

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--state-dir", type=Path, required=True)
    p.add_argument("--pages", type=int, default=14)
    p.add_argument("--ratings", type=int, default=100)
    a = p.parse_args()
    if not 1 <= a.pages <= 14 or not 0 <= a.ratings <= 100:
        raise Stop("Bounded budgets required")
    folder = a.state_dir.expanduser().resolve()
    if folder == ROOT or ROOT in folder.parents:
        raise Stop("Private state must remain outside Git checkout")
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = folder / "worth-watching-state.json"
    state = json.loads(path.read_text(encoding="utf-8")) if path.exists() else initialize()
    save(path, state)
    pages = 0
    while pages < a.pages:
        active = [s for s, v in state["services"].items() if not v["done"]]
        if not active:
            break
        for sid in active:
            if pages >= a.pages:
                break
            params = {"country": "gr", "catalogs": sid + ".subscription", "series_granularity": "show"}
            cursor = state["services"][sid]["cursor"]
            if cursor:
                params["cursor"] = cursor
            pages += 1
            ingest(state, sid, motn("shows/search/filters", params))
            save(path, state)
    pending = [v for v in state["titles"].values() if not v.get("rating_checked")]
    for title in pending[:a.ratings]:
        check_rating(title)
        save(path, state)
    pending_count = sum(not v.get("rating_checked") for v in state["titles"].values())
    qualifying = [v for v in state["titles"].values() if v.get("rating_checked") and v["rating"] is not None and v["rating"] >= 7]
    complete = all(v["done"] for v in state["services"].values()) and not pending_count
    print("Pages:", pages, "Titles with IMDb IDs:", len(state["titles"]), "Pending ratings:", pending_count,
          "Eligible:", len(qualifying), "Complete:", complete)
    if complete:
        if not qualifying:
            raise Stop("Refusing empty output")
        output = folder / "other-view.html"
        tmp = output.with_suffix(".tmp")
        tmp.write_text(render("Worth Watching – From Other Platforms", qualifying), encoding="utf-8")
        tmp.replace(output)
        print("Private candidate generated; live catalog unchanged.")

if __name__ == "__main__":
    try:
        main()
    except Stop as exc:
        raise SystemExit(str(exc)) from None
