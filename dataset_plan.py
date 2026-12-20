#!/usr/bin/env python3
"""Create a small Open Images V7 download plan from official local CSV files.
Run on PC when the metadata files are large. No network access or download here.
"""
import argparse,csv,json,re,hashlib,heapq
from pathlib import Path
from training import label,box

def make_plan(class_file,box_file,metadata_file,classes,split,per_class=30,seed=42):
    if not 1<=per_class<=100 or not 1<=len(classes)<=20 or split not in ('train','validation','test'):raise ValueError('Select 1–20 classes, 1–100 images per class and an official split.')
    with open(class_file,encoding='utf-8-sig',newline='') as f: vocab={r[0]:r[1] for r in csv.reader(f) if len(r)>=2 and r[0].startswith(('/m/','/g/'))}
    requested={x.casefold() for x in classes};wanted={k:label(v) for k,v in vocab.items() if v.casefold() in requested or k.casefold() in requested}
    if len(wanted)!=len(requested):raise ValueError('One or more class names/IDs not found. Consult the class descriptions CSV.')
    # Bounded stable top-K by hash; avoid retaining every image ID in RAM.
    heaps={k:[] for k in wanted};seen={k:set() for k in wanted}
    with open(box_file,encoding='utf-8-sig',newline='') as f:
        for r in csv.DictReader(f):
            k=r.get('LabelName');i=r.get('ImageID','')
            if k not in wanted or not re.fullmatch('[a-f0-9]{16}',i) or r.get('IsGroupOf')=='1' or r.get('IsDepiction')=='1' or i in seen[k]:continue
            rank=int.from_bytes(hashlib.sha256(f'{seed}/{i}'.encode()).digest()[:8],'big');heap=heaps[k];item=(-rank,i)
            if len(heap)<per_class:heapq.heappush(heap,item);seen[k].add(i)
            elif item>heap[0]:old=heapq.heapreplace(heap,item);seen[k].remove(old[1]);seen[k].add(i)
    selected=set().union(*seen.values()); images={i:{'id':i,'split':split,'boxes':[],'license_verified':False} for i in sorted(selected)}
    with open(box_file,encoding='utf-8-sig',newline='') as f:
        for r in csv.DictReader(f):
            i=r.get('ImageID');k=r.get('LabelName')
            if i not in images or k not in wanted or r.get('IsGroupOf')=='1' or r.get('IsDepiction')=='1':continue
            try:
                x,y=float(r['XMin']),float(r['YMin']);b=box([x,y,float(r['XMax'])-x,float(r['YMax'])-y]); images[i]['boxes'].append({'label':wanted[k],'box':b})
            except (ValueError,KeyError):continue
    with open(metadata_file,encoding='utf-8-sig',newline='') as f:
        for r in csv.DictReader(f):
            i=r.get('ImageID');s=r.get('Subset','')
            if i not in images or s and s!=split:continue
            try:size=int(r.get('OriginalSize',''))
            except ValueError:size=None
            images[i].update({'source_url':r.get('OriginalURL',''),'landing_url':r.get('OriginalLandingURL',''),'author':r.get('Author',''),'license':r.get('License',''),'original_bytes':size,'original_md5':r.get('OriginalMD5',''),'rotation':r.get('Rotation','')})
    result=[r for r in images.values() if r.get('license') and r.get('landing_url') and r['boxes']]
    return {'source':'openimages-v7','split':split,'seed':seed,'classes':sorted(wanted.values()),'estimated_original_bytes':sum(r.get('original_bytes') or 0 for r in result),'unknown_sizes':sum(not r.get('original_bytes') for r in result),'note':'Original size and MD5 describe source files, not guaranteed mirror bytes. Check individual image rights and mark license_verified true only after review. Review box completeness after download. No person identity labels.','images':result}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--class-file',required=True);p.add_argument('--boxes',required=True);p.add_argument('--metadata',required=True);p.add_argument('--classes',required=True,help='Comma-separated official names or MIDs');p.add_argument('--split',choices=('train','validation','test'),required=True);p.add_argument('--per-class',type=int,default=30);p.add_argument('--seed',type=int,default=42);p.add_argument('--out',required=True);a=p.parse_args()
    plan=make_plan(a.class_file,a.boxes,a.metadata,[s.strip() for s in a.classes.split(',') if s.strip()],a.split,a.per_class,a.seed);out=Path(a.out);out.parent.mkdir(parents=True,exist_ok=True)
    with out.open('x',encoding='utf-8') as f:json.dump(plan,f,ensure_ascii=False,indent=2)
    print(f"{len(plan['images'])} candidate images, {plan['estimated_original_bytes']/1048576:.1f} MiB known original sizes. No image downloaded. Review licenses and split before import: {out}")
if __name__=='__main__':main()
