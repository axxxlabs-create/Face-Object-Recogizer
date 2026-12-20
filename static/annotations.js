'use strict';
// Coordinates are relative to the EXIF-oriented stored photo preview, never the tile.
function annotationBox(raw){
 try{const b=typeof raw==='string'?JSON.parse(raw):raw;if(!Array.isArray(b)||b.length!==4||!b.every(Number.isFinite)||b[2]<=0||b[3]<=0)return null;
 const [x,y,w,h]=b,l=Math.max(0,x),t=Math.max(0,y),r=Math.min(1,x+w),bottom=Math.min(1,y+h);return r>l&&bottom>t?[l,t,r-l,bottom-t]:null;}catch(e){return null;}
}
function annotationProjection(box,iw,ih,vw,vh,fit){
 if(!box||![iw,ih,vw,vh].every(n=>Number.isFinite(n)&&n>0))return null;
 const scale=(fit==='cover'?Math.max:Math.min)(vw/iw,vh/ih),w=iw*scale,h=ih*scale,x=(vw-w)/2,y=(vh-h)/2;
 const l=Math.max(0,x+box[0]*w),t=Math.max(0,y+box[1]*h),r=Math.min(vw,x+(box[0]+box[2])*w),b=Math.min(vh,y+(box[1]+box[3])*h);
 return r>l&&b>t?[l,t,r-l,b-t]:null;
}
function faceAnnotations(faces,name){return faces.map(f=>({box:f.box,label:name,kind:'face'}));}
function objectAnnotations(detections){return (detections||[]).map(d=>({box:d.box,label:d.review_status==='corrected'?`${d.label} (corrected)`: `${d.label} ${Math.round(d.score*100)}%${d.review_status==='rejected'?' (rejected)':''}`,kind:'object'}));}
function annotatedPhoto(id,annotations,alt='Photo preview',viewer=false){
 const valid=annotations.map(a=>({...a,box:annotationBox(a.box)})).filter(a=>a.box);
 return `<div class="annotated-photo${viewer?' annotation-viewer':''}"><img ${viewer?'class="preview"':'loading="lazy"'} src="/thumb/photo/${Number(id)}" alt="${esc(alt)}"><svg class="annotation-overlay" aria-hidden="true" data-regions="${esc(JSON.stringify(valid))}"></svg>${valid.length?`<span class="annotation-summary">${valid.length} ${valid[0].kind==='face'?'face':'object'} box${valid.length===1?'':'es'}</span>`:''}</div>`;
}
function drawAnnotations(wrapper){
 if(!wrapper.isConnected)return;
 const img=wrapper.querySelector('img'),svg=wrapper.querySelector('svg');if(!img||!svg)return;
 const w=img.clientWidth,h=img.clientHeight;svg.replaceChildren();if(!w||!h||!img.naturalWidth||!img.naturalHeight)return;
 svg.setAttribute('viewBox',`0 0 ${w} ${h}`);const fit=getComputedStyle(img).objectFit;
 const add=(tag,attrs,kind)=>{const el=document.createElementNS('http://www.w3.org/2000/svg',tag);for(const [key,value] of Object.entries(attrs))el.setAttribute(key,String(value));el.setAttribute('class',kind==='face'?'annotation-face':'annotation-object');svg.append(el);return el;};
 let regions;try{regions=JSON.parse(svg.dataset.regions||'[]');}catch(e){return;}
 for(const a of regions){const p=annotationProjection(annotationBox(a.box),img.naturalWidth,img.naturalHeight,w,h,fit);if(!p)continue;
 const [x,y,bw,bh]=p;const rect=add('rect',{x,y,width:bw,height:bh,rx:1},a.kind);const tip=document.createElementNS('http://www.w3.org/2000/svg','title');tip.textContent=a.label;rect.append(tip);
 // Keep text within the visible image; labels for cropped/tiny boxes may overlap.
 const font=w<180?10:12,tx=Math.max(2,Math.min(x+2,w-4)),ty=y>font+4?y-3:Math.min(h-3,y+font+3);
 const label=add('text',{x:tx,y:ty,'font-size':font},a.kind);label.textContent=String(a.label||'').slice(0,80);
 }
}
let annotationObserver=null;
function mountAnnotations(){
 if(annotationObserver)annotationObserver.disconnect();
 if(typeof ResizeObserver!=='undefined')annotationObserver=new ResizeObserver(entries=>{for(const e of entries)drawAnnotations(e.target);});
 document.querySelectorAll('.annotated-photo').forEach(w=>{drawAnnotations(w);annotationObserver?.observe(w);});
}
if(typeof document!=='undefined'){
 document.addEventListener('load',e=>{if(e.target.tagName==='IMG'){const w=e.target.closest('.annotated-photo');if(w)drawAnnotations(w);}},true);
 if(typeof window!=='undefined')window.addEventListener('resize',mountAnnotations);
}
