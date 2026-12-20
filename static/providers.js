'use strict';
const el=id=>document.getElementById(id);let data,busy=false,cooldownUntil=0;
function updateCooldown(){const left=Math.max(0,Math.ceil((cooldownUntil-Date.now())/1000));el('cooldown').textContent=left?`Provider cooldown: ${left} seconds`:data?.search_running?'Search was active at last refresh. Refresh to check again.':'Provider cooldown clear';for(const b of document.querySelectorAll('[data-provider-test]'))b.disabled=busy||left>0||b.dataset.enabled!=='1'||!!data?.search_running;}
setInterval(updateCooldown,500);
async function load(body){if(busy)return;busy=true;el('status').textContent='Working…';try{const r=await fetch('/api/providers',body?{method:'POST',headers:{'Content-Type':'application/json','X-Organizer':'1'},body:JSON.stringify(body)}:{cache:'no-store'});if(r.status===401){location.replace('/login');return;}const d=await r.json();if(!r.ok)throw Error(d.error||'Request failed');data=d;cooldownUntil=Date.now()+1000*(d.cooldown_seconds||0);render();el('status').textContent='Ready';}catch(e){el('status').textContent=e.message;if(e.message==='Wait 15 seconds between requests')cooldownUntil=Date.now()+15000;}finally{busy=false;updateCooldown();}}
function move(index,delta){const order=data.providers.map(p=>p.provider);const target=index+delta;if(target<0||target>=order.length)return;[order[index],order[target]]=[order[target],order[index]];load({action:'order',order});}
function render(){
 el('default').textContent='Default: '+(data.default_provider||'No enabled providers');
 el('providers').replaceChildren();
 for(const [i,p] of data.providers.entries()){
  const section=document.createElement('section'),h=document.createElement('h2');section.className='panel';h.textContent=`${i+1}. ${p.provider}`;section.append(h);
  const stats=data.stats[p.provider],summary=document.createElement('p');summary.textContent=`${stats.attempts} attempts · ${stats.results} with candidates · ${stats.empty} empty · ${stats.failed} failed · mean ${stats.mean_seconds??'—'} s`;section.append(summary);
  const latest=document.createElement('p');latest.textContent=stats.latest?`Last ${stats.latest.kind}: ${stats.latest.message}`:'Not tested';section.append(latest);
  const enabled=document.createElement('input');enabled.type='checkbox';enabled.checked=!!p.enabled;const label=document.createElement('label');label.append(enabled,' Enabled');
  const timeout=document.createElement('input');timeout.type='number';timeout.min=10;timeout.max=60;timeout.value=p.timeout;const tl=document.createElement('label');tl.append(' Timeout (seconds) ',timeout);
  const save=document.createElement('button');save.textContent='Save settings';save.onclick=()=>load({action:'settings',provider:p.provider,enabled:enabled.checked,timeout:Number(timeout.value)});
  const test=document.createElement('button');test.textContent='Test provider';test.dataset.providerTest='1';test.dataset.enabled=p.enabled?'1':'0';test.disabled=!p.enabled;test.onclick=()=>{if(confirm('Upload a generated blue image to this provider? Confirm programmatic access is permitted.'))load({action:'test',provider:p.provider,consent:true});};
  const up=document.createElement('button');up.textContent='Move up';up.disabled=i===0;up.onclick=()=>move(i,-1);
  const down=document.createElement('button');down.textContent='Move down';down.disabled=i===data.providers.length-1;down.onclick=()=>move(i,1);
  section.append(label,tl,save,test,up,down);el('providers').append(section);
 }
 el('history').textContent=data.history.map(x=>`${x.created} UTC | ${x.provider} | ${x.kind} | ${x.status} | ${x.duration}s | ${x.message}`).join('\n')||'No tests yet.';
}
el('refresh').onclick=()=>load();el('download').onclick=()=>{if(!data)return;const url=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));const a=document.createElement('a');a.href=url;a.download='provider-report.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);};load();
