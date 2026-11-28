"""Build human-readable, attributed catalog views; no raw API response or database export."""
import datetime as dt
import html
import argparse
import re
import time
import uuid
from pathlib import Path
from import_catalog import scan, metadata, motn, Stop, request, OMDB_KEY, spoken_languages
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
        out.append('<p>Γλώσσες: <span class="languages">'+esc(" · ".join(t.get("languages",[])))+'</span></p>')
        out.append('</article>')
    out.append('</main><footer><p>Streaming availability information provided by <a href="https://www.movieofthenight.com/about/api">Streaming Availability API by Movie of the Night</a>. IMDb ratings via <a href="https://www.omdbapi.com/">OMDb API</a> (non-commercial use; <a href="https://creativecommons.org/licenses/by-nc/4.0/">CC BY-NC 4.0</a>). Independent non-commercial app.</p></footer></body></html>')
    return "\n".join(out)+"\n"

def refresh_other():
    country=motn("countries/gr",{})
    services=country.get("services",{})
    available=set(services) if isinstance(services,dict) else {x.get("id") for x in services if isinstance(x,dict)}
    wanted=["disney","apple","prime","mubi","curiosity","crunchyroll","zee5","hbo"]
    if "netflix" not in available: raise Stop("Netflix missing from provider")
    rows={}; memberships={}
    for sid in wanted:
        if sid not in available: continue
        batch,_,pages=scan(sid,2 if sid=="netflix" else 1)
        if not batch: continue
        rows.update(batch); memberships[sid]=set(batch)
        print(sid, len(batch), "titles;",pages,"pages")
    budget=[250]
    records={k:metadata(v,budget) for k,v in rows.items()}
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
    if not other: raise Stop("Refusing empty other-platform view")
    outputs={"other-view.html":render("Worth Watching – From Other Platforms",other.values())}
    for name,markup in outputs.items():
        tmp=ROOT/(name+".tmp");tmp.write_text(markup,encoding="utf-8");tmp.replace(ROOT/name)
    print("Rendered",len(other),"other titles rated 7+. Partial view only.")

# Resume the existing, human-facing Netflix page; do not export raw API responses.
def attr(markup,name):
    m=re.search(r'\b'+re.escape(name)+r'="([^"]*)"',markup)
    return html.unescape(m.group(1)) if m else ""

def title_key(article):
    return attr(article.split(">",1)[0],"data-title-id") or (re.search(r'imdb\.com/title/(tt\d+)',article) or ["",""])[1]

def article(t,cycle,rating_checked=False):
    ident=t["id"]
    imdb=t.get("imdb","")
    poster=safe_url(t["poster"])
    link=safe_url(t["link"])
    title=esc(t["title"])
    heading=('<a class="imdb" href="https://www.imdb.com/title/'+esc(imdb)+'/">'+title+'</a>') if re.fullmatch(r"tt\d+",imdb or "") else title
    parts=['<article data-title-id="'+esc(ident)+'" data-cycle="'+esc(cycle)+'" data-episode-count="'+esc(t.get("episodeCount") or "")+'" data-rating-checked="'+str(rating_checked).lower()+'"><h2>'+heading+'</h2>']
    if poster: parts.append('<img loading="lazy" alt="'+title+'" src="'+esc(poster)+'">')
    parts.append('<p>Κατηγορία: <span class="kind">'+('Ταινία' if t["type"]=="MOVIE" else 'Σειρά')+'</span> · <span class="year">'+esc(t["year"])+'</span></p><p>IMDb: <span class="rating">'+esc(t["rating"] if t["rating"] is not None else "—")+'</span></p><p>Genre: <span class="genres">'+esc(" · ".join(t["genres"]))+'</span></p><p>Πλατφόρμες: <span class="platforms">Netflix</span></p><p class="description">'+esc(t["description"])+'</p>')
    if link: parts.append('<a class="watch" href="'+esc(link)+'">Προβολή στην πλατφόρμα</a>')
    parts.append('<p>Γλώσσες: <span class="languages">'+esc(" · ".join(t.get("languages",[])))+'</span></p>')
    parts.append('<p>Διάρκεια: <span class="watch-minutes">'+esc(t.get("watchMinutes") or "")+'</span> λεπτά</p></article>')
    return "\n".join(parts)

def refresh_netflix(pages, daily_budget):
    path=ROOT/"catalog-view.html"
    previous=path.read_text(encoding="utf-8") if path.exists() else ""
    main_tag=(re.search(r'<main\b[^>]*>',previous) or [""])[0]
    old={title_key(a):a for a in re.findall(r'<article\b[^>]*>[\s\S]*?</article>',previous) if title_key(a)}
    rows=dict(old)
    cycle=attr(main_tag,"data-cycle") or uuid.uuid4().hex
    cursor=attr(main_tag,"data-cursor")
    baseline=int(attr(main_tag,"data-baseline") or "0")
    completed_at=attr(main_tag,"data-completed-at")
    complete=attr(main_tag,"data-complete")=="true"
    in_progress=attr(main_tag,"data-in-progress")=="true"
    now=dt.datetime.now(dt.timezone.utc)
    if complete and not in_progress:
        if completed_at and now-dt.datetime.fromisoformat(completed_at)<dt.timedelta(days=7):
            print("Netflix source scan complete; next refresh due seven days after completion.")
            return True
        cycle=uuid.uuid4().hex
        cursor=""
        baseline=len(old)
        in_progress=True
    if not complete and not in_progress:
        in_progress=True
    initial=not complete
    # First pass: retrieve all catalog pages, without spending the daily IMDb quota.
    # Safety ceiling and execution deadline preserve resumable progress.
    page_limit=2000 if initial else pages
    budget=[0] if initial else daily_budget
    rating_start=budget[0]
    deadline=time.monotonic()+40*60
    used=0
    exhausted=False
    seen_cursors={cursor} if cursor else set()
    blocked=""
    for _ in range(page_limit):
        if time.monotonic()>=deadline:
            blocked='Execution deadline reached; resume from checkpoint.'
            break
        params={"country":"gr","catalogs":"netflix.subscription","series_granularity":"show"}
        if cursor: params["cursor"]=cursor
        try:
            data=motn("shows/search/filters",params)
            shows=data.get("shows")
            has_more=data.get("hasMore")
            if not isinstance(shows,list) or not isinstance(has_more,bool):
                raise Stop("Invalid Netflix page")
            next_cursor=data.get("nextCursor") if has_more else ""
            if has_more and (not shows or not next_cursor or next_cursor in seen_cursors):
                raise Stop("Pagination did not advance")
            for show in shows:
                sid=show.get("id")
                if not sid: raise Stop("Missing stable source ID")
                options=show.get("streamingOptions",{}).get("gr",[])
                links=[o for o in options if o.get("type")=="subscription" and o.get("service",{}).get("id")=="netflix"]
                if not links: continue
                imdb=show.get("imdbId") or ""
                ident=imdb if re.fullmatch(r"tt\d+",imdb) else "motn:"+str(sid)
                existing=rows.get(ident,"")
                if existing and attr(existing.split(">",1)[0],"data-cycle")==cycle: continue
                before=budget[0]
                t=metadata(show,budget)
                checked=budget[0]<before
                if existing and t["rating"] is None:
                    m=re.search(r'class="rating">([0-9.]+)</span>',existing)
                    if m: t["rating"]=float(m.group(1))
                if existing and not t.get("watchMinutes"):
                    m=re.search(r'class="watch-minutes">([0-9.]+)</span>',existing)
                    if m: t["watchMinutes"]=float(m.group(1))
                if existing and not t.get("languages"):
                    m=re.search(r'class="languages">([^<]*)</span>',existing)
                    if m: t["languages"]=[x.strip() for x in html.unescape(m[1]).split(" · ") if x.strip()]
                t["id"]=ident
                t["imdb"]=imdb if re.fullmatch(r"tt\d+",imdb) else ""
                t["link"]=next((o.get("link") for o in links if o.get("link")),"")
                checked=checked or bool(t['rating'] is not None) or attr(existing.split('>',1)[0],'data-rating-checked')=='true'
                rows[ident]=article(t,cycle,checked)
            used+=1
            cursor=next_cursor or ""
            if not has_more:
                exhausted=True
                break
            seen_cursors.add(cursor)
            time.sleep(.25)
        except Stop as exc:
            blocked=str(exc)
            print("Netflix scan paused:",blocked)
            break
    current={k:a for k,a in rows.items() if attr(a.split(">",1)[0],"data-cycle")==cycle}
    if exhausted:
        if not current or (baseline and len(current)<0.85*baseline):
            blocked="Anomalous catalog reduction; previous titles retained."
            print(blocked)
            exhausted=False
            cursor=""
            cycle=uuid.uuid4().hex
        else:
            rows=current
            complete=True
            in_progress=False
            completed_at=now.isoformat()
            baseline=len(rows)
    if not rows or (not used and rows==old and blocked):
        raise Stop(blocked or "No Netflix rows")
    shell=render("Netflix Ελλάδας",[])
    if complete and not in_progress:
        label="Πλήρης ανάκτηση από την πηγή — όχι εγγύηση απόλυτης κάλυψης Netflix."
    elif complete:
        label="Προηγούμενος πλήρης κατάλογος — νέος έλεγχος σε εξέλιξη."
    else:
        label="Σταδιακή εισαγωγή πραγματικών τίτλων — όχι ακόμη πλήρης κατάλογος."
    shell=shell.replace("Μερική επιλογή πραγματικών τίτλων — όχι πλήρης κατάλογος.",label)
    tag='<main data-cycle="'+esc(cycle)+'" data-cursor="'+esc(cursor)+'" data-baseline="'+str(baseline)+'" data-completed-at="'+esc(completed_at)+'" data-complete="'+str(complete).lower()+'" data-in-progress="'+str(in_progress).lower()+'">'
    shell=shell.replace("<main>\n</main>",tag+"\n"+"\n".join(rows.values())+"\n</main>")
    if shell.count("<article")!=len(rows): raise Stop("Rendered row-count mismatch")
    tmp=path.with_suffix(".tmp")
    tmp.write_text(shell,encoding="utf-8")
    tmp.replace(path)
    print("Netflix titles published:",len(rows),"pages processed:",used,"scan exhausted:",exhausted,"rating calls:",rating_start-budget[0])
    if blocked: print("Partial progress retained; no unverified removals.")
    return complete and not initial


def enrich_missing(budget, filename="catalog-view.html"):
    """Fill missing IMDb values in the existing display, at most the shared daily allowance."""
    if budget[0]<=0 or not OMDB_KEY: return
    path=ROOT/filename
    if not path.exists(): return
    markup=path.read_text(encoding="utf-8")
    count=0
    def patch(m):
        nonlocal count
        row=m.group(0)
        header=row.split(">",1)[0]
        ident=title_key(row)
        language_known=bool(re.search(r'class="languages">[^<\s][^<]*</span>',row))
        language_checked=attr(header,"data-language-checked")=="true"
        rating_known=bool(re.search(r'class="rating">[0-9.]+</span>',row)) or attr(header,"data-rating-checked")=="true"
        if budget[0]<=0 or not re.fullmatch(r"tt\d+",ident) or (rating_known and (language_known or language_checked)): return row
        budget[0]-=1
        try:
            data=request("https://www.omdbapi.com/",{"i":ident,"apikey":OMDB_KEY})
        except Stop as exc:
            print("IMDb enrichment paused:",str(exc))
            budget[0]=0
            return row
        if data.get("Response")!="True":
            error=str(data.get("Error","")).lower()
            if "limit" in error or "key" in error:
                budget[0]=0
                return row
        if data.get("Response")=="True" and data.get("imdbID")==ident:
            languages=spoken_languages(data)
            if languages:
                value=esc(" · ".join(languages))
                if 'class="languages"' in row:
                    row=re.sub(r'(<span class="languages">)[^<]*(</span>)',lambda x:x[1]+value+x[2],row,count=1)
                else:
                    row=row.replace("</article>",'<p>Γλώσσες: <span class="languages">'+value+'</span></p></article>',1)
            try:
                rating=float(data.get("imdbRating",""))
                if 0<=rating<=10:
                    row=re.sub(r'(<span class="rating">)[^<]*(</span>)',lambda x:x[1]+str(rating)+x[2],row,count=1)
            except (ValueError,TypeError): pass
            runtime=re.fullmatch(r"(\d+)\s+min",str(data.get("Runtime","")).strip(),re.I)
            if runtime and 0<int(runtime[1])<=1000 and not re.search(r'class="watch-minutes">[0-9.]+</span>',row):
                minutes=int(runtime[1])
                if '<span class="kind">Σειρά</span>' in row:
                    episodes=attr(header,"data-episode-count")
                    minutes=minutes*int(episodes) if episodes.isdigit() and 0<int(episodes)<=100000 else 0
                if minutes:
                    row=re.sub(r'(<span class="watch-minutes">)[^<]*(</span>)',lambda x:x[1]+str(minutes)+x[2],row,count=1)
        row=re.sub(r'(<article\b[^>]*?)\sdata-rating-checked="[^"]*"',r'\1',row,count=1)
        row=row.replace("<article ",'<article data-rating-checked="true" ',1) if row.startswith("<article ") else row.replace("<article>",'<article data-rating-checked="true">',1)
        row=re.sub(r'(<article\b[^>]*?)\sdata-language-checked="[^"]*"',r'\1',row,count=1)
        if row.startswith("<article "): row=row.replace("<article ",'<article data-language-checked="true" ',1)
        count+=1
        time.sleep(.2)
        return row
    updated=re.sub(r'<article\b[^>]*>[\s\S]*?</article>',patch,markup)
    if updated!=markup:
        date=dt.datetime.now(dt.timezone.utc).isoformat()
        updated=re.sub(r'<time datetime="[^"]*">[^<]*</time>','<time datetime="'+esc(date)+'">'+esc(date[:10])+'</time>',updated,count=1)
        tmp=path.with_suffix(".tmp");tmp.write_text(updated,encoding="utf-8");tmp.replace(path)
    print("IMDb titles checked:",count)


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--pages",type=int,default=14)
    p.add_argument("--other",action="store_true")
    args=p.parse_args()
    if not 1<=args.pages<=14: raise Stop("Daily scan budget exceeded")
    daily_budget=[args.pages*20]
    ready=refresh_netflix(args.pages,daily_budget)
    if daily_budget[0]>0: enrich_missing(daily_budget,"other-view.html")
    if daily_budget[0]>0: enrich_missing(daily_budget)
    if args.other and ready and daily_budget[0]>=140:
        try: refresh_other()
        except Stop as exc: print("Other catalog retained:",str(exc))


if __name__=="__main__":
    try: main()
    except Stop as exc: raise SystemExit(str(exc)) from None
