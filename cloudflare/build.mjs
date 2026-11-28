import {mkdir,readFile,writeFile,copyFile,stat} from 'node:fs/promises';
const dest='.cloudflare-assets';
await mkdir(dest,{recursive:true});
const html=await readFile('index.html','utf8');
if(!html.includes("credentials:'omit'")&&!html.includes("credentials:'same-origin'"))throw Error('Unexpected application fetch configuration');
await writeFile(dest+'/index.html',html.replaceAll("credentials:'omit'","credentials:'same-origin'"));
for(const file of ['catalog-view.html','other-view.html']){
  const size=(await stat(file)).size;
  if(size>25*1024*1024)throw Error(file+' exceeds Cloudflare asset size limit');
  await copyFile(file,dest+'/'+file);
}
console.log('Prepared only the three application assets; existing site unchanged.');
