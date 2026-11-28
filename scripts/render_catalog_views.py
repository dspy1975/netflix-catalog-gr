"""Build human-readable, attributed catalog views; no raw API response or database export."""
import datetime as dt
import html
from pathlib import Path
from import_catalog import scan, metadata, motn, Stop
from urllib.parse import urlsplit

ROOT=Path(__file__).resolve().parents[1]
def esc(value):
    return html.escape(str(value if value is not None else ""),quote=True)
def safe_url(value):
    return value if isinstance(value,str) and urlsplit(value).scheme=="https" and urlsplit(value).netloc else ""
def render(name,items):
    date=dt.datetime.now(dt.timezone.utc).isoformat()
    out=['<!doctype html><html lang="el"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>'+esc(name)+'</title><style>body{background:#101115;color:#eee;font:16px system-ui;margin:20px}a{color:#b9ccff}main{display:grid;grid-template-columns:repeat(auto-fill,minmax(170px,1fr));gap:16px}article{background:#202127;padding:12px;border-radius:12px}img{width:100%;aspect-ratio:2/3;object-fit:cover}h2{font-size:18px}p{font-size:13px}</style></head><body><h1>'+esc(name)+'</h1><p>Μερική επιλογή πραγματικών τίτλων — όχι πλήρης κατάλογος.</p><p>Ενημέρωση: <time datetime="'+esc(date)+'">'+esc(date[:10])+'</time></p><p><a href="./">Watch Catalog GR</a></p><main>']
    for t in sorted(items,key=lambda x:(-(x["rating"] or 0),x["title"])):
        imdb=t["imdb"]
        if not imdb: continue
        poster=safe_url(t["poster"]); link=safe_url(t["link"])
        out.append('<article><h2><a class="imdb" href="https://www.imdb.com/title/'+esc(imdb)+'/">'+esc(t["title"])+'</a></h2>')
        if poster: out.append('<img loading="lazy" alt="'+esc(t["title"])+'" src="'+esc(poster)+'">')
        out.append('<p>Κατηγορία: <span class="kind">'+('Ταινία' if t["type"]=="MOVIE" else 'Σειρά')+'</span> · <span class="year">'+esc(t["year"])+'</span></p><p>IMDb: <span class="rating">'+esc(t["rating"] if t["rating"] is not None else "—")+'</span></p><p>Genre: <span class="genres">'+esc(" · ".join(t["genres"]))+'</span></p><p>Πλατφόρμες: <span class="platforms">'+esc(" · ".join(t["platforms"]))+'</span></p><p class="description">'+esc(t["description"])+'</p>')
        if link: out.append('<a class="watch" href="'+esc(link)+'">Προβολή στην πλατφόρμα</a>')
        out.append('<p>Διάρκεια: <span class="watch-minutes">'+esc(t.get("watchMinutes") or "")+'</span> λεπτά'+(' (εκτίμηση πλήρους σειράς)' if t["type"]=="SHOW" else '')+'</p>')
        out.append('</article>')
    out.append('</main><footer><p>Streaming availability information provided by <a href="https://www.movieofthenight.com/about/api">Streaming Availability API by Movie of the Night</a>. IMDb ratings via <a href="https://www.omdbapi.com/">OMDb API</a> (non-commercial use; <a href="https://creativecommons.org/licenses/by-nc/4.0/">CC BY-NC 4.0</a>). Independent non-commercial app.</p></footer></body></html>')
    return "\n".join(out)+"\n"

def main():
    country=motn("countries/gr",{})
    services=country.get("services",{})
    available=set(services) if isinstance(services,dict) else {x.get("id") for x in services if isinstance(x,dict)}
    wanted=["netflix","disney","apple","prime","mubi","curiosity","crunchyroll","zee5","max"]
    if "netflix" not in available: raise Stop("Netflix missing from provider")
    rows={}; memberships={}
    for sid in wanted:
        if sid not in available: continue
        batch,_,pages=scan(sid,2 if sid=="netflix" else 1)
        if not batch: continue
        rows.update(batch); memberships[sid]=set(batch)
        print(sid, len(batch), "titles;",pages,"pages")
    if not memberships.get("netflix"): raise Stop("No Netflix titles")
    budget=[250]
    records={k:metadata(v,budget) for k,v in rows.items()}
    netflix={records[k]["imdb"]:records[k] for k in memberships["netflix"] if records[k]["imdb"]}
    other={}
    for sid,ids in memberships.items():
        if sid=="netflix": continue
        for k in ids:
            t=records[k]
            if not t["imdb"] or t["rating"] is None or t["rating"]<7: continue
            platforms=[p for p in t["platforms"] if p.lower()!="netflix"]
            if not platforms: continue
            options=rows[k].get("streamingOptions",{}).get("gr",[])
            link=next((o["link"] for o in options if o.get("type")=="subscription" and o.get("service",{}).get("id")!="netflix" and o.get("link")),"")
            other[t["imdb"]]=dict(t,platforms=platforms,link=link)
    if not netflix or not other: raise Stop("Refusing empty view")
    outputs={"catalog-view.html":render("Netflix Ελλάδας",netflix.values()),"other-view.html":render("Worth Watching – From Other Platforms",other.values())}
    for name,markup in outputs.items():
        tmp=ROOT/(name+".tmp");tmp.write_text(markup,encoding="utf-8");tmp.replace(ROOT/name)
    print("Rendered",len(netflix),"Netflix titles and",len(other),"other titles rated 7+. Partial views only.")
if __name__=="__main__":
    try: main()
    except Stop as exc: raise SystemExit(str(exc)) from None
