'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const src=fs.readFileSync('static/app.js','utf8');
const functions=src.slice(src.indexOf('let reviewRequest='),src.indexOf('async function refresh(){'));
function element(){return {textContent:'',attrs:{},title:'',classList:{toggle(k,v){this[k]=v;}},setAttribute(k,v){this.attrs[k]=v;}};}
const nodes={'#review-badge':element(),'#review-pending':element(),'#review-scope':element()},calls=[];
const ctx={document:{querySelector:s=>nodes[s]},api:path=>new Promise(resolve=>calls.push({path,resolve}))};vm.createContext(ctx);vm.runInContext(functions,ctx);
const report=(n,visible=3)=>({pending:n,groups_considered:Math.min(visible,250),visible_groups:visible,display_limit:80});
(async()=>{
 ctx.setReviewCount(report(0));assert.equal(nodes['#review-badge'].textContent,'0');assert.equal(nodes['#review-badge'].classList['has-pending'],false);
 ctx.setReviewCount(report(91,251));assert.equal(nodes['#review-badge'].textContent,'91');assert.match(nodes['#review-scope'].textContent,/250 of 251/);assert.match(nodes['#review-scope'].textContent,/80 suggestions/);
 assert.match(nodes['#review-scope'].textContent,/Not sure.*pending/);
 const slow=ctx.fetchReviewReport(),fast=ctx.fetchReviewReport(true);assert.equal(calls[0].path,'/api/review?count=1');assert.equal(calls[1].path,'/api/review?summary=1');calls[1].resolve(report(1));await fast;calls[0].resolve(report(99));await slow;assert.equal(nodes['#review-badge'].textContent,'1');assert.match(nodes['#review-pending'].textContent,/1 pending review suggestion$/);
 const a=ctx.refreshReviewCount(),b=ctx.refreshReviewCount();await b;assert.equal(calls.length,3);calls[2].resolve(report(2));await a;assert.equal(nodes['#review-badge'].textContent,'2');
 console.log('Pending review UI simulation passed (zero, capped scope, singular/plural, stale responses, overlapping polls).');
})().catch(e=>{console.error(e);process.exitCode=1;});
