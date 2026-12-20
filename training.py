"""Private non-person object/scene training datasets and versioned local classifiers.
No face embeddings, uploads, or automatic dataset downloads. Pillow and NumPy only.
"""
import itertools, csv, hashlib, io, json, math, os, re, shutil, sqlite3, threading, time, traceback, urllib.request, zipfile
from pathlib import Path
from contextlib import contextmanager
from PIL import Image, ImageOps
from demo_data import DEMO_NAME, DEMO_RIGHTS, samples as demo_samples
from object_models import MODELS as BUILTIN_MODELS, model_path
import numpy as np

MIB=1024**2
CACHE=700*MIB
RESERVE=500*MIB
MAX_IMAGE=12*MIB
MAX_SAMPLES=4000
MAX_TRAIN=1500
SPLITS=('train','val','test')
TASKS=('classifier','scene','detector','evaluation')
# Official source pages, not blanket image licenses or automatic download grants.
CATALOG={
 'demo': (DEMO_NAME,'classifier',DEMO_RIGHTS,'Generated locally; create via Load demo dataset. Cannot activate as a production classifier.',''),
 'local': ('Authorized local images','classifier','User-reviewed source rights','No external download',''),
 'openimages': ('Open Images V7','detector','Annotations CC BY 4.0; verify individual image licenses','Selective ID plan; crop review before training','https://storage.googleapis.com/openimages/web/download_v7.html'),
 'lvis': ('LVIS v1','detector','COCO image rights; shared COCO imagery','Off-device subset; not independent COCO evaluation','https://www.lvisdataset.org/'),
 'coco': ('COCO 2017','evaluation','Annotations CC BY 4.0; underlying image rights vary','Baseline / regression; not independent of COCO-trained detectors','https://cocodataset.org/dataset/detection-2017.htm'),
 'places': ('Places365','scene','Review dataset access terms; pretrained model terms separate','Import reviewed subset or compatible classifier; full dataset off-device','https://places2.csail.mit.edu/download.html'),
 'fashionpedia': ('Fashionpedia','detector','Annotations CC BY 4.0; image rights vary','Off-device subset; COCO boxes, not apparel attributes','https://fashionpedia.github.io/home/'),
 'pets': ('Oxford-IIIT Pet','classifier','CC BY-SA 4.0; original image copyrights remain','Breed classification; import selected split/class folders','https://www.robots.ox.ac.uk/~vgg/data/pets/'),
 'food101': ('Food-101','classifier','Image rights require verification','Off-device subset; preserve official test','https://data.vision.ee.ethz.ch/cvl/vision2/datasets_extra/food-101/'),
 'doclaynet': ('DocLayNet','evaluation','CDLA-Permissive-1.0','Small dev subset; document layout, not screenshot classifier','https://github.com/DS4SD/DocLayNet'),
 'caltech': ('Caltech-101','evaluation','Verify image and dataset rights before import','Compact benchmark; exclude face/person identity categories','https://data.caltech.edu/records/mzrjq-6wc02'),
 'voc': ('PASCAL VOC','evaluation','Underlying source image terms apply','Convert reviewed subset to COCO or class folders','https://www.robots.ox.ac.uk/~vgg/projects/pascal/VOC/voc2012/'),
 'objects365': ('Objects365','detector','Academic use only; registration and redistribution restrictions','Manual access only; no automatic download','https://www.objects365.org/download.html'),
 'imagenet': ('ImageNet','classifier','Access agreement; non-commercial research/education restrictions','Manual access only; no automatic download','https://www.image-net.org/download')}
SCHEMA='''CREATE TABLE IF NOT EXISTS datasets(id INTEGER PRIMARY KEY AUTOINCREMENT,name TEXT NOT NULL,source TEXT NOT NULL,task TEXT NOT NULL,rights TEXT NOT NULL,created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS samples(id INTEGER PRIMARY KEY AUTOINCREMENT,dataset INTEGER NOT NULL REFERENCES datasets(id) ON DELETE CASCADE,label TEXT NOT NULL,split TEXT NOT NULL,original_split TEXT NOT NULL,sha TEXT NOT NULL,original_sha TEXT NOT NULL,phash TEXT NOT NULL,jpeg BLOB NOT NULL,width INTEGER NOT NULL,height INTEGER NOT NULL,boxes TEXT NOT NULL,reviewed INTEGER NOT NULL,meta TEXT NOT NULL,UNIQUE(dataset,sha));
CREATE INDEX IF NOT EXISTS sample_ds ON samples(dataset,split,label);
CREATE TABLE IF NOT EXISTS models(id INTEGER PRIMARY KEY AUTOINCREMENT,dataset INTEGER REFERENCES datasets(id) ON DELETE CASCADE,name TEXT NOT NULL,kind TEXT NOT NULL,payload BLOB NOT NULL,metadata TEXT NOT NULL,sha TEXT NOT NULL,created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS active(dataset INTEGER PRIMARY KEY REFERENCES datasets(id) ON DELETE CASCADE,model INTEGER NOT NULL REFERENCES models(id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS training_forms(dataset INTEGER REFERENCES datasets(id) ON DELETE CASCADE,kind TEXT NOT NULL,settings TEXT NOT NULL,PRIMARY KEY(dataset,kind));
CREATE TABLE IF NOT EXISTS model_paths(key TEXT PRIMARY KEY,name TEXT NOT NULL,kind TEXT NOT NULL,path TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS predictions(model INTEGER REFERENCES models(id) ON DELETE CASCADE,photo_sha TEXT NOT NULL,label TEXT NOT NULL,margin REAL NOT NULL,PRIMARY KEY(model,photo_sha));'''

def dump(x): return json.dumps(x,ensure_ascii=False,allow_nan=False,sort_keys=True,separators=(',',':'))
def sha(b): return hashlib.sha256(b).hexdigest()
def string(v,n=120):
    if not isinstance(v,str) or not v.strip() or len(v)>n or any(ord(c)<32 for c in v): raise ValueError('Invalid or empty text field')
    return v.strip()
def label(v):
    v=string(v,80)
    if v.lower() in ('person','face','human','people','identity','unknown person','face recognition') or v.lower().startswith(('face_','face ','identity:','person:')): raise ValueError('Use non-person object or scene categories, not identity labels.')
    return v

def num(v,low,high):
    if type(v) is not int or not low<=v<=high: raise ValueError(f'Expected integer from {low} to {high}')
    return v

def box(v):
    if not isinstance(v,list) or len(v)!=4 or any(type(x) not in (int,float) or not math.isfinite(x) for x in v): raise ValueError('Box must contain four finite normalized coordinates x,y,width,height.')
    x,y,w,h=map(float,v)
    if min(x,y)<0 or min(w,h)<=0 or x+w>1.000001 or y+h>1.000001: raise ValueError('Box is outside image.')
    return [x,y,min(w,1-x),min(h,1-y)]
def read_image(path):
    p=Path(path)
    if not p.is_file() or p.stat().st_size>MAX_IMAGE: raise ValueError('Image missing or exceeds 12 MiB.')
    with p.open('rb') as f: b=f.read(MAX_IMAGE+1)
    if len(b)>MAX_IMAGE: raise ValueError('Image too large.')
    return b

def image_data(raw, crop=None):
    with Image.open(io.BytesIO(raw)) as im:
        if im.width*im.height>20_000_000: raise ValueError('Training image exceeds 20 megapixels.')
        im=ImageOps.exif_transpose(im).convert('RGB')
        if crop:
            x,y,w,h=box(crop); W,H=im.size; im=im.crop((round(x*W),round(y*H),round((x+w)*W),round((y+h)*H)))
        if min(im.size)<8: raise ValueError('Training crop too small.')
        im.thumbnail((640,640),Image.Resampling.LANCZOS)
        # 64-bit difference hash: conservative near-copy screening, not semantic similarity.
        a=np.asarray(im.convert('L').resize((9,8),Image.Resampling.LANCZOS)); ph=int.from_bytes(np.packbits((a[:,1:]>a[:,:-1]).reshape(-1)).tobytes(),'big')
        b=io.BytesIO(); im.save(b,'JPEG',quality=85,optimize=True)
        return b.getvalue(),im.width,im.height,f'{ph:016x}'

def feature(raw):
    with Image.open(io.BytesIO(raw)) as im:
        a=np.asarray(im.convert('RGB').resize((32,32)),dtype=np.float32)/255
    # Lightweight spatial RGB, color histograms and unsigned gradient orientation.
    small=a.reshape(4,8,4,8,3).mean(axis=(1,3)).ravel()
    hist=np.concatenate([np.histogram(a[:,:,i],bins=8,range=(0,1))[0]/1024 for i in range(3)])
    gray=a.mean(axis=2); gy,gx=np.gradient(gray); mag=np.hypot(gx,gy); ang=(np.arctan2(gy,gx)%np.pi)*8/np.pi
    hog=[]
    for y in range(0,32,8):
        for x in range(0,32,8):
            h=np.bincount(np.minimum(7,ang[y:y+8,x:x+8].astype(int)).ravel(),weights=mag[y:y+8,x:x+8].ravel(),minlength=8); hog.extend(h/(h.sum()+1e-6))
    return np.concatenate([small,hist,hog]).astype(np.float32)

def classify(model,raw):
    x=(feature(raw)-np.asarray(model['mean']))/np.asarray(model['scale']); scores=x@np.asarray(model['weights'])+np.asarray(model['bias']); ix=np.argsort(scores)[::-1]
    return model['labels'][int(ix[0])],float(scores[ix[0]]-scores[ix[1]])

def onnx_scores(payload,metadata,raw):
    import cv2
    if not payload or len(payload)>64*MIB:raise ValueError('ONNX file exceeds 64 MiB.')
    net=cv2.dnn.readNetFromONNX(np.frombuffer(payload,dtype=np.uint8))
    size=metadata['size']
    with Image.open(io.BytesIO(raw)) as im:
        a=np.asarray(im.convert('RGB').resize((size,size),Image.Resampling.BILINEAR),dtype=np.float32)/255
    a=(a-np.asarray(metadata['mean'],dtype=np.float32))/np.asarray(metadata['std'],dtype=np.float32)
    net.setInput(np.ascontiguousarray(a.transpose(2,0,1)[None]))
    names=net.getUnconnectedOutLayersNames()
    if len(names)!=1:raise ValueError('Classifier must have exactly one output.')
    out=np.asarray(net.forward()).reshape(-1)
    if len(out)!=len(metadata['classes']) or not np.isfinite(out).all():raise ValueError('ONNX output does not match ordered labels or has invalid values.')
    return out

def infer_model(row,raw):
    if sha(row['payload'])!=row['sha']:raise ValueError('Model checksum mismatch')
    if row['kind']=='ridge':return classify(json.loads(row['payload']),raw)
    metadata=json.loads(row['metadata']);scores=onnx_scores(row['payload'],metadata,raw);ix=np.argsort(scores)[::-1]
    return metadata['classes'][int(ix[0])],float(scores[ix[0]]-scores[ix[1]])

def split_for(digest):
    n=int(digest[:8],16)%100
    return 'train' if n<70 else 'val' if n<85 else 'test'

class TrainingCenter:
    def __init__(self,lib):
        self.lib=lib; self.db=lib.db.with_name(lib.db.name+'.training.sqlite3'); self.lock=threading.RLock(); self.stop=threading.Event(); self.status={'running':False,'message':'Ready','done':0,'added':0,'skipped':0}; self.cache=CACHE; self.reserve=RESERVE
        fd=os.open(self.db,os.O_CREAT|os.O_RDWR,0o600);os.close(fd);os.chmod(self.db,0o600)
        with self.connect() as c: c.executescript(SCHEMA)
        # Registry records actual configured paths, not another copy of model weights.
        self.import_dir=self.db.parent/'training-imports'
        try:self.import_dir.mkdir(exist_ok=True,mode=0o700)
        except OSError:pass  # form validation reports missing/unusable folders
        self.record_model_paths()
    def record_model_paths(self,weights=None):
        rows=[(key,m['name'],'COCO object detector',str(model_path(key).resolve())) for key,m in BUILTIN_MODELS.items()]
        if weights is not None:
            rows.extend((('yunet','YuNet','Existing face detector',str(weights[0])),('sface','SFace','Existing grouping model',str(weights[1]))))
        with self.lock,self.connect() as c:
            c.executemany('INSERT INTO model_paths VALUES(?,?,?,?) ON CONFLICT(key) DO UPDATE SET name=excluded.name,kind=excluded.kind,path=excluded.path',rows)
    def form_defaults(self,c):
        forms={}
        for r in c.execute('SELECT dataset,kind,settings FROM training_forms'):
            forms.setdefault(str(r['dataset']),{})[r['kind']]=json.loads(r['settings'])
        return forms
    def save_form(self,ds,kind,settings):
        with self.lock,self.connect() as c:
            self.dataset(c,ds)
            c.execute('INSERT INTO training_forms VALUES(?,?,?) ON CONFLICT(dataset,kind) DO UPDATE SET settings=excluded.settings',(ds,kind,dump(settings)))
    def path_registry(self,c):
        out=[]
        for r in c.execute('SELECT * FROM model_paths ORDER BY kind,key'):
            d=dict(r);p=Path(d['path'])
            try:d['bytes']=p.stat().st_size if p.is_file() else 0
            except OSError:d['bytes']=0
            d['present']=d['bytes']>0
            d['size_matches']=d['bytes']==BUILTIN_MODELS[d['key']]['size'] if d['key'] in BUILTIN_MODELS else None
            out.append(d)
        return out
    def demo(self,d):
        # A transaction creates all samples together; cancellation leaves no partial demo.
        with self.lock,self.connect() as c:
            existing=c.execute("SELECT id FROM datasets WHERE source='demo' ORDER BY id DESC LIMIT 1").fetchone()
            if existing:return {'demo_dataset':existing[0],'existing':True}
            prepared=[]
            old=[(r['split'],r['sha'],r['original_sha'],r['phash']) for r in c.execute('SELECT split,sha,original_sha,phash FROM samples')]
            for lab,split,raw in demo_samples():
                if self.stop.is_set():return {'stopped':True}
                jpeg,w,h,ph=image_data(raw);digest=sha(jpeg);orig=sha(raw)
                if any(a!=split and (b==digest or o==orig or (int(q,16)^int(ph,16)).bit_count()<=4) for a,b,o,q in old):
                    raise ValueError('Demo sample conflicts with an existing split; no demo was created.')
                old.append((split,digest,orig,ph))
                prepared.append((lab,split,split,digest,orig,ph,jpeg,w,h,'[]',1,dump({'source':'generated synthetic demo','original_sha256':orig,'synthetic':True,'rights':DEMO_RIGHTS})))
            self.guard(sum(len(r[6])+8192 for r in prepared))
            if c.execute('SELECT count(*) FROM samples').fetchone()[0]+len(prepared)>MAX_SAMPLES:raise ValueError('Not enough sample slots for demo.')
            ds=c.execute('INSERT INTO datasets(name,source,task,rights) VALUES(?,?,?,?)',(DEMO_NAME,'demo','classifier',DEMO_RIGHTS)).lastrowid
            c.executemany('INSERT INTO samples(dataset,label,split,original_split,sha,original_sha,phash,jpeg,width,height,boxes,reviewed,meta) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',[(ds,*r) for r in prepared])
            self.status['done']=self.status['added']=len(prepared)
            return {'demo_dataset':ds,'samples':len(prepared),'note':'Synthetic workflow demo; not real-world accuracy.'}
    def validate_import(self,d):
        if d.get('authorized') is not True:raise ValueError('Confirm rights before importing.')
        if not isinstance(d.get('root'),str) or not d['root'].strip():raise ValueError('Choose the extracted dataset folder, or use Load demo dataset first.')
        root=Path(d['root'].strip()).expanduser().resolve()
        if not root.is_dir() or root==Path('/'):raise ValueError('Dataset folder does not exist. Use an existing extracted folder: '+str(root))
        mode=d.get('mode'); split=d.get('split','auto');num(d.get('limit',100),1,1000)
        if mode not in ('folders','coco') or split not in (*SPLITS,'auto'):raise ValueError('Choose a valid format and split.')
        with self.connect() as c:data=self.dataset(c,d.get('dataset'))
        if data['source']=='demo':raise ValueError('The synthetic demo is separate. Create a local dataset for your own images.')
        if data['source']!='local' and split=='auto' and mode!='folders':raise ValueError('Use the original official split.')
        settings={'root':str(root),'mode':mode,'split':split,'limit':d.get('limit',100),'classes':[label(x) for x in d.get('classes',[])],'annotations':''}
        if mode=='coco':
            if not isinstance(d.get('annotations'),str) or not d['annotations'].strip():raise ValueError('Select a local COCO JSON file.')
            p=Path(d['annotations']).expanduser().resolve()
            if not p.is_file() or p.stat().st_size>32*MIB:raise ValueError('Use an existing filtered COCO JSON under 32 MiB.')
            settings['annotations']=str(p)
        else:
            if not any(p.is_file() and p.suffix.lower() in ('.jpg','.jpeg','.png','.webp','.bmp') for p in itertools.chain(root.glob('*/*'),root.glob('*/*/*'))):raise ValueError('No class-folder images found. Use class/images or split/class/images, or Load demo dataset.')
        return settings
    def check_ready(self,ds,action):
        with self.connect() as c:
            data=self.dataset(c,ds)
            rows=c.execute('SELECT label,split,count(*) n FROM samples WHERE dataset=? AND reviewed=1 GROUP BY label,split',(ds,)).fetchall()
        if action=='export' and not rows:raise ValueError('No reviewed samples to export. Load the demo or import and approve samples first.')
        if action=='train':
            if data['task'] not in ('classifier','scene'):raise ValueError('Local training is for classifier/scene datasets.')
            counts={(r['label'],r['split']):r['n'] for r in rows};classes={r['label'] for r in rows if r['split']=='train'}
            if not 2<=len(classes)<=50:raise ValueError('Training needs at least two reviewed classes (maximum 50). Load the demo or review your own samples.')
            if any(counts.get((lab,'train'),0)<3 or counts.get((lab,'val'),0)<1 for lab in classes):raise ValueError('Each class needs at least 3 reviewed training samples and 1 validation sample.')
            if any(r['label'] not in classes for r in rows):raise ValueError('Every validation/test class must occur in training.')
            if sum(r['n'] for r in rows)>MAX_TRAIN:raise ValueError('Limit local training to 1500 reviewed samples.')

    @contextmanager
    def connect(self):
        c=sqlite3.connect(self.db,timeout=30);c.row_factory=sqlite3.Row;c.execute('PRAGMA foreign_keys=ON');c.execute('PRAGMA busy_timeout=30000')
        try:
            with c: yield c
        finally:c.close()
    def usage(self):
        return sum(p.stat().st_size for p in [self.db,Path(str(self.db)+'-wal'),Path(str(self.db)+'-journal'),Path(str(self.db)+'-shm')] if p.exists())
    def guard(self,n):
        if self.usage()+2*n>self.cache or shutil.disk_usage(self.db.parent).free<self.reserve+2*n: raise ValueError('Training cache/storage limit reached. Free space or export/remove a dataset first.')
    def overview(self):
        with self.connect() as c:
            ds=[dict(r) for r in c.execute('SELECT d.*, (SELECT count(*) FROM samples s WHERE s.dataset=d.id) samples,(SELECT count(*) FROM samples s WHERE s.dataset=d.id AND s.reviewed=0) pending,(SELECT model FROM active WHERE dataset=d.id) active,(SELECT count(*) FROM samples s WHERE s.dataset=d.id AND s.reviewed=1) reviewed FROM datasets d ORDER BY id DESC')]
            models=[{**dict(r),'metadata':json.loads(r['metadata'])} for r in c.execute('SELECT id,dataset,name,kind,metadata,sha,created FROM models ORDER BY id DESC')]
            paths=self.path_registry(c); forms=self.form_defaults(c)
        return {'model_paths':paths,'forms':forms,'import_dir':str(self.import_dir),'datasets':ds,'models':models,'catalog':[{'key':k,'name':v[0],'task':v[1],'rights':v[2],'note':v[3],'url':v[4]} for k,v in CATALOG.items()],'status':dict(self.status),'cache':self.usage(),'limit':self.cache,'free':shutil.disk_usage(self.db.parent).free,'reserve':self.reserve,'db':str(self.db)}
    def dataset(self,c,i):
        r=c.execute('SELECT * FROM datasets WHERE id=?',(num(i,1,2**31-1),)).fetchone()
        if not r: raise ValueError('Dataset not found')
        return r
    def create(self,d):
        source=d.get('source');task=d.get('task')
        if source=='demo':raise ValueError('Use Load demo dataset to generate synthetic examples.')
        if source not in CATALOG or task not in TASKS: raise ValueError('Invalid dataset source or task.')
        if (CATALOG[source][1]=='evaluation' or source in ('objects365','imagenet')) and task!='evaluation': raise ValueError('This catalog entry is evaluation-only.')
        if d.get('authorized') is not True: raise ValueError('Confirm source rights and non-person object/scene use.')
        with self.lock,self.connect() as c:
            self.guard(4096)
            return {'id':c.execute('INSERT INTO datasets(name,source,task,rights) VALUES(?,?,?,?)',(string(d.get('name')),source,task,string(d.get('rights'),1000))).lastrowid}
    def add(self,ds,raw,lab,split='auto',original_split='',boxes=None,reviewed=False,meta=None,crop=None):
        lab=label(lab); original=sha(raw); jpeg,w,h,ph=image_data(raw,crop); digest=sha(jpeg)
        boxes=[{'label':label(b['label']),'box':box(b['box'])} for b in (boxes or [])]
        if len(boxes)>100 or (crop and boxes): raise ValueError('Invalid boxes for sample.')
        if split not in (*SPLITS,'auto'): raise ValueError('Invalid split.')
        meta=dict(meta or {});meta['original_sha256']=original;meta['crop']=crop;meta['rights_attested']=True
        with self.lock,self.connect() as c:
            self.dataset(c,ds); self.guard(len(jpeg)+8192)
            if c.execute('SELECT count(*) FROM samples').fetchone()[0]>=MAX_SAMPLES: raise ValueError('Maximum 4000 cached samples reached.')
            if c.execute('SELECT 1 FROM samples WHERE dataset=? AND sha=?',(ds,digest)).fetchone(): return {'duplicate':True}
            # A source image (including crops) and all conservatively matched copies must share a split across datasets.
            near={r['split'] for r in c.execute('SELECT split,sha,original_sha,phash FROM samples') if r['original_sha']==original or r['sha']==digest or (int(r['phash'],16)^int(ph,16)).bit_count()<=4}
            if len(near)>1 or (split!='auto' and near and split not in near): raise ValueError('Duplicate/source-image split conflict; excluded to avoid leakage.')
            if split=='auto':split=next(iter(near)) if near else split_for(digest)
            if original_split and original_split!=split: raise ValueError('Original split cannot be reassigned.')
            i=c.execute('INSERT INTO samples(dataset,label,split,original_split,sha,original_sha,phash,jpeg,width,height,boxes,reviewed,meta) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',(ds,lab,split,original_split,digest,original,ph,jpeg,w,h,dump(boxes),int(reviewed),dump(meta))).lastrowid
            return {'id':i,'split':split}
    def photo_sample(self,d):
        if d.get('authorized') is not True: raise ValueError('Confirm permission and that the selected sample/crop contains no people or identity labels.')
        with self.lib.connect() as c:
            r=c.execute('SELECT thumb,sha FROM photos WHERE id=? AND trash_from IS NULL',(num(d.get('photo'),1,2**31-1),)).fetchone()
        if not r: raise ValueError('Active library photo not found.')
        ds=d.get('dataset');crop=d.get('crop'); boxes=d.get('boxes',[])
        with self.connect() as c:
            data=self.dataset(c,ds);task=data['task']
        if data['source']=='demo':raise ValueError('Use a separate local dataset for real photo samples.')
        if task=='detector' and crop: raise ValueError('Detector annotations use the whole preview, not a crop.')
        if task=='detector' and not boxes and d.get('label')!='background': raise ValueError('Add reviewed boxes or use background for a verified negative.')
        return self.add(ds,r['thumb'],d.get('label'),d.get('split','auto'),boxes=boxes,reviewed=True,meta={'source':'local preview','library_sha256':r['sha']},crop=crop)
    def list_samples(self,ds,offset=0,pending=False):
        with self.connect() as c:
            d=dict(self.dataset(c,ds));f=' AND reviewed=0' if pending else ''
            rows=[{**dict(r),'boxes':json.loads(r['boxes']),'meta':json.loads(r['meta'])} for r in c.execute('SELECT id,label,split,original_split,sha,phash,width,height,boxes,reviewed,meta FROM samples WHERE dataset=?'+f+' ORDER BY reviewed,id LIMIT 48 OFFSET ?',(ds,offset))]
            counts=[dict(r) for r in c.execute('SELECT label,split,count(*) n,sum(reviewed) reviewed FROM samples WHERE dataset=? GROUP BY label,split ORDER BY label,split',(ds,))]
            return {'dataset':d,'rows':rows,'counts':counts,'total':c.execute('SELECT count(*) FROM samples WHERE dataset=?'+f,(ds,)).fetchone()[0]}
    def thumb(self,i):
        with self.connect() as c:
            r=c.execute('SELECT jpeg FROM samples WHERE id=?',(i,)).fetchone();return r[0] if r else None
    def review(self,d):
        i=num(d.get('id'),1,2**31-1)
        with self.lock,self.connect() as c:
            r=c.execute('SELECT s.*,d.task FROM samples s JOIN datasets d ON d.id=s.dataset WHERE s.id=?',(i,)).fetchone()
            if not r: raise ValueError('Sample not found')
            if d.get('delete') is True:
                c.execute('DELETE FROM samples WHERE id=?',(i,));return {'ok':True}
            if d.get('authorized') is not True: raise ValueError('Confirm source rights, no people and annotation completeness for the selected task.')
            lab=label(d.get('label'));boxes=[{'label':label(b['label']),'box':box(b['box'])} for b in d.get('boxes',[])]
            if len(boxes)>100 or r['task']=='detector' and not boxes and lab!='background': raise ValueError('Detector sample needs complete boxes or a confirmed background negative.')
            c.execute('UPDATE samples SET label=?,boxes=?,reviewed=1 WHERE id=?',(lab,dump(boxes),i));return {'ok':True}
    def start(self,d,fn):
        with self.lock:
            if self.status['running']: raise ValueError('A training job is running.')
            with self.lib.lock:
                if self.lib.status['running'] or self.lib.object_status['running']: raise ValueError('Stop photo/object scans before starting a training job.')
                self.stop.clear();self.status={'running':True,'message':'Starting','done':0,'added':0,'skipped':0}
            def run():
                try:
                    result=fn(d); self.status['message']='Stopped' if self.stop.is_set() else 'Completed';self.status['result']=result
                except Exception as e:
                    self.lib.diagnostics.event(40,'training','Training job failed',e)
                    self.status['message']='Failed: '+str(e)[:400]
                    if not isinstance(e,ValueError):traceback.print_exc()
                finally:self.status['running']=False
            threading.Thread(target=run,daemon=True).start()
            return {'ok':True}
    def import_job(self,d):
        settings=self.validate_import(d)
        ds=d.get('dataset'); mode=d.get('mode');limit=num(d.get('limit',100),1,1000)
        with self.connect() as c: dataset=dict(self.dataset(c,ds))
        root=Path(settings['root']); selected=set(settings['classes'])
        if not d.get('root') or not root.is_dir() or root==Path('/'): raise ValueError('Provide the local extracted dataset folder.')
        split=d.get('split','auto')
        if split not in (*SPLITS,'auto'): raise ValueError('Invalid split.')
        if dataset['source']!='local' and split=='auto' and mode!='folders': raise ValueError('Use the original official split.')
        if mode=='folders':
            def entries():
                # Split/class/image, or class/image with explicitly selected split. Never extract archives.
                for p in itertools.chain(root.glob('*/*'),root.glob('*/*/*')):
                    if p.is_symlink() or not p.is_file() or p.suffix.lower() not in ('.jpg','.jpeg','.png','.webp','.bmp'):continue
                    rel=p.relative_to(root).parts
                    s={'train':'train','val':'val','validation':'val','test':'test'}.get(rel[0]) if len(rel)==3 else split
                    if not s or s=='auto' and dataset['source']!='local':continue
                    yield p,s,rel[-2],[],{'source_file':str(p.relative_to(root))},None
        elif mode=='coco':
            p=Path(settings['annotations'])
            if not p.is_file() or p.stat().st_size>32*MIB: raise ValueError('Use an off-device filtered COCO JSON under 32 MiB.')
            data=json.loads(p.read_text()); cats={x['id']:x['name'] for x in data['categories']}; ann={}
            for a in data['annotations']:
                if a.get('iscrowd') or a.get('ignore'):continue
                name=cats[a['category_id']]
                if selected and name not in selected:continue
                try:lab=label(name)
                except ValueError:continue
                ann.setdefault(a['image_id'],[]).append((lab,a['bbox']))
            def entries():
                for im in data['images']:
                    if im['id'] not in ann:continue
                    p=(root/im['file_name']).resolve()
                    if not p.is_relative_to(root):continue
                    boxes=[]
                    for lab,b in ann[im['id']]:
                        try:boxes.append({'label':lab,'box':box([b[0]/im['width'],b[1]/im['height'],b[2]/im['width'],b[3]/im['height']])})
                        except (ValueError,ZeroDivisionError,TypeError):continue
                    if not boxes:continue
                    m={'source_file':im['file_name'],'image_id':str(im['id']),'source_url':im.get('coco_url',''),'annotation_note':'Selected boxes; verify completeness manually before export.'}
                    if dataset['task'] in ('classifier','scene'):
                        for b in boxes:yield p,split,b['label'],[],m,b['box']
                    else:yield p,split,boxes[0]['label'],boxes,m,None
        else:raise ValueError('Choose folders or COCO JSON.')
        errors=[]
        for p,s,lab,boxes,meta,crop in entries():
            if self.stop.is_set() or self.status['done']>=limit:break
            if selected and lab not in selected:continue
            self.status['done']+=1
            try:
                if not p.resolve().is_relative_to(root):raise ValueError('Path outside dataset root')
                if dataset['task']=='detector' and mode=='folders':meta['annotation_note']='No boxes; annotate and review first.'
                r=self.add(ds,read_image(p),lab,s,s if s!='auto' else '',boxes,False,meta,crop)
                self.status['skipped' if r.get('duplicate') else 'added']+=1
            except Exception as e:
                self.status['skipped']+=1
                if len(errors)<12:errors.append(str(e)[:200])
                if 'storage limit' in str(e) or '4000 cached' in str(e):raise
        if self.status['added']>0 or self.status['skipped']>0 and not errors:self.save_form(ds,'import',settings)
        return {'errors':errors}
    def download_job(self,d):
        if d.get('authorized') is not True:raise ValueError('Review each source image license before downloading.')
        ds=d.get('dataset');p=Path(d.get('plan','')).expanduser();limit=num(d.get('limit',100),1,500); budget=num(d.get('budget',100),1,300)*MIB
        with self.connect() as c:
            if self.dataset(c,ds)['source']!='openimages':raise ValueError('Select an Open Images dataset.')
        if not p.is_file() or p.stat().st_size>4*MIB:raise ValueError('Plan must be a local JSON under 4 MiB.')
        plan=json.loads(p.read_text()); items=plan['images']; errors=[]; downloaded=0
        if plan.get('source')!='openimages-v7' or not isinstance(items,list):raise ValueError('Invalid plan format.')
        with self.connect() as c: task=self.dataset(c,ds)['task']
        for r in items[:limit]:
            if self.stop.is_set():break
            split=r['split'];id=r['id'];s='val' if split=='validation' else split
            if split not in ('train','validation','test') or not re.fullmatch('[a-f0-9]{16}',id):raise ValueError('Invalid Open Images ID or split.')
            if r.get('license_verified') is not True or not r.get('license') or not r.get('landing_url'): self.status['skipped']+=1;continue
            self.status['done']+=1
            try:
                remaining=budget-downloaded
                if remaining<=0:break
                self.guard(min(MAX_IMAGE,remaining))
                url=f'https://open-images-dataset.s3.amazonaws.com/{split}/{id}.jpg'
                with urllib.request.urlopen(url,timeout=20) as response:
                    if response.geturl()!=url:raise ValueError('Unexpected download redirect')
                    raw=response.read(min(MAX_IMAGE,remaining)+1)
                downloaded+=len(raw)
                if len(raw)>min(MAX_IMAGE,remaining):raise ValueError('Download exceeded per-image or remaining budget')
                boxes=[{'label':label(b['label']),'box':box(b['box'])} for b in r['boxes']]
                if not boxes:raise ValueError('No selected boxes')
                meta={k:r.get(k) for k in ('id','source_url','landing_url','author','license','original_md5','original_bytes','rotation')};meta['download_url']=url
                if task in ('classifier','scene'):
                    for b in boxes[:20]:
                        result=self.add(ds,raw,b['label'],s,s,reviewed=False,meta=meta,crop=b['box']);self.status['skipped' if result.get('duplicate') else 'added']+=1
                else:
                    result=self.add(ds,raw,boxes[0]['label'],s,s,boxes,False,meta);self.status['skipped' if result.get('duplicate') else 'added']+=1
            except Exception as e:
                self.status['skipped']+=1
                if len(errors)<12:errors.append(str(e)[:200])
                if 'storage limit' in str(e):raise
        self.save_form(ds,'download',{'plan':str(p.resolve()),'limit':limit,'budget':budget//MIB})
        return {'downloaded_bytes':downloaded,'errors':errors}
    def train(self,d):
        ds=d.get('dataset')
        with self.connect() as c:
            data=dict(self.dataset(c,ds))
            if data['task'] not in ('classifier','scene'):raise ValueError('On-device training supports classifier/scene datasets only. Export detector data for PC training.')
            meta=[dict(r) for r in c.execute('SELECT id,label,split,sha FROM samples WHERE dataset=? AND reviewed=1 ORDER BY id',(ds,))]
            if len(meta)>MAX_TRAIN:raise ValueError('Limit local training to 1500 reviewed samples.')
            classes=sorted({r['label'] for r in meta if r['split']=='train'})
            if not 2<=len(classes)<=50:raise ValueError('Need 2–50 reviewed classes, including negatives as appropriate.')
            for lab in classes:
                if sum(r['label']==lab and r['split']=='train' for r in meta)<3 or sum(r['label']==lab and r['split']=='val' for r in meta)<1:raise ValueError('Each class needs at least 3 training and 1 validation sample; more diverse examples are recommended.')
            if any(r['label'] not in classes for r in meta):raise ValueError('Validation/test contains a class absent from training.')
            feats=[]; rows=[]
            for r in meta:
                if self.stop.is_set():return {'stopped':True}
                if r['split']=='test':continue  # reserved; never used in fitting or validation
                feats.append(feature(c.execute('SELECT jpeg FROM samples WHERE id=?',(r['id'],)).fetchone()[0]));rows.append(r);self.status['done']+=1
        X=np.asarray(feats,dtype=np.float64);mask=np.array([r['split']=='train' for r in rows]); A=X[mask]; mean=A.mean(0);scale=np.maximum(A.std(0),.02); A=(A-mean)/scale
        Y=np.eye(len(classes))[[classes.index(r['label']) for r in rows if r['split']=='train']];bias=Y.mean(0);Y=Y-bias
        W=np.linalg.solve(A.T@A+2*np.eye(A.shape[1]),A.T@Y)
        payload={'labels':classes,'mean':mean.tolist(),'scale':scale.tolist(),'weights':W.tolist(),'bias':bias.tolist()}; pred=((X[~mask]-mean)/scale@W+bias).argmax(1); truth=np.array([classes.index(r['label']) for r in rows if r['split']=='val']); metrics={'validation_accuracy':float((pred==truth).mean()),'validation_count':len(truth),'train_count':int(mask.sum()),'test_reserved':sum(r['split']=='test' for r in meta),'classes':classes,'per_class':{lab:{'count':int((truth==i).sum()),'recall':float((pred[truth==i]==i).mean())} for i,lab in enumerate(classes)},'manifest_sha256':sha(dump(meta).encode()),'method':'Spatial RGB + color histogram + gradient features, ridge classifier; not deep detector training.'}
        if self.stop.is_set():return {'stopped':True}
        payload['sample_manifest']=meta
        raw=dump(payload).encode()
        with self.lock,self.connect() as c:
            self.guard(len(raw)+8192);mid=c.execute('INSERT INTO models(dataset,name,kind,payload,metadata,sha) VALUES(?,?,?,?,?,?)',(ds,'Local classifier','ridge',raw,dump(metrics),sha(raw))).lastrowid
        return {'model':mid,'metrics':metrics}
    def import_onnx(self,d):
        if d.get('authorized') is not True:raise ValueError('Confirm model rights and non-person classes.')
        ds=d.get('dataset');name=string(d.get('name'));classes=[label(x) for x in d.get('classes',[])]
        if not 2<=len(classes)<=1000 or len(set(classes))!=len(classes):raise ValueError('Provide 2–1000 unique class names in output order.')
        size=num(d.get('size'),32,512);mean=d.get('mean');std=d.get('std')
        for v in (mean,std):
            if not isinstance(v,list) or len(v)!=3 or any(type(x) not in (int,float) or not math.isfinite(x) for x in v):raise ValueError('Mean and std must each have three finite RGB values.')
        if any(not 0<=x<=1 for x in mean) or any(not .001<=x<=10 for x in std):raise ValueError('Invalid mean or std.')
        p=Path(d.get('path','')).expanduser()
        if p.suffix.lower()!='.onnx' or not p.is_file() or not 0<p.stat().st_size<=64*MIB:raise ValueError('Choose a local ONNX file under 64 MiB.')
        with self.connect() as c:
            data=self.dataset(c,ds)
            if data['task'] not in ('classifier','scene') or data['source']=='demo':raise ValueError('Select a non-demo classifier or scene project.')
            known={r[0] for r in c.execute('SELECT DISTINCT label FROM samples WHERE dataset=? AND reviewed=1',(ds,))}
            if not known.issubset(set(classes)):raise ValueError('Model labels must include all reviewed dataset classes.')
        self.guard(p.stat().st_size);raw=p.read_bytes()
        if len(raw)>64*MIB:raise ValueError('Model too large.')
        meta={'source_path':str(p.resolve()),'classes':classes,'size':size,'mean':mean,'std':std,'method':'Imported ONNX classifier; user supplies exact output order and preprocessing. Smoke test is not accuracy validation.'}
        b=io.BytesIO();Image.new('RGB',(size,size),'gray').save(b,'JPEG');onnx_scores(raw,meta,b.getvalue())
        if self.stop.is_set():return {'stopped':True}
        with self.lock,self.connect() as c:
            self.guard(len(raw)+8192);mid=c.execute('INSERT INTO models(dataset,name,kind,payload,metadata,sha) VALUES(?,?,?,?,?,?)',(ds,name,'onnx',raw,dump(meta),sha(raw))).lastrowid
        self.save_form(ds,'onnx',{'path':str(p.resolve()),'name':name,'classes':classes,'size':size,'mean':mean,'std':std})
        return {'model':mid,'smoke_test':'passed','classes':len(classes)}
    def evaluate(self,d):
        mid=num(d.get('model'),1,2**31-1);ds=num(d.get('dataset'),1,2**31-1)
        with self.connect() as c:
            m=c.execute('SELECT * FROM models WHERE id=?',(mid,)).fetchone()
            if not m:raise ValueError('Model not found')
            dataset=self.dataset(c,ds)
            model_dataset=self.dataset(c,m['dataset'])
            if (dataset['source']=='demo' or model_dataset['source']=='demo') and ds!=m['dataset']:raise ValueError('Demo evaluation must stay in its synthetic dataset.')
            # All evaluations use reserved test splits. Separate datasets may
            # share the same source imagery, so never evaluate on train/val.
            condition=" AND split='test'"
            rows=c.execute('SELECT id,label FROM samples WHERE dataset=? AND reviewed=1'+condition+' ORDER BY id',(ds,)).fetchall()
            if not rows or len(rows)>500:raise ValueError('Evaluation requires 1–500 reviewed samples.')
            classes=set(json.loads(m['metadata'])['classes']);conf={};correct=0;done=0
            for r in rows:
                if self.stop.is_set():break
                if r['label'] not in classes:continue
                pred,_=infer_model(m,c.execute('SELECT jpeg FROM samples WHERE id=?',(r['id'],)).fetchone()[0]);k=(r['label'],pred);conf[k]=conf.get(k,0)+1;correct+=pred==r['label'];done+=1;self.status['done']+=1
            if not done:raise ValueError('No matching model classes in evaluation samples.')
        return {'model':mid,'dataset':ds,'evaluated':done,'excluded':len(rows)-done,'accuracy':correct/done,'confusion':[{'actual':a,'predicted':b,'n':n} for (a,b),n in sorted(conf.items())],'note':'Snapshot evaluation; do not tune on reserved test data. Check upstream dataset overlap with model pretraining.'}
    def model_action(self,d):
        with self.lock,self.connect() as c:
            m=c.execute('SELECT id,dataset FROM models WHERE id=?',(num(d.get('model'),1,2**31-1),)).fetchone()
            if not m:raise ValueError('Model not found')
            if d.get('operation')=='activate':
                if self.dataset(c,m['dataset'])['source']=='demo':raise ValueError('Demo classifiers cannot be activated on your real library.')
                if c.execute('SELECT COUNT(*) FROM active WHERE dataset<>?',(m['dataset'],)).fetchone()[0]>=3:raise ValueError('Limit active classifiers to 3 on this device.')
                c.execute('INSERT INTO active VALUES(?,?) ON CONFLICT(dataset) DO UPDATE SET model=excluded.model',(m['dataset'],m['id']))
            elif d.get('operation')=='deactivate':c.execute('DELETE FROM active WHERE dataset=? AND model=?',(m['dataset'],m['id']))
            else:raise ValueError('Invalid model action')
            return {'ok':True}
    def predict(self,d):
        with self.lib.connect() as c:
            p=c.execute('SELECT thumb,sha FROM photos WHERE id=? AND trash_from IS NULL',(num(d.get('photo'),1,2**31-1),)).fetchone()
        if not p:raise ValueError('Active photo not found')
        if d.get('authorized') is not True:raise ValueError('Confirm non-person object/scene analysis.')
        with self.lock,self.connect() as c:
            ids=[r[0] for r in c.execute('SELECT model FROM active ORDER BY model')];out=[]
            self.guard(8192)
            for mid in ids:
                m=c.execute('SELECT * FROM models WHERE id=?',(mid,)).fetchone()
                lab,margin=infer_model(m,p['thumb'])
                c.execute('INSERT OR REPLACE INTO predictions VALUES(?,?,?,?)',(m['id'],p['sha'],lab,margin));out.append({'model':m['id'],'dataset':m['dataset'],'label':lab,'margin':margin})
            return {'results':out}
    def tagged(self,mid,lab):
        with self.connect() as c:
            hashes=[r[0] for r in c.execute('SELECT photo_sha FROM predictions WHERE model=? AND label=? ORDER BY margin DESC LIMIT 100',(mid,lab))]
        with self.lib.connect() as c:
            rows=[]
            for h in hashes:
                r=c.execute('SELECT id,filename FROM photos WHERE sha=? AND trash_from IS NULL',(h,)).fetchone()
                if r:rows.append(dict(r))
            return rows
    def export(self,d):
        ds=d.get('dataset')
        with self.connect() as c:
            data=dict(self.dataset(c,ds));rows=[dict(r) for r in c.execute('SELECT id,label,split,original_split,sha,original_sha,phash,width,height,boxes,meta,length(jpeg) bytes FROM samples WHERE dataset=? AND reviewed=1 ORDER BY id',(ds,))]
            if not rows:raise ValueError('No reviewed samples to export.')
            estimate=sum(r['bytes'] for r in rows)+2*MIB
            if shutil.disk_usage(self.db.parent).free<self.reserve+2*estimate:raise ValueError('Not enough space for export.')
            if data['task']=='detector' and any(not json.loads(r['boxes']) and r['label']!='background' for r in rows):raise ValueError('Incomplete detector annotations.')
            labels=sorted({b['label'] for r in rows for b in json.loads(r['boxes'])} if data['task']=='detector' else {r['label'] for r in rows});classes={v:i for i,v in enumerate(labels)}
            folder=self.db.parent/'training-exports';folder.mkdir(exist_ok=True,mode=0o700);path=folder/f'dataset-{ds}-{time.time_ns()}.zip';checks={};man=[];coco={s:{'images':[],'annotations':[],'categories':[{'id':i+1,'name':v} for v,i in classes.items()]} for s in SPLITS}; aid=0
            try:
                fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd)
                with zipfile.ZipFile(path,'w',zipfile.ZIP_DEFLATED) as z:
                    def put(n,b):
                        if isinstance(b,str):b=b.encode()
                        z.writestr(n,b);checks[n]=sha(b)
                    for r in rows:
                        if self.stop.is_set():raise ValueError('Export cancelled')
                        if shutil.disk_usage(folder).free<self.reserve:raise ValueError('Free-space reserve reached')
                        raw=c.execute('SELECT jpeg FROM samples WHERE id=?',(r['id'],)).fetchone()[0]
                        if sha(raw)!=r['sha']:raise ValueError('Sample checksum mismatch')
                        stem=str(r['id']);s=r['split'];name=f'images/{s}/{stem}.jpg';put(name,raw); bxs=json.loads(r['boxes']);man.append({**r,'file':name,'boxes':bxs,'meta':json.loads(r['meta'])}); self.status['done']+=1
                        if data['task']=='detector':
                            coco[s]['images'].append({'id':r['id'],'file_name':f'{stem}.jpg','width':r['width'],'height':r['height']});lines=[]
                            for b in bxs:
                                x,y,w,h=b['box'];W,H=r['width'],r['height'];idx=classes[b['label']];aid+=1
                                coco[s]['annotations'].append({'id':aid,'image_id':r['id'],'category_id':idx+1,'bbox':[x*W,y*H,w*W,h*H],'area':w*W*h*H,'iscrowd':0});lines.append(f'{idx} {x+w/2:.8f} {y+h/2:.8f} {w:.8f} {h:.8f}')
                            put(f'labels/{s}/{stem}.txt','\n'.join(lines))
                    if data['task']=='detector':
                        for s in SPLITS:put(f'annotations/{s}.json',dump(coco[s]))
                        put('data.yaml', 'path: .\ntrain: images/train\nval: images/val\ntest: images/test\nnames: '+json.dumps(labels,ensure_ascii=False)+'\n')
                    put('dataset.json',dump({'dataset':data,'catalog':CATALOG[data['source']],'classes':labels,'sample_count':len(rows),'note':'Reviewed subset, resized JPEG derivatives. Source rights retained. Evaluation-only datasets must not be used for training.'}));put('manifest.jsonl','\n'.join(dump(x) for x in man));put('splits.json',dump({s:[r['id'] for r in rows if r['split']==s] for s in SPLITS}));put('checksums.sha256','\n'.join(f'{h}  {n}' for n,h in sorted(checks.items()))+'\n')
                return {'export':str(path),'samples':len(rows),'bytes':path.stat().st_size}
            except BaseException:path.unlink(missing_ok=True);raise
    def action(self,d):
        with self.lock:return self._action(d)
    def _action(self,d):
        action=d.get('action')
        if action=='stop':self.stop.set();return {'ok':True}
        if self.status['running']:raise ValueError('Wait for the training job or stop it first.')
        if action=='create':return self.create(d)
        if action=='sample':return self.photo_sample(d)
        if action=='review':return self.review(d)
        if action=='demo':return self.start(d,self.demo)
        if action=='import':
            self.validate_import(d);return self.start(d,self.import_job)
        if action=='download':return self.start(d,self.download_job)
        if action=='train':
            self.check_ready(d.get('dataset'),'train');return self.start(d,self.train)
        if action=='export':
            self.check_ready(d.get('dataset'),'export');return self.start(d,self.export)
        if action=='model':return self.model_action(d)
        if action=='onnx':return self.start(d,self.import_onnx)
        if action=='evaluate':return self.start(d,self.evaluate)
        if action=='predict':return self.predict(d)
        if action=='delete':
            if d.get('confirm')!='DELETE TRAINING DATASET':raise ValueError('Type DELETE TRAINING DATASET.')
            with self.lock,self.connect() as c:self.dataset(c,d['dataset']);c.execute('DELETE FROM datasets WHERE id=?',(d['dataset'],))
            # VACUUM requires extra room; freelist pages can be reused. Explicit compact separately.
            return {'ok':True}
        if action=='compact':
            if shutil.disk_usage(self.db.parent).free<self.reserve+2*self.usage():raise ValueError('Insufficient space to compact safely.')
            with self.lock,self.connect() as c:c.execute('VACUUM')
            return {'ok':True}
        raise ValueError('Unknown training action')
