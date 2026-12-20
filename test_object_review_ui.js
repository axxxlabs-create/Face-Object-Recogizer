'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('static/app.js','utf8');
const ctx={esc:x=>String(x??'').replace(/&/g,'&amp;').replace(/"/g,'&quot;').replace(/</g,'&lt;').replace(/>/g,'&gt;'),content:{innerHTML:''},mountAnnotations(){},empty:(a,b)=>a+' '+b,view:'review',photoReviewMode:'objects',objectReviewState:'pending',objectReviewOffset:0,objectReviewRequest:0,objectModel:'nanodet',photoIds:[],objectWasRunning:false,objectReviewBusy:false,dialog:{open:false},viewerRequest:0,currentPhoto:0,objectOpen:false,msg(){},render:async()=>{},api:async()=>{}};
vm.createContext(ctx);vm.runInContext(fs.readFileSync('static/annotations.js','utf8'),ctx);vm.runInContext(source.slice(source.indexOf('function objectReviewCard('),source.indexOf('function saveObjectPrefs()')),ctx);
ctx.mountAnnotations=()=>{};
const row={id:1,photo_id:5,review_token:'a'.repeat(32),review_status:'pending',label:'cat',original_label:'cat',score:.8,box:[.1,.2,.3,.4],filename:'<fixture>.jpg'};
(async()=>{
 let h=ctx.objectReviewCard(row,['cat','dog'],false);assert.match(h,/data-object-review-id="1"/);assert.match(h,/data-decision="accept"/);assert.match(h,/data-decision="reject"/);assert.match(h,/data-decision="correct"/);assert.doesNotMatch(h,/data-decision="reopen"/);assert.match(h,/&lt;fixture&gt;/);assert.match(h,/data-regions=/);
 h=ctx.objectReviewCard({...row,review_status:'corrected',label:'dog'},['cat','dog'],true);assert.match(h,/data-decision="reopen" disabled/);assert.match(h,/Model predicted cat/);assert.match(h,/dog \(corrected\)/);assert.match(h,/value="dog" selected/);
 let calls=[];ctx.api=async(path,data)=>{calls.push([path,data]);return {counts:{pending:1,reviewed:0,accepted:0,corrected:0,rejected:0},total:1,rows:[row],labels:['cat','dog'],models:[{key:'nanodet',name:'NanoDet'}],running:false};};
 await ctx.renderObjectReviews('<nav>tabs</nav>');assert.match(ctx.content.innerHTML,/1 pending · 0 reviewed/);assert.match(ctx.content.innerHTML,/Object review/);assert.match(ctx.content.innerHTML,/data-decision="accept"/);assert.equal(ctx.photoIds[0],5);
 const card={dataset:{objectReviewId:'1',token:row.review_token},querySelector:()=>({value:'dog'})};const button={dataset:{decision:'correct'},closest:()=>card,disabled:false};await ctx.saveObjectReview(button);assert.equal(calls[1][0],'/api/object-reviews');assert.equal(calls[1][1].label,'dog');assert.equal(calls[1][1].token,row.review_token);assert.equal(button.disabled,false);
 console.log('Object review UI simulation passed: cards, escaping, review controls, model score, pending count and mutation payload.');
})().catch(e=>{console.error(e);process.exitCode=1;});
