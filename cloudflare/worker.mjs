const COOKIE='__Host-watch_session';
const TTL=90*24*60*60;
const encoder=new TextEncoder();
const headers={'Cache-Control':'private, no-store, max-age=0','X-Content-Type-Options':'nosniff','Referrer-Policy':'no-referrer','Vary':'Cookie'};
const hex=b=>Array.from(new Uint8Array(b),x=>x.toString(16).padStart(2,'0')).join('');
const unhex=s=>Uint8Array.from(s.match(/../g)||[],v=>parseInt(v,16));
async function signingKey(password){
  return crypto.subtle.importKey('raw',encoder.encode('watch-catalog-session-v1:'+password),{name:'HMAC',hash:'SHA-256'},false,['sign','verify']);
}
async function newSession(password){
  const expires=Math.floor(Date.now()/1000)+TTL;
  const nonce=hex(crypto.getRandomValues(new Uint8Array(24)));
  const value=expires+'.'+nonce;
  return value+'.'+hex(await crypto.subtle.sign('HMAC',await signingKey(password),encoder.encode(value)));
}
async function authenticated(request,password){
  const token=(request.headers.get('Cookie')||'').split(';').map(x=>x.trim()).find(x=>x.startsWith(COOKIE+'='))?.slice(COOKIE.length+1)||'';
  const m=/^(\d{10})\.([a-f0-9]{48})\.([a-f0-9]{64})$/.exec(token);
  if(!m)return false;
  const now=Math.floor(Date.now()/1000);
  if(Number(m[1])<=now||Number(m[1])>now+TTL)return false;
  return crypto.subtle.verify('HMAC',await signingKey(password),unhex(m[3]),encoder.encode(m[1]+'.'+m[2]));
}
async function correctPassword(candidate,password){
  const key=await signingKey(password);
  const sig=await crypto.subtle.sign('HMAC',key,encoder.encode(password));
  return crypto.subtle.verify('HMAC',key,sig,encoder.encode(candidate));
}
function login(message='',status=200){
  return new Response('<!doctype html><html lang="el"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Watch Catalog</title><style>body{background:#0e0f12;color:#f4f5f8;font:16px system-ui;display:grid;place-items:center;min-height:100vh;margin:0}main{width:min(360px,85vw);padding:28px;border:1px solid #30343e;border-radius:18px;background:#17191f;box-sizing:border-box}h1{font-size:26px}b{color:#e50914}label{display:block;margin:20px 0 8px}input,button{font:inherit;box-sizing:border-box;width:100%;padding:13px;border-radius:9px}input{color:white;background:#20232b;border:1px solid #555}button{margin-top:14px;background:#e50914;border:0;color:white;font-weight:700}p{color:#b1b5c0}</style><main><h1><b>WATCH</b> / Catalog</h1><p>Ιδιωτική πρόσβαση</p><form method="post" action="/login"><label for="password">Κωδικός πρόσβασης</label><input id="password" name="password" type="password" required maxlength="256" autocomplete="current-password"><button type="submit">Είσοδος</button></form><p role="status">'+message+'</p></main></html>',{status,headers:{...headers,'Referrer-Policy':'same-origin','Content-Type':'text/html; charset=utf-8','Content-Security-Policy':"default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"}});
}

function imdbJson(data,status=200){
  return new Response(JSON.stringify(data),{status,headers:{...headers,'Content-Type':'application/json; charset=utf-8'}});
}
async function imdbSearch(u,env){
  const key=env.OMDB_API_KEY;
  if(typeof key!=='string'||!key.trim())return imdbJson({error:'not_configured'},503);
  const q=(u.searchParams.get('q')||'').trim();
  const type=u.searchParams.get('type')||'';
  const page=Number(u.searchParams.get('page')||1);
  if(q.length<2||q.length>150||!['','movie','series'].includes(type)||!Number.isInteger(page)||page<1||page>100)return imdbJson({error:'invalid_query'},400);
  const byId=/^tt\d{7,12}$/i.test(q);
  async function omdb(params){
    const target=new URL('https://www.omdbapi.com/');
    target.search=new URLSearchParams({apikey:key.trim(),r:'json',...params}).toString();
    const ctrl=new AbortController(),timer=setTimeout(()=>ctrl.abort(),12000);
    try{
      const response=await fetch(target,{signal:ctrl.signal,headers:{Accept:'application/json'}});
      if(!response.ok)throw Error('provider_error');
      return await response.json();
    }finally{clearTimeout(timer)}
  }
  function clean(item,detail){
    if(!/^tt\d{7,12}$/.test(String(item.imdbID))||!['movie','series'].includes(item.Type))return null;
    const raw=detail?.imdbRating,number=Number(raw);
    const rating=raw&&raw!=='N/A'&&Number.isFinite(number)&&number>=0&&number<=10?number:null;
    return {id:item.imdbID,title:String(item.Title||'').slice(0,300),year:String(item.Year||'').slice(0,30),type:item.Type,rating,ratingStatus:rating!==null?'rated':detail?.Response==='True'?'unrated':'unavailable',votes:rating!==null?String(detail.imdbVotes||'').slice(0,30):''};
  }
  try{
    if(byId){
      const detail=await omdb({i:q.toLowerCase(),plot:'short'});
      if(detail.Response!=='True'){
        if(/not found|incorrect imdb id/i.test(detail.Error||''))return imdbJson({results:[],total:0,page:1});
        return imdbJson({error:'provider_error'},502);
      }
      const result=clean(detail,detail);
      const results=result&&(!type||result.type===type)?[result]:[];
      return imdbJson({results,total:results.length,page:1});
    }
    const data=await omdb({s:q,page:String(page),...(type?{type}:{})});
    if(data.Response!=='True'){
      if(/not found/i.test(data.Error||''))return imdbJson({results:[],total:0,page});
      if(/too many results/i.test(data.Error||''))return imdbJson({error:'refine_query'},422);
      return imdbJson({error:'provider_error'},502);
    }
    const items=(Array.isArray(data.Search)?data.Search:[]).filter(x=>/^tt\d{7,12}$/.test(String(x.imdbID))&&['movie','series'].includes(x.Type)&&(!type||x.Type===type)).slice(0,10);
    const results=(await Promise.all(items.map(async item=>{let detail=null;try{detail=await omdb({i:item.imdbID,plot:'short'})}catch{}return clean(item,detail)}))).filter(Boolean);
    return imdbJson({results,total:Math.max(0,Math.min(1000,Number(data.totalResults)||0)),page});
  }catch{return imdbJson({error:'provider_error'},502)}
}

export default {
  async fetch(request,env){
    const password=env.WATCH_PASSWORD;
    if(typeof password!=='string'||!password.length)return new Response('Watch Catalog: WATCH_PASSWORD missing from active runtime.',{status:503,headers:{...headers,'Content-Type':'text/plain; charset=utf-8'}});
    if(password.length<16||password.length>256)return new Response('Watch Catalog: WATCH_PASSWORD must contain 16–256 characters.',{status:503,headers:{...headers,'Content-Type':'text/plain; charset=utf-8'}});
    const u=new URL(request.url);
    if(u.pathname==='/login'&&request.method==='POST'){
      if(request.headers.get('Origin')!==u.origin)return new Response('Forbidden',{status:403,headers});
      const len=Number(request.headers.get('Content-Length')||0);
      if(len>4096)return new Response('Request too large',{status:413,headers});
      let form;
      try{form=await request.formData()}catch{return login('Μη έγκυρη αίτηση.',400)}
      const candidate=form.get('password');
      if(typeof candidate!=='string'||candidate.length>256||!await correctPassword(candidate,password))return login('Λανθασμένος κωδικός.',401);
      return new Response(null,{status:303,headers:{...headers,Location:'/','Set-Cookie':COOKIE+'='+await newSession(password)+'; Path=/; Secure; HttpOnly; SameSite=Strict; Max-Age='+TTL}});
    }
    if(!['GET','HEAD'].includes(request.method))return new Response('Method not allowed',{status:405,headers});
    const allowed=await authenticated(request,password);
    if(!allowed){
      if(u.pathname==='/'||u.pathname==='/index.html'||u.pathname==='/login')return login();
      return new Response('Authentication required',{status:401,headers});
    }
    if(u.pathname==='/login')return new Response(null,{status:303,headers:{...headers,Location:'/'}});
    if(u.pathname==='/api/imdb/search')return request.method==='GET'?imdbSearch(u,env):imdbJson({error:'method_not_allowed'},405);
    if(u.pathname==='/')u.pathname='/index.html';
    if(!['/index.html','/catalog-view.html','/other-view.html'].includes(u.pathname)&&!/^\/private-imdb\/(?:manifest|ratings|today-\d+)\.json$/.test(u.pathname))return new Response('Not found',{status:404,headers});
    const asset=await env.ASSETS.fetch(new Request(u,request));
    const h=new Headers(asset.headers);
    for(const [k,v] of Object.entries(headers))h.set(k,v);
    return new Response(asset.body,{status:asset.status,statusText:asset.statusText,headers:h});
  }
};
