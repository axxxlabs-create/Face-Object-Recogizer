'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const ctx={esc:x=>String(x).replace(/&/g,'&amp;').replace(/"/g,'&quot;').replace(/</g,'&lt;').replace(/>/g,'&gt;')};vm.createContext(ctx);vm.runInContext(fs.readFileSync('static/annotations.js','utf8'),ctx);
const same=(actual,expected)=>{if(expected===null){assert.equal(actual,null);return;}assert.equal(actual.length,expected.length);actual.forEach((n,i)=>assert.ok(Math.abs(n-expected[i])<1e-7,`${n} != ${expected[i]}`));};
same(ctx.annotationBox('[0.1,0.2,0.5,0.5]'),[.1,.2,.5,.5]);same(ctx.annotationBox([-.1,.8,.4,.5]),[0,.8,.3,.2]);same(ctx.annotationBox('oops'),null);same(ctx.annotationBox([.1,.2,0,.3]),null);same(ctx.annotationBox([1.1,.2,.4,.3]),null);
same(ctx.annotationProjection([.1,.2,.5,.5],400,200,200,200,'contain'),[20,70,100,50]);same(ctx.annotationProjection([.1,.2,.5,.5],400,200,200,200,'cover'),[0,40,140,100]);same(ctx.annotationProjection([0,0,.1,.1],400,200,200,200,'cover'),null);
same(ctx.annotationProjection([.25,.25,.5,.5],200,400,200,200,'contain'),[75,50,50,100]);same(ctx.annotationProjection([.25,.25,.5,.5],200,400,200,200,'cover'),[50,0,100,200]);same(ctx.annotationProjection([.25,.25,.5,.5],200,400,400,800,'contain'),[100,200,200,400]);same(ctx.annotationProjection([0,0,1,1],0,0,100,100,'contain'),null);
assert.match(ctx.annotatedPhoto(1,[{box:[.1,.2,.3,.4],label:'<script>',kind:'face'}]),/&lt;script&gt;/);assert.match(ctx.annotatedPhoto(1,[]),/data-regions="\[\]"/);assert.match(ctx.objectAnnotations([{box:[0,0,1,1],label:'cat',score:.835}])[0].label,/cat 84%/);
console.log('Annotation geometry tests passed: malformed/clipped coordinates, landscape/portrait Fit and Fill, resize, escaped labels, empty regions.');
