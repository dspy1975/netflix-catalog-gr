"""Build human-readable, attributed catalog views; no raw API response or database export."""
import datetime as dt
import html
import argparse
import re
import time
import uuid
from pathlib import Path
from import_catalog import scan, metadata, motn, Stop, request, OMDB_KEY, spoken_languages, production_countries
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
        out.append('<p>Χώρες παραγωγής: <span class="countries">'+esc(" · ".join(t.get("countries",[])))+'</span></p>')
        out.append('</article>')
    out.append('</main><footer><p>Streaming availability information provided by <a href="https://www.movieofthenight.com/about/api">Streaming Availability API by Movie of the Night</a>. IMDb ratings via <a href="https://www.omdbapi.com/">OMDb API</a> (non-commercial use; <a href="https://creativecommons.org/licenses/by-nc/4.0/">CC BY-NC 4.0</a>). Independent non-commercial app.</p></footer></body></html>')
    return "\n".join(out)+"\n"

def refresh_other():
    # Apple TV only. A full source scan is independent of the OMDb quota.
    rows, complete, pages = scan("apple", 60)
    if not complete or not rows:
        raise Stop("Apple scan incomplete; previous view retained")
    path = ROOT/"other-view.html"
    old = path.read_text(encoding="utf-8") if path.exists() else ""
    previous = {title_key(a): a for a in re.findall(r'<article\b[^>]*>[\s\S]*?</article>', old) if title_key(a)}
    records = {}
    for show in rows.values():
        t = metadata(show, [0])
        ident = t.get("imdb")
        if not ident or not re.fullmatch(r"tt\d+", ident):
            continue
        links = [o for o in show.get("streamingOptions",{}).get("gr",[]) if o.get("type")=="subscription" and o.get("service",{}).get("id")=="apple"]
        if not links:
            continue
        t["platforms"] = ["Apple TV"]
        t["link"] = next((o.get("link") for o in links if o.get("link")), "")
        former = previous.get(ident,"")
        for field, klass in [("languages","languages"),("countries","countries")]:
            m = re.search(r'class="'+klass+r'">([^<]*)</span>',former)
            if m: t[field] = [v for v in html.unescape(m[1]).split(" · ") if v]
        m = re.search(r'class="rating">([0-9.]+)</span>',former)
        if m:
            value = float(m[1])
            if 0 <= value <= 10: t["rating"] = value
        m = re.search(r'class="watch-minutes">([0-9.]+)</span>',former)
        if m and not t.get("watchMinutes"): t["watchMinutes"] = float(m[1])
        records[ident] = t
    if not records: raise Stop("No Apple titles with IMDb ID")
    if 'data-complete="true"' in old and 'data-apple-only="true"' in old and len(records)<0.85*len(previous):
        raise Stop("Anomalous Apple catalog reduction; previous view retained")
    markup = render("Worth Watching – Apple TV", records.values()).replace("<main>",'<main data-complete="true" data-apple-only="true">',1)
    markup = markup.replace("Μερική επιλογή πραγματικών τίτλων — όχι πλήρης κατάλογος.","Πλήρης ανάκτηση από την πηγή Apple TV Ελλάδας, για τίτλους με IMDb ID.")
    # Keep existing verified localization when the same title is present.
    def preserve(m):
        row=m.group(0)
        former=previous.get(title_key(row),"")
        header=former.split(">",1)[0]
        for name in ("data-original-language","data-description-el-source","data-country-checked","data-language-checked"):
            value=attr(header,name)
            if value: row=row.replace("<article>",'<article '+name+'="'+esc(value)+'">',1) if row.startswith("<article>") else row.replace("<article ",'<article '+name+'="'+esc(value)+'" ',1)
        desc=re.search(r'<p class="description-el">[^<]*</p>',former)
        if desc: row=row.replace("</article>",desc[0]+"</article>",1)
        return row
    markup=re.sub(r'<article\b[^>]*>[\s\S]*?</article>',preserve,markup)
    tmp=path.with_suffix(".tmp")
    tmp.write_text(markup,encoding="utf-8")
    tmp.replace(path)
    print("Apple complete:",len(records),"IMDb IDs;",pages,"pages; existing ratings preserved.")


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
    parts.append('<p>Χώρες παραγωγής: <span class="countries">'+esc(" · ".join(t.get("countries",[])))+'</span></p>')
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
    # Catalog membership must not depend on OMDb availability or quota.
    # The separate enrichment phase uses daily_budget after the scan.
    budget=[0]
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
                if existing and not t.get("countries"):
                    m=re.search(r'class="countries">([^<]*)</span>',existing)
                    if m: t["countries"]=[x.strip() for x in html.unescape(m[1]).split(" · ") if x.strip()]
                t["id"]=ident
                t["imdb"]=imdb if re.fullmatch(r"tt\d+",imdb) else ""
                t["link"]=next((o.get("link") for o in links if o.get("link")),"")
                checked=checked or bool(t['rating'] is not None) or attr(existing.split('>',1)[0],'data-rating-checked')=='true'
                rendered=article(t,cycle,checked)
                if existing:
                    for name in ("data-original-language","data-tmdb-checked","data-description-el-source","data-country-checked","data-language-checked","data-added-at"):
                        value=attr(existing.split(">",1)[0],name)
                        if value: rendered=rendered.replace("<article ",'<article '+name+'="'+esc(value)+'" ',1)
                    greek_desc=re.search(r'<p class="description-el">[^<]*</p>',existing)
                    old_desc=re.search(r'<p class="description">([^<]*)</p>',existing)
                    same_desc=bool(old_desc and html.unescape(old_desc[1])==str(t.get("description") or ""))
                    if greek_desc and (same_desc or attr(existing.split(">",1)[0],"data-description-el-source")=="tmdb"):
                        rendered=rendered.replace("</article>",greek_desc[0]+"</article>",1)
                    elif greek_desc:
                        rendered=re.sub(r'\sdata-description-el-source="[^"]*"','',rendered,count=1)
                rows[ident]=rendered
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
    recent_checked=attr(main_tag,"data-recent-checked-at")
    if recent_checked: tag=tag[:-1]+' data-recent-checked-at="'+esc(recent_checked)+'">'
    for lang in ("en","ko"):
        for suffix in ("cursor","done"):
            name="data-lang-"+lang+"-"+suffix
            value=attr(main_tag,name)
            if value: tag=tag[:-1]+' '+name+'="'+esc(value)+'">'
    # Preserve language scan checkpoints during an incomplete catalog refresh.
    # After authoritative membership changes, recheck the language subsets.
    if not exhausted:
        checkpoints=("data-lang-ko-done","data-lang-ko-cursor","data-lang-en-done","data-lang-en-cursor")
        for name in checkpoints:
            value=attr(main_tag,name)
            if value: tag=tag[:-1]+' '+name+'="'+esc(value)+'">'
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
        country_known=bool(re.search(r'class="countries">[^<\s][^<]*</span>',row))
        country_checked=attr(header,"data-country-checked")=="true"
        if budget[0]<=0 or not re.fullmatch(r"tt\d+",ident) or (rating_known and (language_known or language_checked) and (country_known or country_checked)): return row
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
            countries=production_countries(data)
            if countries:
                value=esc(" · ".join(countries))
                if 'class="countries"' in row:
                    row=re.sub(r'(<span class="countries">)[^<]*(</span>)',lambda x:x[1]+value+x[2],row,count=1)
                else:
                    row=row.replace("</article>",'<p>Χώρες παραγωγής: <span class="countries">'+value+'</span></p></article>',1)
            row=re.sub(r'(<article\b[^>]*?)\sdata-country-checked="[^"]*"',r'\1',row,count=1)
            row=row.replace("<article ",'<article data-country-checked="true" ',1) if row.startswith("<article ") else row.replace("<article>",'<article data-country-checked="true">',1)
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



def localize_catalogs(limit=280):
    """Enrich public display metadata without changing membership or IMDb IDs."""
    import os
    import unicodedata
    from urllib.parse import urlencode
    key=os.environ.get("TMDB_API_KEY","").strip()
    paths=[ROOT/"catalog-view.html",ROOT/"other-view.html"]
    docs={p:p.read_text(encoding="utf-8") for p in paths if p.exists()}
    articles={p:re.findall(r'<article\b[^>]*>[\s\S]*?</article>',v) for p,v in docs.items()}
    def put_attr(row,name,value):
        head,rest=row.split(">",1)
        head=re.sub(r'\s'+re.escape(name)+r'="[^"]*"','',head)
        return head+' '+name+'="'+esc(value)+'">'+rest
    def get_span(row,cls):
        m=re.search(r'class="'+re.escape(cls)+r'">([^<]*)</',row)
        return html.unescape(m[1]).strip() if m else ""
    def set_span(row,cls,value):
        return row.replace("</article>",'<p class="'+cls+'">'+esc(value)+'</p></article>',1)
    def greek(value):
        letters=[c for c in value if c.isalpha()]
        return bool(letters) and sum("GREEK" in unicodedata.name(c,"") for c in letters)/len(letters)>.35
    # Source search filters are authoritative for original-language membership.
    # Persist per-language cursor in the existing catalog page; never infer from titles or dubbing.
    p=ROOT/"catalog-view.html"
    classified=0
    if p in docs:
        main=(re.search(r'<main\b[^>]*>',docs[p]) or [""])[0]
        lookup={title_key(a):i for i,a in enumerate(articles[p])}
        for lang in ("ko","en"):
            if attr(main,"data-lang-"+lang+"-done")=="true": continue
            cursor=attr(main,"data-lang-"+lang+"-cursor")
            seen={cursor} if cursor else set()
            for _ in range(500):
                params={"country":"gr","catalogs":"netflix.subscription","series_granularity":"show","show_original_language":lang}
                if cursor: params["cursor"]=cursor
                try:
                    data=motn("shows/search/filters",params)
                    shows=data.get("shows")
                    more=data.get("hasMore")
                    nxt=data.get("nextCursor") if more else ""
                    if not isinstance(shows,list) or not isinstance(more,bool) or (more and (not nxt or nxt in seen)): raise Stop("Invalid language pagination")
                    for show in shows:
                        imdb=show.get("imdbId") or ""
                        ident=imdb if re.fullmatch(r"tt\d+",imdb) else "motn:"+str(show.get("id",""))
                        if ident not in lookup: continue
                        i=lookup[ident]
                        a=articles[p][i]
                        if attr(a.split(">",1)[0],"data-original-language")!=lang:
                            articles[p][i]=put_attr(a,"data-original-language",lang)
                            classified+=1
                    cursor=nxt or ""
                    main=put_attr(main,"data-lang-"+lang+"-cursor",cursor)
                    if not more:
                        main=put_attr(main,"data-lang-"+lang+"-done","true")
                        break
                    seen.add(cursor)
                    time.sleep(.25)
                except Stop as exc:
                    print("Original-language scan paused:",lang,str(exc))
                    break
        docs[p]=re.sub(r'<main\b[^>]*>',lambda _:main,docs[p],count=1)
    print("Original-language memberships matched:",classified)
    # TMDB localized lookup, if a valid secret is present. No key is exposed to the browser.
    tmdb_ok=bool(key)
    count=0
    work=[]
    for p,rows in articles.items():
        for i,a in enumerate(rows):
            desc=get_span(a,"description")
            el=get_span(a,"description-el")
            header=a.split(">",1)[0]
            if (desc and not greek(desc) and not el) or (key and not attr(header,"data-original-language") and attr(header,"data-tmdb-checked")!="true"):
                work.append((p,i))
    # Prioritize the best-known titles; do not infer an original language from a translated plot.
    def priority(pair):
        a=articles[pair[0]][pair[1]]
        desc=get_span(a,"description")
        needs_translation=bool(desc and not greek(desc) and not get_span(a,"description-el"))
        try: score=-float(get_span(a,"rating"))
        except ValueError: score=1
        return (not needs_translation,score)
    work.sort(key=priority)
    translate=[]
    for p,i in work[:limit]:
        a=articles[p][i]
        ident=title_key(a)
        header=a.split(">",1)[0]
        if tmdb_ok and re.fullmatch(r"tt\d+",ident) and attr(header,"data-tmdb-checked")!="true":
            params={"external_source":"imdb_id","language":"el-GR"}
            headers={"Accept":"application/json"}
            if key.startswith("eyJ"): headers["Authorization"]="Bearer "+key
            else: params["api_key"]=key
            try:
                data=request("https://api.themoviedb.org/3/find/"+ident,params,headers)
                results=data.get("movie_results" if '<span class="kind">Ταινία</span>' in a else "tv_results",[])
                if len(results)==1:
                    item=results[0]
                    lang=item.get("original_language","")
                    if re.fullmatch(r"[a-z]{2}",lang): a=put_attr(a,"data-original-language",lang)
                    overview=item.get("overview","")
                    if isinstance(overview,str) and greek(overview) and not get_span(a,"description-el"):
                        a=set_span(a,"description-el",overview)
                        a=put_attr(a,"data-description-el-source","tmdb")
                a=put_attr(a,"data-tmdb-checked","true")
                count+=1
                time.sleep(.08)
            except Stop as exc:
                print("TMDB lookup paused:",str(exc))
                tmdb_ok=False
        articles[p][i]=a
        desc=get_span(a,"description")
        if desc and not greek(desc) and not get_span(a,"description-el"): translate.append((p,i,desc))
    print("TMDB lookups:",count,"configured:",bool(key))
    # Local offline model; original overview is never replaced.
    if translate:
        try:
            import torch
            from transformers import MarianMTModel, MarianTokenizer
            model_name="Helsinki-NLP/opus-mt-en-el"
            tok=MarianTokenizer.from_pretrained(model_name)
            model=MarianMTModel.from_pretrained(model_name)
            model.eval()
            torch.set_num_threads(2)
            translated=0
            for offset in range(0,len(translate),8):
                group=translate[offset:offset+8]
                batch=tok([x[2] for x in group],return_tensors="pt",padding=True,truncation=True,max_length=512)
                with torch.inference_mode():
                    output=model.generate(**batch,max_new_tokens=512,num_beams=2)
                for (p,i,_),value in zip(group,tok.batch_decode(output,skip_special_tokens=True)):
                    if greek(value):
                        a=articles[p][i]
                        articles[p][i]=put_attr(set_span(a,"description-el",value),"data-description-el-source","machine")
                        translated+=1
            print("Greek machine translations:",translated)
        except Exception as exc:
            print("Greek translation unavailable:",type(exc).__name__)
    for p,doc in docs.items():
        it=iter(articles[p])
        updated=re.sub(r'<article\b[^>]*>[\s\S]*?</article>',lambda _:next(it),doc)
        old=p.read_text(encoding="utf-8")
        if updated==old: continue
        if updated.count("<article")!=old.count("<article"): raise Stop("Localization membership changed")
        date=dt.datetime.now(dt.timezone.utc).isoformat()
        updated=re.sub(r'<time datetime="[^"]*">[^<]*</time>','<time datetime="'+esc(date)+'">'+esc(date[:10])+'</time>',updated,count=1)
        tmp=p.with_suffix(".tmp")
        tmp.write_text(updated,encoding="utf-8")
        tmp.replace(p)
    print("Localization finished; original catalogue membership unchanged.")


def refresh_recent():
    """Fetch recent Netflix GR show additions, independently of rating lookup.
    Only write after all pages validate. Do not treat release year as arrival date.
    """
    path=ROOT/"catalog-view.html"
    if not path.exists(): return
    markup=path.read_text(encoding="utf-8")
    head=(re.search(r'<main\b[^>]*>',markup) or [""])[0]
    if attr(head,"data-complete")!="true": return
    now=dt.datetime.now(dt.timezone.utc)
    last=attr(head,"data-recent-checked-at")
    if last:
        try:
            if now-dt.datetime.fromisoformat(last)<dt.timedelta(hours=20): return
        except ValueError: pass
    cutoff=int((now-dt.timedelta(days=14)).timestamp())
    latest={}
    cursor=""
    seen=set()
    for _ in range(40):
        params={"country":"gr","catalogs":"netflix.subscription","item_type":"show","change_type":"new","from":cutoff}
        if cursor: params["cursor"]=cursor
        data=motn("changes",params)
        changes,shows,more=data.get("changes"),data.get("shows"),data.get("hasMore")
        if not isinstance(changes,list) or not isinstance(shows,dict) or not isinstance(more,bool):
            raise Stop("Invalid recent changes response")
        for c in changes:
            stamp=c.get("timestamp")
            if c.get("changeType")!="new" or c.get("itemType")!="show" or c.get("streamingOptionType")!="subscription" or (c.get("service") or {}).get("id")!="netflix":
                continue
            if type(stamp) is not int or not cutoff<=stamp<=int(now.timestamp()): continue
            show=shows.get(c.get("showId"))
            if not isinstance(show,dict): raise Stop("Recent change missing show")
            links=[o for o in show.get("streamingOptions",{}).get("gr",[]) if o.get("type")=="subscription" and o.get("service",{}).get("id")=="netflix"]
            if not links: continue
            imdb=show.get("imdbId") or ""
            sid=show.get("id")
            if not sid: raise Stop("Recent show missing stable ID")
            ident=imdb if re.fullmatch(r"tt\d+",imdb) else "motn:"+str(sid)
            if ident not in latest or stamp>latest[ident][0]: latest[ident]=(stamp,show,links)
        if not more: break
        cursor=data.get("nextCursor")
        if not cursor or cursor in seen: raise Stop("Recent changes pagination did not advance")
        seen.add(cursor)
    else: raise Stop("Recent changes page limit exceeded")
    def stamp_row(row,stamp):
        header,rest=row.split(">",1)
        header=re.sub(r'\sdata-added-at="[^"]*"','',header)
        return header+' data-added-at="'+str(stamp)+'">'+rest
    found=set()
    def patch(m):
        row=m[0]; ident=title_key(row)
        if ident not in latest: return row
        found.add(ident)
        return stamp_row(row,latest[ident][0])
    updated=re.sub(r'<article\b[^>]*>[\s\S]*?</article>',patch,markup)
    extra=[]
    for ident,(stamp,show,links) in latest.items():
        if ident in found: continue
        t=metadata(show,[0]); t["id"]=ident
        t["imdb"]=ident if ident.startswith("tt") else ""
        t["link"]=next((o.get("link") for o in links if o.get("link")),"")
        extra.append(stamp_row(article(t,"",False),stamp))
    if extra: updated=updated.replace("</main>","\n"+"\n".join(extra)+"\n</main>",1)
    head_new=re.sub(r'\sdata-recent-checked-at="[^"]*"','',head)[:-1]+' data-recent-checked-at="'+esc(now.isoformat())+'">'
    updated=updated.replace(head,head_new,1)
    if updated.count("<article")!=markup.count("<article")+len(extra): raise Stop("Recent change membership validation failed")
    date=now.isoformat()
    updated=re.sub(r'<time datetime="[^"]*">[^<]*</time>','<time datetime="'+esc(date)+'">'+esc(date[:10])+'</time>',updated,count=1)
    tmp=path.with_suffix(".tmp");tmp.write_text(updated,encoding="utf-8");tmp.replace(path)
    print("Recent Netflix additions matched:",len(found),"new catalog records:",len(extra))


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--pages",type=int,default=14)
    p.add_argument("--other",action="store_true")
    p.add_argument("--localize",action="store_true")
    args=p.parse_args()
    if args.localize:
        localize_catalogs()
        return
    if not 1<=args.pages<=14: raise Stop("Daily scan budget exceeded")
    daily_budget=[args.pages*20]
    ready=refresh_netflix(args.pages,daily_budget)
    try: refresh_recent()
    except Stop as exc: print("Recent additions retained:",str(exc))
    if daily_budget[0]>0: enrich_missing(daily_budget,"other-view.html")
    if daily_budget[0]>0: enrich_missing(daily_budget)
    if args.other:
        try: refresh_other()
        except Stop as exc: print("Other catalog retained:",str(exc))


if __name__=="__main__":
    try: main()
    except Stop as exc: raise SystemExit(str(exc)) from None
