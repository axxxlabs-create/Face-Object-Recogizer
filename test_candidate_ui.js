'use strict';
const assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
const app=fs.readFileSync('static/app.js','utf8');
const ctx={URL};vm.createContext(ctx);vm.runInContext(app.slice(app.indexOf('function candidateKey('),app.indexOf('function downloadResearch(')),ctx);
const data={runs:[{provider:'Yandex',results:[{page_url:'https://example.org/a#top',title:'Blue cup',publisher:'Example'}]},{provider:'Bing',results:[{page_url:'https://example.org/a',title:'Blue cup',publisher:'Example'},{page_url:'https://example.org/b',title:'Red bowl',publisher:'Example'}]}]};
assert.equal(ctx.candidateRows(data).length,2);assert.equal(ctx.candidateRows(data,'',false).length,3);assert.equal(ctx.candidateRows(data,'red').length,1);assert.equal(ctx.candidateRows(data,'Bing').length,2);assert.equal(ctx.csvCell('=SUM(1,2)'),`"'=SUM(1,2)"`);assert.equal(ctx.csvCell('a"b'),'"a""b"');assert.equal(ctx.csvCell('  +1'),'"\'  +1"');console.log('7 candidate filter/deduplication/CSV assertions passed.');
