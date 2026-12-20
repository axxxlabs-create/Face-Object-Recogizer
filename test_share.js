'use strict';
// Exercise the actual viewer share functions in isolation with simulated browser objects.
// This does not test Android's native share chooser or external services.
const assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
const app=fs.readFileSync('static/app.js','utf8');
const functions=app.slice(app.indexOf('async function prepareSearchCopy'),app.indexOf('async function openPhoto'));
function fixture({supported=true,canShare=true,httpOK=true,shareError=null,slow=false}={}){
 const button={disabled:true,textContent:'',isConnected:true},status={textContent:''},fetches=[],shares=[];
 let complete;
 const response={ok:httpOK,headers:{get:()=>httpOK?'image/jpeg':'application/json'},blob:async()=>new Blob(['test JPEG bytes'],{type:'image/jpeg'})};
 const ctx={searchCopy:null,currentPhoto:7,viewerRequest:3,sourceOpen:true,File,Blob,
 document:{querySelector:s=>s==='#share-status'?status:button},
 navigator:supported?{canShare:()=>canShare,share:data=>{shares.push(data);return shareError?Promise.reject(shareError):Promise.resolve();}}:{},
 fetch:(url,opts)=>{fetches.push({url,opts});return slow?new Promise(resolve=>{complete=()=>resolve(response);}):Promise.resolve(response);}};
 vm.createContext(ctx);vm.runInContext(functions,ctx);
 return {ctx,button,status,fetches,shares,complete:()=>complete()};
}
(async()=>{
 let t=fixture();await t.ctx.prepareSearchCopy(7,3);assert.equal(t.fetches[0].url,'/search-image?id=7');assert.equal(t.fetches[0].opts.credentials,'same-origin');assert.equal(t.shares.length,0);assert.equal(t.button.disabled,false);const sharing=t.ctx.shareSearchCopy();assert.equal(t.shares.length,1,'must invoke sharing synchronously');await sharing;assert.equal(t.shares[0].files[0].name,'search-photo-7.jpg');assert.equal(t.shares[0].files[0].type,'image/jpeg');assert.deepEqual(Object.keys(t.shares[0]),['files']);
 t=fixture({supported:false});await t.ctx.prepareSearchCopy(7,3);assert.equal(t.fetches.length,0);assert.equal(t.button.disabled,true);assert.match(t.status.textContent,/Download copy/);
 t=fixture({canShare:false});await t.ctx.prepareSearchCopy(7,3);assert.equal(t.button.disabled,true);await t.ctx.shareSearchCopy();assert.equal(t.shares.length,0);
 t=fixture({httpOK:false});await t.ctx.prepareSearchCopy(7,3);assert.equal(t.button.disabled,true);assert.match(t.status.textContent,/Download copy/);
 t=fixture({slow:true});const p=t.ctx.prepareSearchCopy(7,3);t.ctx.currentPhoto=8;t.ctx.viewerRequest=4;t.complete();await p;assert.equal(t.ctx.searchCopy,null);await t.ctx.shareSearchCopy();assert.equal(t.shares.length,0);
 t=fixture({slow:true});const q=t.ctx.prepareSearchCopy(7,3);t.ctx.sourceOpen=false;t.complete();await q;assert.equal(t.ctx.searchCopy,null);
 t=fixture({shareError:{name:'AbortError'}});await t.ctx.prepareSearchCopy(7,3);await t.ctx.shareSearchCopy();assert.match(t.status.textContent,/canceled/);assert.equal(t.button.disabled,false);
 t=fixture({shareError:{name:'NotAllowedError'}});await t.ctx.prepareSearchCopy(7,3);await t.ctx.shareSearchCopy();assert.match(t.status.textContent,/Download/);assert.equal(t.button.disabled,false);
 console.log('8 simulated Web Share scenarios passed.');
})().catch(e=>{console.error(e);process.exitCode=1;});
