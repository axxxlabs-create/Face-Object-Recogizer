'use strict';
const byId=id=>document.getElementById(id);
function render(id,rows,fields){
 const root=byId(id);root.replaceChildren();
 if(!rows.length){root.textContent='No records yet.';return;}
 for(const r of rows){const article=document.createElement('article');article.className='panel';const h=document.createElement('h3');h.textContent=r.name;article.append(h);const dl=document.createElement('dl');for(const [key,label] of fields){if(r[key]===undefined||r[key]===null)continue;const dt=document.createElement('dt'),dd=document.createElement('dd');dt.textContent=label;dd.textContent=String(r[key]);dl.append(dt,dd);}article.append(dl);root.append(article);}
}
async function refresh(){const button=byId('refresh');button.disabled=true;try{const res=await fetch('/api/model-registry',{cache:'no-store'});if(!res.ok)throw Error('Unable to load model inventory ('+res.status+')');const data=await res.json();render('builtins',data.builtins,[['kind','Task'],['path','Path'],['status','Status'],['bytes','Bytes'],['categories','Categories'],['input_size','Input side (px)'],['expected_sha','Expected SHA-256'],['source','Download source']]);render('custom',data.custom,[['kind','Type'],['id','Version ID'],['active','Active'],['bytes','Bytes'],['sha','Stored SHA-256'],['created','Created']]);byId('status').textContent='Inventory refreshed.';}catch(e){byId('status').textContent=e.message;}finally{button.disabled=false;}}
byId('refresh').addEventListener('click',refresh);refresh();
