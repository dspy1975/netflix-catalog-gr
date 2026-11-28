"""Generate authenticated Cloudflare assets only, for authorized personal use.
Never place these files in the public GitHub Pages tree or commit them.
"""
import csv, gzip, json, re, shutil, tempfile, urllib.request
from pathlib import Path
import datetime as dt

SOURCE="https://datasets.imdbws.com/"
TYPES={"movie":"MOVIE","tvMovie":"MOVIE","tvSeries":"SHOW","tvMiniSeries":"SHOW"}
ID=re.compile(r"tt[0-9]+")
def download(name,folder):
    p=folder/(name+".tsv.gz")
    with urllib.request.urlopen(SOURCE+name+".tsv.gz",timeout=120) as src,p.open("wb") as dest:
        shutil.copyfileobj(src,dest)
    return p
def integer(s): return int(s) if s.isdigit() else None
def rows(p):
    with gzip.open(p,"rt",encoding="utf-8",newline="") as f:
        yield from csv.DictReader(f,delimiter="\t")
def build(rating_path,basic_path,ids,out,min_rows=100000,chunk_size=2000):
    ratings={}
    for r in rows(rating_path):
        ident=r["tconst"]; score=float(r["averageRating"]); votes=int(r["numVotes"])
        if not ID.fullmatch(ident) or not 0<=score<=10 or votes<0: raise ValueError("Invalid rating row")
        if ident in ids or score>=7: ratings[ident]=(score,votes)
    if len(ratings)<min_rows: raise ValueError("Incomplete official ratings input")
    matched={i:list(ratings[i]) for i in ids if i in ratings}
    if ids and len(matched)<len(ids)*0.8: raise ValueError("Unexpectedly low IMDb catalog match")
    picks=[]
    for t in rows(basic_path):
        ident=t["tconst"]; r=ratings.get(ident)
        kind=TYPES.get(t["titleType"])
        if not r or r[0]<7 or not kind or t["isAdult"]!="0": continue
        genres=[] if t["genres"]=="\\N" else t["genres"].split(",")
        if "Animation" in genres: continue
        title=t["primaryTitle"]
        if not title or title=="\\N": continue
        picks.append([ident,title,kind,integer(t["startYear"]),r[0],r[1],genres,integer(t["runtimeMinutes"])])
    if len(picks)<min_rows//10: raise ValueError("Incomplete IMDb titles input")
    picks.sort(key=lambda t:(-t[4],-t[5],t[0]))
    out.mkdir(parents=True,exist_ok=True)
    def write(name,obj):
        p=out/name
        p.write_text(json.dumps(obj,ensure_ascii=False,separators=(",",":")),encoding="utf-8")
        if p.stat().st_size>24*1024*1024: raise ValueError("Asset size limit")
    write("ratings.json",matched)
    for i in range(0,len(picks),chunk_size):
        write("today-"+str(i//chunk_size)+".json",picks[i:i+chunk_size])
    write("manifest.json",{"schema":1,"date":dt.datetime.now(dt.timezone.utc).isoformat(),"titles":len(picks),"chunks":(len(picks)+chunk_size-1)//chunk_size,"matched":len(matched),"catalogIds":len(ids)})
    return len(matched),len(picks)
def main():
    dest=Path(".cloudflare-assets")
    ids=set()
    for name in ("catalog-view.html","other-view.html"):
        ids.update(re.findall(r'imdb\.com/title/(tt[0-9]+)',(dest/name).read_text(encoding="utf-8")))
    if not ids: raise ValueError("Missing catalog IDs")
    with tempfile.TemporaryDirectory() as d:
        folder=Path(d)
        result=build(download("title.ratings",folder),download("title.basics",folder),ids,dest/"private-imdb")
    print("Protected build: matched catalog IDs:",result[0],"eligible IMDb titles:",result[1])
if __name__=="__main__": main()
