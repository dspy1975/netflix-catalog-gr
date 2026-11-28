import {execFileSync} from 'node:child_process';
import {mkdir,readFile,writeFile,copyFile,stat,rm} from 'node:fs/promises';
const dest='.cloudflare-assets';
await rm(dest,{recursive:true,force:true});
await mkdir(dest,{recursive:true});
const html=await readFile('index.html','utf8');
if(!html.includes("credentials:'omit'")&&!html.includes("credentials:'same-origin'"))throw Error('Unexpected application fetch configuration');
await writeFile(dest+'/index.html',html.replaceAll("credentials:'omit'","credentials:'same-origin'").replace("const PROTECTED_IMDB=false","const PROTECTED_IMDB="+String(process.env.WATCH_IMDB_PERSONAL==='yes')));
for(const file of ['catalog-view.html','other-view.html']){
  const size=(await stat(file)).size;
  if(size>25*1024*1024)throw Error(file+' exceeds Cloudflare asset size limit');
  await copyFile(file,dest+'/'+file);
}
console.log('Prepared only the three application assets; existing site unchanged.');

// Opt in only after personal-use authorization and private hosting have been confirmed.
if(process.env.WATCH_IMDB_PERSONAL==='yes'){
  execFileSync('python3',['cloudflare/imdb_assets.py'],{stdio:'inherit',timeout:600000});
}
