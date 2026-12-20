"""Independent, resumable object catalog over existing private photo previews."""
import io,json,threading,traceback,secrets
from PIL import Image
from object_models import MODELS,LABELS,Detector,model_path

# Review is per detection, not per photo. Keep the model's raw prediction intact.
REVIEW_STATES=('pending','accepted','corrected','rejected')

def detection_row(row):
    d=dict(row)
    d['box']=json.loads(d['box'])
    d['original_label']=d['label']
    d['label']=d['review_label'] or d['label']
    return d

class Objects:
    def init_objects(self):
        self.object_stop=threading.Event()
        self.object_status={'running':False,'processed':0,'total':0,'errors':0,'message':'Ready'}
        with self.write() as c:
            c.execute('''CREATE TABLE IF NOT EXISTS object_runs(photo_id INTEGER NOT NULL REFERENCES photos(id) ON DELETE CASCADE,model TEXT NOT NULL,threshold INTEGER NOT NULL,updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,PRIMARY KEY(photo_id,model))''')
            c.execute('''CREATE TABLE IF NOT EXISTS object_detections(id INTEGER PRIMARY KEY,photo_id INTEGER NOT NULL,model TEXT NOT NULL,label TEXT NOT NULL,score REAL NOT NULL,box TEXT NOT NULL,FOREIGN KEY(photo_id,model) REFERENCES object_runs(photo_id,model) ON DELETE CASCADE)''')
            c.execute('CREATE INDEX IF NOT EXISTS object_lookup ON object_detections(model,label,photo_id)')
            c.execute('CREATE INDEX IF NOT EXISTS object_photo ON object_detections(photo_id,model)')
            columns={r['name'] for r in c.execute('PRAGMA table_info(object_detections)')}
            for name,definition in (
                ('review_status',"TEXT NOT NULL DEFAULT 'pending' CHECK(review_status IN ('pending','accepted','corrected','rejected'))"),
                ('review_label','TEXT'),('reviewed_at','TEXT'),('review_token','TEXT')):
                if name not in columns:
                    c.execute(f'ALTER TABLE object_detections ADD COLUMN {name} {definition}')
            c.execute("UPDATE object_detections SET review_token=lower(hex(randomblob(16))) WHERE review_token IS NULL")
            # IDs may be reused after a rescan. Tokens protect against stale tabs and concurrent edits.
            c.execute("""CREATE TRIGGER IF NOT EXISTS object_review_token AFTER INSERT ON object_detections
                WHEN NEW.review_token IS NULL BEGIN
                UPDATE object_detections SET review_token=lower(hex(randomblob(16))) WHERE id=NEW.id;
                END""")
            c.execute('CREATE INDEX IF NOT EXISTS object_review_queue ON object_detections(model,review_status,id)')
            c.execute('CREATE INDEX IF NOT EXISTS object_effective_lookup ON object_detections(model,COALESCE(review_label,label),photo_id) WHERE review_status != \'rejected\'')
    def object_review_counts(self,c,model):
        counts={status:0 for status in REVIEW_STATES}
        for r in c.execute("SELECT d.review_status,COUNT(*) n FROM object_detections d JOIN photos p ON p.id=d.photo_id WHERE p.trash_from IS NULL AND d.model=? GROUP BY d.review_status",(model,)):
            counts[r['review_status']]=r['n']
        counts['reviewed']=sum(counts[x] for x in REVIEW_STATES if x!='pending')
        return counts
    def object_review_list(self,model,state='pending',offset=0):
        if model not in MODELS or state not in (*REVIEW_STATES,'reviewed','all') or type(offset)!=int or offset<0:
            raise ValueError('Invalid object review filter')
        with self.connect() as c:
            c.execute('BEGIN')
            counts=self.object_review_counts(c,model)
            base=" FROM object_detections d JOIN photos p ON p.id=d.photo_id WHERE p.trash_from IS NULL AND d.model=?"
            args=[model]
            if state=='reviewed': base+=" AND d.review_status!='pending'"
            elif state!='all': base+=' AND d.review_status=?';args.append(state)
            total=sum(counts[x] for x in REVIEW_STATES) if state=='all' else counts[state]
            rows=[detection_row(r) for r in c.execute('SELECT d.*,p.filename'+base+' ORDER BY d.id DESC LIMIT 50 OFFSET ?',(*args,offset))]
        return {'counts':counts,'total':total,'rows':rows,'labels':LABELS,'models':self.object_models(),'running':self.object_status['running']}
    def object_review_action(self,d):
        did=d.get('id');token=d.get('token');action=d.get('action');label=d.get('label')
        if type(did)!=int or did<=0 or not isinstance(token,str) or len(token)!=32 or action not in ('accept','correct','reject','reopen'):
            raise ValueError('Invalid object review action')
        if action=='correct' and label not in LABELS: raise ValueError('Choose a supported COCO object label')
        with self.lock, self.write() as c:
            if self.object_status['running']: raise ValueError('Stop the object scan before reviewing detections')
            row=c.execute('SELECT d.* FROM object_detections d JOIN photos p ON p.id=d.photo_id WHERE d.id=? AND p.trash_from IS NULL',(did,)).fetchone()
            if not row or row['review_token']!=token:
                raise ValueError('Detection changed or was removed. Refresh the review list.')
            status={'accept':'accepted','correct':'corrected','reject':'rejected','reopen':'pending'}[action]
            # Accept keeps a prior manual correction; reopen restores the original model label.
            corrected=label if action=='correct' else row['review_label'] if action in ('accept','reject') else None
            if action=='accept' and corrected is not None: status='corrected'
            if action=='correct' and corrected==row['label']: status='accepted';corrected=None
            c.execute("UPDATE object_detections SET review_status=?,review_label=?,reviewed_at=CASE WHEN ?='pending' THEN NULL ELSE CURRENT_TIMESTAMP END,review_token=? WHERE id=?",(status,corrected,status,secrets.token_hex(16),did))
            result=detection_row(c.execute('SELECT * FROM object_detections WHERE id=?',(did,)).fetchone())
            counts=self.object_review_counts(c,row['model'])
        return {'ok':True,'detection':result,'counts':counts}

    def object_models(self):
        return [{'key':key,'name':m['name'],'bytes':m['size'],'present':model_path(key).is_file() and model_path(key).stat().st_size==m['size']} for key,m in MODELS.items()]
    def object_catalog(self,model,label='',offset=0):
        if model not in MODELS or label not in ('','__none__',*LABELS): raise ValueError('Invalid object filter')
        with self.connect() as c:
            active=' JOIN photos p ON p.id=r.photo_id AND p.trash_from IS NULL '
            scanned=c.execute('SELECT COUNT(*) FROM object_runs r'+active+'WHERE r.model=?',(model,)).fetchone()[0]
            total=c.execute('SELECT COUNT(*) FROM photos WHERE trash_from IS NULL').fetchone()[0]
            tags=[dict(r) for r in c.execute("SELECT COALESCE(d.review_label,d.label) label,COUNT(DISTINCT d.photo_id) photos FROM object_detections d JOIN photos p ON p.id=d.photo_id WHERE d.model=? AND p.trash_from IS NULL AND d.review_status!='rejected' GROUP BY COALESCE(d.review_label,d.label) ORDER BY photos DESC,label",(model,))]
            review_counts=self.object_review_counts(c,model)
            cond=''; params=[model]
            if label=='__none__': cond=" AND NOT EXISTS(SELECT 1 FROM object_detections d WHERE d.photo_id=p.id AND d.model=r.model AND d.review_status!='rejected')"
            elif label: cond=" AND EXISTS(SELECT 1 FROM object_detections d WHERE d.photo_id=p.id AND d.model=r.model AND d.review_status!='rejected' AND COALESCE(d.review_label,d.label)=?)"; params.append(label)
            base=' FROM object_runs r'+active+'WHERE r.model=?'+cond
            count=c.execute('SELECT COUNT(*)'+base,params).fetchone()[0]
            rows=[dict(r) for r in c.execute('SELECT p.id,p.filename,r.threshold'+base+' ORDER BY p.id DESC LIMIT 100 OFFSET ?',(*params,offset))]
            # Return only the selected model/category's stored regions, in one bounded query.
            by_id={r['id']:r for r in rows}
            for r in rows: r['detections']=[]
            if by_id and label!='__none__':
                marks=','.join('?' for _ in by_id)
                sql=f"SELECT * FROM object_detections WHERE model=? AND photo_id IN ({marks}) AND review_status!='rejected'"
                args=[model,*by_id]
                if label: sql+=' AND COALESCE(review_label,label)=?'; args.append(label)
                for r in c.execute(sql+' ORDER BY score DESC,id',args):
                    by_id[r['photo_id']]['detections'].append(detection_row(r))
        return {'models':self.object_models(),'status':dict(self.object_status),'scanned':scanned,'total':total,'count':count,'tags':tags,'rows':rows,'review_counts':review_counts}
    def object_detail(self,pid):
        with self.connect() as c:
            if not c.execute('SELECT 1 FROM photos WHERE id=? AND trash_from IS NULL',(pid,)).fetchone(): raise ValueError('Active photo not found')
            runs=[dict(r) for r in c.execute('SELECT model,threshold,updated_at FROM object_runs WHERE photo_id=? ORDER BY model',(pid,))]
            for r in runs:
                r['detections']=[detection_row(d) for d in c.execute('SELECT * FROM object_detections WHERE photo_id=? AND model=? ORDER BY score DESC',(pid,r['model']))]
        return {'runs':runs,'models':self.object_models(),'status':dict(self.object_status),'labels':LABELS}
    def start_objects(self,d):
        model=d.get('model'); threshold=d.get('threshold',35); pid=d.get('photo_id'); force=d.get('force',False)
        if model not in MODELS or type(threshold)!=int or not 10<=threshold<=90 or type(force)!=bool or (pid is not None and (type(pid)!=int or pid<=0)): raise ValueError('Invalid object scan options')
        if not model_path(model).is_file(): raise ValueError('Install model in Termux: python object_models.py install '+model)
        with self.lock:
            if self.status['running'] or self.object_status['running'] or self.training.status['running']: raise ValueError('Stop the active scan or training job before starting object recognition')
            with self.connect() as c:
                condition='p.trash_from IS NULL'; params=[]
                if pid is not None: condition+=' AND p.id=?'; params.append(pid)
                if not force and pid is None: condition+=' AND NOT EXISTS(SELECT 1 FROM object_runs r WHERE r.photo_id=p.id AND r.model=? AND r.threshold=?)'; params.extend([model,threshold])
                ids=[(r['id'],r['sha']) for r in c.execute('SELECT p.id,p.sha FROM photos p WHERE '+condition+' ORDER BY p.id',params)]
            if pid is not None and not ids: raise ValueError('Active photo not found')
            self.object_stop.clear(); self.object_status={'running':True,'processed':0,'total':len(ids),'errors':0,'message':'Loading '+MODELS[model]['name']}
        threading.Thread(target=self.run_objects,args=(model,threshold,ids),daemon=True).start()
        return {'ok':True,'total':len(ids)}
    def stop_objects(self):
        self.object_stop.set(); return {'ok':True}
    def run_objects(self,model,threshold,ids):
        try:
            if not ids: self.object_status['message']='Nothing to scan'; return
            detector=Detector(model)
            for pid,sha in ids:
                if self.object_stop.is_set(): break
                try:
                    with self.connect() as c:
                        row=c.execute('SELECT thumb FROM photos WHERE id=? AND sha=? AND trash_from IS NULL',(pid,sha)).fetchone()
                    if not row: continue
                    with Image.open(io.BytesIO(row[0])) as image: detections=detector.detect(image,threshold/100)
                    with self.write() as c:
                        if not c.execute('SELECT 1 FROM photos WHERE id=? AND sha=? AND trash_from IS NULL',(pid,sha)).fetchone(): continue
                        c.execute('DELETE FROM object_runs WHERE photo_id=? AND model=?',(pid,model))
                        c.execute('INSERT INTO object_runs(photo_id,model,threshold) VALUES(?,?,?)',(pid,model,threshold))
                        c.executemany('INSERT INTO object_detections(photo_id,model,label,score,box) VALUES(?,?,?,?,?)',[(pid,model,r['label'],r['score'],json.dumps(r['box'])) for r in detections])
                except Exception as e:
                    self.diagnostics.event(40,'objects','Photo inference failed',e); print(f'Object scan photo {pid}: {e}',flush=True); self.object_status['errors']+=1
                finally: self.object_status['processed']+=1
            self.object_status['message']='Object scan stopped' if self.object_stop.is_set() else 'Object scan finished'
        except Exception as e:
            self.diagnostics.event(40,'objects','Object scan failed',e); traceback.print_exc(); self.object_status['message']='Object scan failed: '+str(e)[:300]
        finally:
            with self.lock: self.object_status['running']=False
