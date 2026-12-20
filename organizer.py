#!/usr/bin/env python3
"""Private, local photo library for consenting participants. Optional user-authorized non-person image provenance."""
import logging
from diagnostics import Diagnostics, safe_route, validation_reason
from scan_failures import ScanFailures, ImportFailure, classify_failure, file_fingerprint, signature
from resources import ResourceMonitor
from media_repair import MediaRepair, ffmpeg_image, decoder_info
import argparse, getpass, hashlib, io, json, os, shutil, sqlite3, sys, tempfile, threading, time, traceback
from admin_auth import AdminAuth, SESSION_SECONDS, database_lock
from file_manager import FileManager, TRASH
from cleanup import CleanupManager, clearly_corrupt
from provenance import Provenance
import source_metadata
from objects import Objects
from training import TrainingCenter
from model_registry import inventory
from pathlib import Path
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs
from http.cookies import SimpleCookie
import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError
Image.MAX_IMAGE_PIXELS = 40_000_000
EXT = {'.jpg','.jpeg','.png','.webp','.bmp','.tif','.tiff','.gif','.avif','.heic','.heif'}
STATIC = Path(__file__).resolve().parent / 'static'
GROUP_MIN=50
GROUP_MAX=90
GROUP_DEFAULT=62
RESEARCH_STATES=('unsearched','searched','probable_source','confirmed_source','no_match')
SOURCE_PROVIDERS=('','Google Lens','TinEye','Bing','Yandex','Other')
SCHEMA = '''PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS photos(id INTEGER PRIMARY KEY, sha TEXT UNIQUE NOT NULL, filename TEXT NOT NULL, thumb BLOB NOT NULL, state TEXT NOT NULL DEFAULT 'pending', error TEXT);
CREATE TABLE IF NOT EXISTS people(id INTEGER PRIMARY KEY, name TEXT NOT NULL DEFAULT '', hidden INTEGER NOT NULL DEFAULT 0, cover INTEGER);
CREATE TABLE IF NOT EXISTS faces(id INTEGER PRIMARY KEY, photo_id INTEGER NOT NULL REFERENCES photos(id) ON DELETE CASCADE, person_id INTEGER REFERENCES people(id) ON DELETE SET NULL, thumb BLOB NOT NULL, embedding BLOB NOT NULL, box TEXT NOT NULL, excluded INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS faces_person ON faces(person_id);
CREATE INDEX IF NOT EXISTS faces_photo ON faces(photo_id);
CREATE TABLE IF NOT EXISTS rejected(a INTEGER NOT NULL,b INTEGER NOT NULL, PRIMARY KEY(a,b));
CREATE TABLE IF NOT EXISTS photo_reviews(photo_id INTEGER PRIMARY KEY REFERENCES photos(id) ON DELETE CASCADE, reviewed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS config(key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS photo_sources(id INTEGER PRIMARY KEY, photo_id INTEGER NOT NULL REFERENCES photos(id) ON DELETE CASCADE, url TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', UNIQUE(photo_id,url));
CREATE TABLE IF NOT EXISTS photo_research(photo_id INTEGER PRIMARY KEY REFERENCES photos(id) ON DELETE CASCADE, status TEXT NOT NULL CHECK(status IN ('unsearched','searched','probable_source','confirmed_source','no_match')), updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
'''

def jpg(im, size):
    im = im.copy(); im.thumbnail(size, Image.Resampling.LANCZOS)
    out=io.BytesIO(); im.convert('RGB').save(out,'JPEG',quality=85); return out.getvalue()

def unit(v):
    a=np.asarray(v,dtype=np.float32).reshape(-1); n=float(np.linalg.norm(a))
    if not n or not np.isfinite(n): raise ValueError('Invalid face feature')
    return a/n

def vec(b): return np.frombuffer(b, dtype=np.float32)

class Engine:
    def __init__(self, detector, recognizer):
        import cv2
        self.cv2=cv2
        self.det=cv2.FaceDetectorYN_create(str(detector),'',(320,320),0.85,0.3,5000)
        self.rec=cv2.FaceRecognizerSF_create(str(recognizer),'')
    def extract(self, image):
        cv=self.cv2; a=np.asarray(image)[:,:,::-1].copy(); h,w=a.shape[:2]
        self.det.setInputSize((w,h)); _,found=self.det.detect(a)
        if found is None: return []
        results=[]
        for f in found:
            x,y,bw,bh=map(float,f[:4])
            if min(bw,bh)<35: continue
            aligned=self.rec.alignCrop(a,f); emb=unit(self.rec.feature(aligned))
            pad=max(bw,bh)*.22
            box=(max(0,int(x-pad)),max(0,int(y-pad)),min(w,int(x+bw+pad)),min(h,int(y+bh+pad)))
            if box[2]<=box[0] or box[3]<=box[1]: continue
            results.append((jpg(image.crop(box),(240,240)),emb,[round(x/w,5),round(y/h,5),round(bw/w,5),round(bh/h,5)]))
        return results

class ClosingConnection(sqlite3.Connection):
    def __exit__(self, *args):
        try: return super().__exit__(*args)
        finally: self.close()

class DatabaseBusy(RuntimeError):
    """A local write could not acquire the database within the configured wait."""

def is_database_busy(exc):
    code=getattr(exc,'sqlite_errorcode',None)
    if isinstance(code,int): return (code & 255) in (sqlite3.SQLITE_BUSY,sqlite3.SQLITE_LOCKED)
    return 'locked' in str(exc).lower() or 'busy' in str(exc).lower()

class Library(FileManager, CleanupManager, Provenance, Objects, ScanFailures, MediaRepair):
    busy_timeout_ms=30_000
    writer_wait_seconds=45

    def __init__(self, db, folder, engine, threshold=.62):
        self.db=Path(db); self.diagnostics=Diagnostics(self.db); self.folder=Path(folder).resolve(); self.engine=engine; self.resources=ResourceMonitor(self.db,self.folder)
        self.db.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
        self.lock=threading.Lock(); self.write_lock=threading.Lock(); self.scan_stop=threading.Event(); self.status={'running':False,'processed':0,'added':0,'duplicates':0,'skipped':0,'errors':0,'message':'Ready'}
        with self.connect() as c:
            # This app expects a private local filesystem (Termux $HOME), not shared/FUSE storage.
            mode=c.execute('PRAGMA journal_mode=WAL').fetchone()[0]
            if mode.lower()!='wal': raise ValueError('SQLite WAL unavailable. Keep the database in private Termux home storage.')
            c.executescript(SCHEMA)
            # Add optional source metadata without replacing existing source IDs or notes.
            columns={r['name'] for r in c.execute('PRAGMA table_info(photo_sources)')}
            for column in ('title','provider','credit','caption','metadata'):
                if column not in columns:
                    c.execute(f"ALTER TABLE photo_sources ADD COLUMN {column} TEXT NOT NULL DEFAULT ''")
            saved=c.execute('SELECT value FROM config WHERE key="folder"').fetchone()
            if saved and saved[0]!=str(self.folder): raise ValueError('This database belongs to another folder. Choose a different --db.')
            c.execute('INSERT OR IGNORE INTO config VALUES(?,?)',('folder',str(self.folder)))
            initial=round(threshold*100)
            if not GROUP_MIN<=initial<=GROUP_MAX: raise ValueError('Invalid initial grouping threshold')
            c.execute('INSERT OR IGNORE INTO config VALUES(?,?)',('group_threshold',str(initial)))
        self.init_files()
        self.init_cleanup()
        self.init_scan_failures()
        self.init_repairs()
        self.init_provenance()
        self.init_objects()
        self.training=TrainingCenter(self)
        os.chmod(self.db,0o600)
    def connect(self):
        c=sqlite3.connect(self.db,timeout=self.busy_timeout_ms/1000,factory=ClosingConnection); c.row_factory=sqlite3.Row
        try:
            c.execute('PRAGMA foreign_keys=ON')
            c.execute(f'PRAGMA busy_timeout={int(self.busy_timeout_ms)}')
            return c
        except BaseException:
            c.close(); raise
    @contextmanager
    def write(self):
        # One in-process writer; decode images and run inference before entering this block.
        if not self.write_lock.acquire(timeout=self.writer_wait_seconds):
            raise DatabaseBusy('Another database write is still running. Retry after it finishes.')
        try:
            try:
                with self.connect() as c:
                    c.execute('BEGIN IMMEDIATE')
                    yield c
            except sqlite3.OperationalError as exc:
                if is_database_busy(exc):
                    raise DatabaseBusy('Database is busy. No changes from this transaction were saved. Retry after the current operation finishes.') from exc
                raise
        finally:
            self.write_lock.release()
    def reset_library(self, d):
        """Snapshot the complete database, then clear the catalog, never the files."""
        if d.get('confirm') != 'RESET DATABASE':
            raise ValueError('Type RESET DATABASE to confirm the library reset.')
        # Scan and original-file operations share this lock. A web search must
        # also finish before photo IDs can be removed or reused.
        with self.lock:
            if self.status['running'] or self.object_status['running']:
                raise ValueError('Stop the scan and wait for it to finish before resetting.')
            if self.training.status['running']:
                raise ValueError('Stop the training job and wait for it to finish before resetting.')
            if not self.provenance_lock.acquire(blocking=False):
                raise ValueError('An image source search is running. Try again after it finishes.')
            try:
                with self.write() as c:
                    if c.execute('SELECT 1 FROM repair_journal LIMIT 1').fetchone() or c.execute('SELECT 1 FROM file_journal LIMIT 1').fetchone() or c.execute("SELECT 1 FROM cleanup_files WHERE state IN ('moving','restoring','purging') LIMIT 1").fetchone():
                        raise ValueError('Interrupted file operation needs review. Resolve it before resetting.')
                    if c.execute('SELECT 1 FROM photos WHERE trash_from IS NOT NULL LIMIT 1').fetchone() or c.execute("SELECT 1 FROM cleanup_files WHERE state='trash' LIMIT 1").fetchone():
                        raise ValueError('Restore or otherwise resolve both Photos Trash and Cleanup Trash before resetting. No trash records were changed.')
                    size=c.execute('PRAGMA page_count').fetchone()[0]*c.execute('PRAGMA page_size').fetchone()[0]
                    # Conservative allowance for a complete backup and reset WAL.
                    if shutil.disk_usage(self.db.parent).free < 2*size+16*1024*1024:
                        raise ValueError('Not enough free space for a database backup and reset. Free storage first; no records were changed.')
                    # The current BEGIN IMMEDIATE freezes other writers. A separate
                    # reader can take a consistent snapshot of the committed DB in WAL.
                    fd, backup_name=tempfile.mkstemp(prefix=self.db.name+'.before-reset-'+time.strftime('%Y%m%d-%H%M%S')+'-', suffix='.sqlite3', dir=self.db.parent)
                    os.close(fd)
                    backup=Path(backup_name)
                    try:
                        with self.connect() as source:
                            target=sqlite3.connect(backup)
                            try:
                                source.backup(target)
                                if target.execute('PRAGMA quick_check').fetchall()!=[('ok',)]:
                                    raise ValueError('Database backup failed its integrity check.')
                            finally:
                                target.close()
                        with backup.open('rb') as f: os.fsync(f.fileno())
                    except BaseException:
                        backup.unlink(missing_ok=True)
                        raise
                    removed={key:c.execute('SELECT COUNT(*) FROM '+table).fetchone()[0] for key,table in (('photos','photos'),('groups','people'),('faces','faces'),('sources','photo_sources'),('cleanup','cleanup_files'))}
                    # Photo foreign keys cascade to face features, saved sources,
                    # research statuses, and cached source search runs/results.
                    c.execute('DELETE FROM scan_failures')
                    c.execute('DELETE FROM cleanup_files')
                    c.execute('DELETE FROM rejected')
                    c.execute('DELETE FROM photos')
                    c.execute('DELETE FROM people')
                    c.execute("UPDATE config SET value='0' WHERE key='auto_trash_corrupt'")
                self.scan_stop.clear()
                self.status={'running':False,'processed':0,'added':0,'duplicates':0,'skipped':0,'errors':0,'message':'Database reset. Scan photos to rebuild the library.'}
                return {'ok':True,'backup':str(backup.resolve()),'removed':removed}
            finally:
                self.provenance_lock.release()

    def grouping_settings(self,c):
        threshold=int(c.execute('SELECT value FROM config WHERE key=?',('group_threshold',)).fetchone()[0])
        if not GROUP_MIN<=threshold<=GROUP_MAX: raise ValueError('Invalid saved grouping threshold')
        return {'threshold':threshold,'min':GROUP_MIN,'max':GROUP_MAX,'default':GROUP_DEFAULT}
    def set_grouping(self,d):
        if not isinstance(d,dict): raise ValueError('Invalid settings')
        value=d.get('threshold')
        if type(value) is not int or not GROUP_MIN<=value<=GROUP_MAX:
            raise ValueError(f'Grouping threshold must be an integer from {GROUP_MIN} to {GROUP_MAX}')
        with self.write() as c:
            c.execute('UPDATE config SET value=? WHERE key=?',(str(value),'group_threshold'))
            return self.grouping_settings(c)
    def groups(self,c):
        return [dict(r) for r in c.execute('''SELECT p.id,p.name,p.hidden,COUNT(f.id) count,COUNT(DISTINCT f.photo_id) photos,
        COALESCE((SELECT id FROM faces WHERE id=p.cover AND person_id=p.id AND photo_id IN (SELECT id FROM photos WHERE trash_from IS NULL)),MIN(f.id)) cover
        FROM people p JOIN faces f ON p.id=f.person_id JOIN photos ph ON ph.id=f.photo_id WHERE ph.trash_from IS NULL GROUP BY p.id ORDER BY p.hidden, count DESC,p.id''')]
    def add_face(self,c,photo_id,thumb,embedding,box,threshold=None):
        # Only anonymous, visible groups are eligible for automatic clustering.
        # No automatic naming or remote identity lookup. Compare up to 5 exemplars.
        if threshold is None: threshold=self.grouping_settings(c)['threshold']/100
        embedding=unit(embedding); best=None; best_score=-1.; runner=-1.
        for p in c.execute('SELECT id FROM people WHERE name="" AND hidden=0').fetchall():
            pid=p['id']
            if c.execute('SELECT 1 FROM faces WHERE person_id=? AND photo_id=?',(pid,photo_id)).fetchone(): continue
            refs=c.execute('SELECT embedding FROM faces WHERE person_id=? AND photo_id IN (SELECT id FROM photos WHERE trash_from IS NULL) ORDER BY id DESC LIMIT 5',(pid,)).fetchall()
            if not refs: continue
            scores=[float(embedding@vec(r['embedding'])) for r in refs if vec(r['embedding']).shape==embedding.shape]
            if not scores: continue
            score=min(scores) # conservative; all sampled examples must agree
            if score>best_score: runner=best_score; best_score=score; best=pid
            elif score>runner: runner=score
        if best is None or best_score<threshold or best_score-runner<.06:
            best=c.execute('INSERT INTO people DEFAULT VALUES').lastrowid
        return c.execute('INSERT INTO faces(photo_id,person_id,thumb,embedding,box) VALUES(?,?,?,?,?)',(photo_id,best,thumb,embedding.astype(np.float32).tobytes(),json.dumps(box))).lastrowid
    def import_photo(self,path,allow_auto_trash=True):
        # No source copies or file modifications. Only thumbnails and local features.
        if path.is_symlink() or not path.resolve().is_relative_to(self.folder) or TRASH in path.relative_to(self.folder).parts: raise ValueError('Outside selected folder')
        if not path.is_file(): raise ImportFailure('missing','Original missing or not a regular file')
        if path.stat().st_size>80_000_000: raise ImportFailure('oversized','Image exceeds 80 MB limit',cacheable=True)
        with path.open('rb') as f: data=f.read(80_000_001)
        if len(data)>80_000_000: raise ImportFailure('oversized','Image exceeds 80 MB limit',cacheable=True)
        sha=hashlib.sha256(data).hexdigest(); relative=str(path.relative_to(self.folder))
        with self.connect() as c:
            indexed=c.execute('SELECT sha FROM photos WHERE filename=?',(relative,)).fetchone()
            duplicate=c.execute('SELECT id,filename,trash_from FROM photos WHERE sha=?',(sha,)).fetchone()
        if indexed and indexed['sha']!=sha: raise ImportFailure('changed','Indexed path content changed; review manually')
        if duplicate:
            if duplicate['filename']!=relative and duplicate['trash_from'] is None:
                self.record_cleanup(relative,sha,len(data),'duplicate','Exact SHA-256 copy',duplicate['id'])
            return False
        try:
            with Image.open(io.BytesIO(data)) as check:
                if check.width*check.height>80_000_000: raise ImportFailure('oversized','Image exceeds 80 million pixels',cacheable=True)
                check.verify()
            with Image.open(io.BytesIO(data)) as src:
                src=ImageOps.exif_transpose(src).convert('RGB'); src.thumbnail((1600,1600),Image.Resampling.LANCZOS)
        except Image.DecompressionBombError: raise
        except (OSError, SyntaxError, UnidentifiedImageError) as exc:
            if signature(data) in ('AVIF','HEIF'):
                try:
                    src=ffmpeg_image(data); src.thumbnail((1600,1600),Image.Resampling.LANCZOS)
                except ValueError as fallback:
                    if isinstance(fallback,ImportFailure): raise
                    src=None
            else: src=None
            if src is None:
                kind='corrupt' if clearly_corrupt(data,exc) else 'unreadable'
                detected=signature(data)
                failure_kind=kind
                reason=str(exc)
                if kind=='unreadable':
                    if detected=='empty': failure_kind='empty'; reason='File contains zero bytes'
                    elif detected in ('HTML','JSON','PDF','ZIP','video container'): failure_kind='nonimage'; reason=detected+' content, not a decodable image'
                    elif 'unsupported' in reason.lower() or (isinstance(exc,UnidentifiedImageError) and detected in ('HEIF','AVIF')):
                        failure_kind='unsupported'; reason=detected+' format not decoded by installed Pillow'
                    else: reason=detected+' signature; '+reason
                item=self.record_cleanup(relative,sha,len(data),kind,reason)
                if item and kind=='corrupt' and allow_auto_trash and self.cleanup_enabled():
                    with self.lock:
                        if not self.cleanup_pending(): self.cleanup_one(item,'trash',automatic=True)
                # Corrupt images remain eligible for the existing opt-in cleanup workflow.
                raise ImportFailure(failure_kind,reason,cacheable=kind=='unreadable') from exc
        try:
            photo_thumb=jpg(src,(800,800)); found=self.engine.extract(src)
        except Exception as exc:
            raise ImportFailure('processing','Preview or recognition processing failed: '+type(exc).__name__) from exc
        with self.write() as c:
            cur=c.execute('INSERT OR IGNORE INTO photos(sha,filename,thumb,state) VALUES(?,?,?,?)',(sha,str(path.relative_to(self.folder)),photo_thumb,'done'))
            if not cur.rowcount: return False
            c.execute("DELETE FROM cleanup_files WHERE path=? AND state='active'",(relative,))
            threshold=self.grouping_settings(c)['threshold']/100
            for face in found: self.add_face(c,cur.lastrowid,*face,threshold=threshold)
        return True
    def start_scan(self):
        with self.lock:
            if self.status['running'] or self.object_status['running'] or self.training.status['running']: raise ValueError('Stop active photo, object or training job before scanning.')
            self.recover_files()
            self.guard_cleanup()
            with self.connect() as c:
                if c.execute('SELECT 1 FROM file_journal').fetchone(): raise ValueError('Interrupted file operation needs review before scanning')
            if self.engine is None: raise ValueError('Face engine not configured')
            self.scan_stop.clear()
            self.status={'running':True,'processed':0,'added':0,'duplicates':0,'skipped':0,'errors':0,'message':'Scanning selected folder'}
        threading.Thread(target=self.scan,daemon=True).start()
    def stop_scan(self):
        with self.lock:
            if self.status['running']:
                self.scan_stop.set()
                self.status['message']='Stopping after current image'
        return {'ok':True}
    def scan(self):
        try:
            cached=self.cached_failures()
            for root,dirs,files in os.walk(self.folder,followlinks=False):
                dirs[:]=[d for d in dirs if d!=TRASH and not (Path(root)/d).is_symlink()]
                if self.scan_stop.is_set(): break
                for name in files:
                    if self.scan_stop.is_set(): break
                    p=Path(root)/name
                    if name.startswith('.pending-') or p.suffix.lower() not in EXT or p.is_symlink(): continue
                    before=file_fingerprint(p)
                    relative=str(p.relative_to(self.folder))
                    if before and cached.get(relative)==before:
                        with self.lock:
                            self.status['processed']+=1; self.status['skipped']+=1
                        continue
                    try:
                        added=self.import_photo(p); self.resolve_failure(p); key='added' if added else 'duplicates'
                    except DatabaseBusy as e:
                        self.diagnostics.event(logging.WARNING,'scan','Database busy',e)
                        # Do not silently count a temporarily blocked write as a corrupt image.
                        with self.lock: self.status['message']=f'Scan stopped: {e} Rescan to continue.'
                        return
                    except sqlite3.Error:
                        raise
                    except Exception as e:
                        self.record_failure(p,e,before); key='errors'
                    with self.lock:
                        self.status['processed']+=1; self.status[key]+=1
                    if self.cleanup_pending():
                        with self.lock: self.status['message']='Scan stopped: interrupted cleanup needs review'
                        return
            with self.lock: self.status['message']='Scan stopped by administrator; rescan to continue' if self.scan_stop.is_set() else 'Scan finished'
        except Exception as e:
            self.diagnostics.event(logging.ERROR,'scan','Scan failed',e)
            with self.lock: self.status['message']=f'Scan stopped: {e}'
        finally:
            with self.lock:
                self.status['running']=False
                counts=dict(self.status)
            self.diagnostics.event(logging.INFO,'scan',f"Scan summary: {counts['processed']} checked, {counts['added']} added, {counts['duplicates']} duplicates, {counts['skipped']} cached failures skipped, {counts['errors']} new failure attempts")
    def overview(self):
        with self.connect() as c:
            return {'groups':self.groups(c),'photos':c.execute('SELECT COUNT(*) FROM photos WHERE trash_from IS NULL').fetchone()[0],'faces':c.execute('SELECT COUNT(*) FROM faces WHERE photo_id IN (SELECT id FROM photos WHERE trash_from IS NULL)').fetchone()[0],'ungrouped':c.execute('SELECT COUNT(*) FROM faces WHERE person_id IS NULL AND photo_id IN (SELECT id FROM photos WHERE trash_from IS NULL)').fetchone()[0],'folder':str(self.folder),'status':dict(self.status),'grouping':self.grouping_settings(c),'failed_imports':c.execute('SELECT COUNT(*) FROM scan_failures').fetchone()[0]}
    def group_detail(self,pid):
        with self.connect() as c:
            if pid==0: p={'id':0,'name':'Ungrouped','hidden':0}; cond='f.person_id IS NULL'; args=()
            else:
                r=c.execute('SELECT * FROM people WHERE id=?',(pid,)).fetchone()
                if r is None: raise ValueError('Group not found')
                p=dict(r); cond='f.person_id=?'; args=(pid,)
            rows=c.execute(f'SELECT f.id,f.photo_id,f.box,p.filename FROM faces f JOIN photos p ON p.id=f.photo_id WHERE {cond} AND p.trash_from IS NULL ORDER BY f.id DESC',args)
            return {'person':p,'faces':[dict(r) for r in rows]}
    def photos(self,offset):
        with self.connect() as c:
            return [dict(r) for r in c.execute('SELECT p.id,p.filename,COUNT(f.id) faces FROM photos p LEFT JOIN faces f ON p.id=f.photo_id WHERE p.trash_from IS NULL GROUP BY p.id ORDER BY p.id DESC LIMIT 100 OFFSET ?',(offset,))]
    def photo_review_list(self, reviewed, offset=0):
        with self.connect() as c:
            cond = 'r.photo_id IS NOT NULL' if reviewed else 'r.photo_id IS NULL'
            query = ' FROM photos p LEFT JOIN photo_reviews r ON r.photo_id=p.id WHERE p.trash_from IS NULL AND '+cond
            c.execute('BEGIN')
            total=c.execute('SELECT COUNT(*)'+query).fetchone()[0]
            rows=c.execute('SELECT p.id,p.filename,r.reviewed_at'+query+' ORDER BY p.id DESC LIMIT 100 OFFSET ?', (offset,))
            return {'total':total,'rows':[dict(r) for r in rows]}
    def photo_review_action(self,d):
        pid=d.get('photo_id'); reviewed=d.get('reviewed')
        if type(pid) is not int or pid<=0 or type(reviewed) is not bool: raise ValueError('Invalid review decision')
        with self.write() as c:
            if not c.execute('SELECT 1 FROM photos WHERE id=? AND trash_from IS NULL',(pid,)).fetchone(): raise ValueError('Active photo not found')
            if reviewed: c.execute('INSERT INTO photo_reviews(photo_id) VALUES(?) ON CONFLICT(photo_id) DO UPDATE SET reviewed_at=CURRENT_TIMESTAMP',(pid,))
            else: c.execute('DELETE FROM photo_reviews WHERE photo_id=?',(pid,))
        return {'ok':True}
    def photo_detail(self,pid):
        with self.connect() as c:
            r=c.execute('SELECT id,filename,trash_from FROM photos WHERE id=?',(pid,)).fetchone()
            if r is None: raise ValueError('Photo not found')
            research=c.execute("SELECT status,updated_at FROM photo_research WHERE photo_id=?",(pid,)).fetchone()
            return {'reviewed':bool(c.execute('SELECT 1 FROM photo_reviews WHERE photo_id=?',(pid,)).fetchone()),'photo':dict(r),'research':dict(research) if research else {'status':'unsearched','updated_at':None},'sources':[dict(x) for x in c.execute("SELECT id,url,note,title,provider,credit,caption,metadata FROM photo_sources WHERE photo_id=? ORDER BY id DESC",(pid,))],'faces':[dict(f) for f in c.execute('SELECT f.id,f.person_id,f.box,COALESCE(p.name,\'\') name FROM faces f LEFT JOIN people p ON p.id=f.person_id WHERE f.photo_id=?',(pid,))]}
    def source_action(self,d):
        pid=d.get('photo_id'); action=d.get('action')
        if type(pid) is not int or pid<=0: raise ValueError('Invalid photo ID')
        with self.write() as c:
            if not c.execute('SELECT 1 FROM photos WHERE id=? AND trash_from IS NULL',(pid,)).fetchone(): raise ValueError('Active photo not found')
            if action=='add':
                url=d.get('url'); note=d.get('note',''); title=d.get('title',''); provider=d.get('provider','')
                if not isinstance(title,str) or len(title)>240 or not isinstance(provider,str) or provider not in SOURCE_PROVIDERS: raise ValueError('Invalid source title or provider')
                title=title.strip()
                credit=d.get('credit',''); caption=d.get('caption',''); metadata=d.get('metadata')
                if metadata is not None and (not isinstance(metadata,str) or len(metadata)>24000): raise ValueError('Metadata exceeds limit')
                if not isinstance(credit,str) or len(credit)>240 or not isinstance(caption,str) or len(caption)>1000: raise ValueError('Invalid credit or caption')
                if not isinstance(url,str) or not isinstance(note,str): raise ValueError('Invalid source')
                url=url.strip(); note=note.strip()
                if not url or len(url)>2048 or len(note)>1000 or any(ord(ch)<33 or ord(ch)==127 or ch=='\\' for ch in url): raise ValueError('Invalid URL or note length')
                u=urlsplit(url)
                if u.scheme.lower() not in ('http','https') or not u.hostname or u.username is not None or u.password is not None: raise ValueError('Enter an HTTP or HTTPS source page URL without credentials')
                _=u.port # reject malformed port
                if c.execute('SELECT COUNT(*) FROM photo_sources WHERE photo_id=?',(pid,)).fetchone()[0]>=100 and not c.execute('SELECT 1 FROM photo_sources WHERE photo_id=? AND url=?',(pid,url)).fetchone(): raise ValueError('Limit: 100 saved source links per photo')
                c.execute("INSERT INTO photo_sources(photo_id,url,note,title,provider,credit,caption,metadata) VALUES(?,?,?,?,?,?,?,COALESCE(?,'')) ON CONFLICT(photo_id,url) DO UPDATE SET note=excluded.note,title=excluded.title,provider=excluded.provider,credit=excluded.credit,caption=excluded.caption,metadata=COALESCE(?,photo_sources.metadata)",(pid,url,note,title,provider,credit.strip(),caption.strip(),metadata,metadata))
            elif action=='status':
                status=d.get('status')
                if not isinstance(status,str) or status not in RESEARCH_STATES: raise ValueError('Invalid research status')
                c.execute('INSERT INTO photo_research(photo_id,status) VALUES(?,?) ON CONFLICT(photo_id) DO UPDATE SET status=excluded.status,updated_at=CURRENT_TIMESTAMP',(pid,status))
            elif action=='remove':
                sid=d.get('source_id')
                if type(sid) is not int or sid<=0: raise ValueError('Invalid source ID')
                c.execute('DELETE FROM photo_sources WHERE id=? AND photo_id=?',(sid,pid))
            else: raise ValueError('Unknown source action')
        return {'ok':True}
    def thumb(self,kind,id):
        table={'face':'faces','photo':'photos'}[kind]
        with self.connect() as c:
            r=c.execute(f'SELECT thumb FROM {table} WHERE id=?',(id,)).fetchone()
            return r[0] if r else None
    def review_report(self, include_pairs=True):
        # Count the existing review candidates, not people or individual faces.
        # Preserve the existing comparison scope, threshold and display limit.
        # A read transaction keeps the group list and rejected pairs consistent
        # while scans and manual corrections commit concurrently in WAL.
        with self.connect() as c:
            c.execute('BEGIN')
            visible=[g for g in self.groups(c) if not g['hidden']]
            groups=visible[:250]
            reps=[]
            for g in groups:
                r=c.execute('SELECT embedding FROM faces WHERE id=?',(g['cover'],)).fetchone()
                if r: reps.append((g,vec(r[0])))
            rejected={tuple(r) for r in c.execute('SELECT a,b FROM rejected')}
        pending=0
        pairs=[]
        for i,(a,av) in enumerate(reps):
            for b,bv in reps[i+1:]:
                if a['name'] and b['name']: continue
                key=tuple(sorted((a['id'],b['id'])))
                if key in rejected or av.shape!=bv.shape: continue
                score=float(av@bv)
                if score>=.47:
                    pending+=1
                    if include_pairs: pairs.append({'a':a,'b':b,'score':round(score,3)})
        result={'pending':pending,'groups_considered':len(groups),'visible_groups':len(visible),'display_limit':80}
        if include_pairs: result['pairs']=sorted(pairs,key=lambda x:x['score'],reverse=True)[:80]
        return result
    def review(self):
        # Keep the original array response for older clients.
        return self.review_report()['pairs']
    def edit(self,d):
        action=d.get('action'); ids=d.get('faces',[])
        if not isinstance(ids,list) or len(ids)>10000 or any(type(x)!=int or x<=0 for x in ids): raise ValueError('Invalid face selection')
        ids=list(dict.fromkeys(ids))
        def integer(k):
            v=d.get(k)
            if type(v)!=int or v<=0: raise ValueError('Invalid '+k)
            return v
        def person(c,k):
            p=integer(k)
            if not c.execute('SELECT 1 FROM people WHERE id=?',(p,)).fetchone(): raise ValueError('Group no longer exists')
            return p
        with self.write() as c:
            if action=='rename':
                pid=person(c,'person'); name=d.get('name','')
                if not isinstance(name,str) or len(name)>100: raise ValueError('Name must be at most 100 characters')
                c.execute('UPDATE people SET name=? WHERE id=?',(name.strip(),pid))
            elif action=='hide':
                pid=person(c,'person'); c.execute('UPDATE people SET hidden=1-hidden WHERE id=?',(pid,))
            elif action=='cover':
                pid=person(c,'person'); fid=integer('face')
                if not c.execute('SELECT 1 FROM faces WHERE id=? AND person_id=?',(fid,pid)).fetchone(): raise ValueError('Choose a face from this group')
                c.execute('UPDATE people SET cover=? WHERE id=?',(fid,pid))
            elif action in ('merge','different'):
                src=person(c,'source'); dst=person(c,'target')
                if src==dst: raise ValueError('Choose different groups')
                if action=='different': c.execute('INSERT OR IGNORE INTO rejected VALUES(?,?)',tuple(sorted((src,dst))))
                else:
                    c.execute('UPDATE faces SET person_id=?,excluded=0 WHERE person_id=?',(dst,src)); c.execute('DELETE FROM people WHERE id=?',(src,)); c.execute('DELETE FROM rejected WHERE a=? OR b=?',(src,src))
            elif action in ('move','split','remove'):
                if not ids: raise ValueError('Select at least one face')
                # Validate existence before making any changes.
                for fid in ids:
                    if not c.execute('SELECT 1 FROM faces WHERE id=?',(fid,)).fetchone(): raise ValueError('Face no longer exists')
                target=person(c,'target') if action=='move' else c.execute('INSERT INTO people DEFAULT VALUES').lastrowid if action=='split' else None
                c.executemany('UPDATE faces SET person_id=?,excluded=? WHERE id=?',[(target,int(target is None),fid) for fid in ids])
            else: raise ValueError('Unknown action')
            c.execute('UPDATE people SET cover=NULL WHERE cover IS NOT NULL AND NOT EXISTS (SELECT 1 FROM faces WHERE id=people.cover AND person_id=people.id)')
            c.execute('DELETE FROM people WHERE NOT EXISTS (SELECT 1 FROM faces WHERE person_id=people.id)')
            c.execute('DELETE FROM rejected WHERE a NOT IN (SELECT id FROM people) OR b NOT IN (SELECT id FROM people)')
        return {'ok':True}

class Server(ThreadingHTTPServer):
    daemon_threads=True
    def __init__(self,addr,lib):
        self.lib=lib; self.auth=AdminAuth(lib.db)
        self.mutation_lock=threading.Lock(); self.active_posts=0; self.resetting=False
        if not self.auth.configured(): raise ValueError("Set an administrator password before starting the server.")
        super().__init__(addr,Handler)

class Handler(BaseHTTPRequestHandler):
    def log_message(self,fmt,*args): pass # no sensitive URL/token logging
    def diagnostic(self,level,message,exc=None):
        self.server.lib.diagnostics.event(level,'http',message,exc)
    def send(self,code,body=b'',ctype='application/json',headers=None):
        if code>=400:
            route=safe_route(self.path)
            reason=getattr(self,'error_reason','') or {401:'Authentication required or invalid credentials',403:'Request forbidden',404:'Resource not found',413:'Request too large',429:'Rate limited',503:'Operation busy'}.get(code,'Request failed')
            self.server.lib.diagnostics.event(logging.ERROR if code>=500 else logging.INFO if code==401 else logging.WARNING,'http',f'{self.command} {route} HTTP {code} | {reason}',coalesce=code<500)
        self.send_response(code); self.send_header('Content-Type',ctype); self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','no-store'); self.send_header('X-Content-Type-Options','nosniff'); self.send_header('Referrer-Policy','no-referrer'); self.send_header('X-Frame-Options','DENY')
        self.send_header('Content-Security-Policy',"default-src 'self'; img-src 'self'; script-src 'self'; style-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'")
        for k,v in (headers or {}).items(): self.send_header(k,v)
        try:
            self.end_headers(); self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            return
    def js(self,obj,code=200): self.send(code,json.dumps(obj,allow_nan=False).encode())
    def session_token(self):
        try: return SimpleCookie(self.headers.get('Cookie',''))['po_admin'].value
        except Exception: return ''
    def authorized(self): return self.server.auth.authorized(self.session_token())
    def host_ok(self): return self.headers.get('Host') in (f'127.0.0.1:{self.server.server_port}',f'localhost:{self.server.server_port}')
    def origin_ok(self): return self.headers.get('Origin') == 'http://'+str(self.headers.get('Host'))
    def cookie(self,token='',age=0):
        return f'po_admin={token}; HttpOnly; SameSite=Strict; Path=/; Max-Age={age}'
    def do_GET(self):
        u=urlsplit(self.path); p=u.path; q=parse_qs(u.query); lib=self.server.lib
        if not self.host_ok(): return self.js({'error':'Invalid host'},403)
        if p=='/favicon.ico': return self.send(204,b'','image/x-icon')
        if p=='/login':
            if self.authorized(): return self.send(303,headers={'Location':'/'})
            return self.send(200,(STATIC/'login.html').read_bytes(),'text/html; charset=utf-8')
        if p in ('/style.css','/login.js'):
            fn=p[1:]; ct='text/css' if fn.endswith('.css') else 'text/javascript'
            return self.send(200,(STATIC/fn).read_bytes(),ct)
        if not self.authorized():
            if p in ('/','/training-guide.html','/about','/about.html','/requirements.html','/models.html','/logs.html','/resources.html','/providers.html','/failures.html'): return self.send(303,headers={'Location':'/login'})
            self.error_reason='Session missing or expired'; return self.js({'error':'Admin login required'},401)
        try:
            if p in ('/training.js','/annotations.js','/models.js','/logs.js','/resources.js','/providers.js','/failures.js'): return self.send(200,(STATIC/p[1:]).read_bytes(),'text/javascript')
            if p=='/about': return self.send(303,headers={'Location':'/about.html'})
            if p=='/requirements.html': return self.send(200,(STATIC/'requirements.html').read_bytes(),'text/html; charset=utf-8')
            if p=='/about.html': return self.send(200,(STATIC/'about.html').read_bytes(),'text/html; charset=utf-8')
            if p=='/training-guide.html': return self.send(200,(STATIC/'training-guide.html').read_bytes(),'text/html; charset=utf-8')
            if p=='/training-guide.css': return self.send(200,(STATIC/'training-guide.css').read_bytes(),'text/css; charset=utf-8')
            if p in ('/','/style.css','/app.js'):
                fn,ct={'/':('index.html','text/html; charset=utf-8'),'/style.css':('style.css','text/css'),'/app.js':('app.js','text/javascript')}[p]; return self.send(200,(STATIC/fn).read_bytes(),ct)
            if p=='/models.html': return self.send(200,(STATIC/'models.html').read_bytes(),'text/html; charset=utf-8')
            if p=='/logs.html': return self.send(200,(STATIC/'logs.html').read_bytes(),'text/html; charset=utf-8')
            if p=='/resources.html': return self.send(200,(STATIC/'resources.html').read_bytes(),'text/html; charset=utf-8')
            if p=='/providers.html': return self.send(200,(STATIC/'providers.html').read_bytes(),'text/html; charset=utf-8')
            if p=='/failures.html': return self.send(200,(STATIC/'failures.html').read_bytes(),'text/html; charset=utf-8')
            if p=='/api/media-repair': return self.js(decoder_info())
            if p=='/api/scan-failures': return self.js(lib.failure_list(q.get('kind',['all'])[0],max(0,int(q.get('offset',['0'])[0]))))
            if p=='/api/scan-failures/download': return self.send(200,lib.failure_report(),'application/json',{'Content-Disposition':'attachment; filename=failed-imports.json'})
            if p=='/api/providers': return self.js(lib.provider_overview())
            if p=='/api/resources':
                data=lib.resources.sample(); providers=lib.provider_overview(); data['provider_stats']=providers['stats']; data['default_provider']=providers['default_provider']; return self.js(data)
            if p=='/api/logs': return self.js({'lines':lib.diagnostics.read().decode('utf-8','replace').splitlines()[-500:]})
            if p=='/api/logs/download': return self.send(200,lib.diagnostics.read(),'text/plain; charset=utf-8',{'Content-Disposition':'attachment; filename=people-organizer.log'})
            if p=='/api/model-registry': return self.js(inventory(lib.training))
            if p=='/api/cleanup': return self.js(lib.cleanup_list(q.get('kind',['all'])[0],max(0,int(q.get('offset',['0'])[0]))))
            if p=='/api/training': return self.js(lib.training.overview())
            if p=='/api/training/samples': return self.js(lib.training.list_samples(int(q.get('dataset',['0'])[0]),max(0,int(q.get('offset',['0'])[0])),q.get('pending',['0'])[0]=='1'))
            if p=='/api/training/tagged': return self.js(lib.training.tagged(int(q.get('model',['0'])[0]),q.get('label',[''])[0]))
            if p=='/api/training/thumb':
                data=lib.training.thumb(int(q.get('id',['0'])[0])); return self.send(200,data,'image/jpeg') if data else self.js({'error':'Not found'},404)
            if p=='/api/overview': return self.js(lib.overview())
            if p=='/api/objects': return self.js(lib.object_catalog(q.get('model',['nanodet'])[0],q.get('label',[''])[0],max(0,int(q.get('offset',['0'])[0]))))
            if p=='/api/object-reviews': return self.js(lib.object_review_list(q.get('model',['nanodet'])[0],q.get('state',['pending'])[0],max(0,int(q.get('offset',['0'])[0]))))
            if p=='/api/objects/status': return self.js(dict(lib.object_status))
            if p=='/api/objects/photo': return self.js(lib.object_detail(int(q.get('id',['0'])[0])))
            if p=='/api/group': return self.js(lib.group_detail(int(q.get('id',['0'])[0])))
            if p=='/api/files': return self.js(lib.list_files(max(0,int(q.get('offset',['0'])[0])),q.get('trash',['0'])[0]=='1'))
            if p=='/api/photos': return self.js(lib.photos(max(0,int(q.get('offset',['0'])[0]))))
            if p=='/api/photo': return self.js(lib.photo_detail(int(q.get('id',['0'])[0])))
            if p=='/api/web-sources': return self.js(lib.provenance_detail(int(q.get('id',['0'])[0])))
            if p=='/api/photo-reviews': return self.js(lib.photo_review_list(q.get('reviewed',['1'])[0]=='1',max(0,int(q.get('offset',['0'])[0]))))
            if p=='/api/review':
                if q.get('count',['0'])[0]=='1': return self.js(lib.review_report(include_pairs=False))
                if q.get('summary',['0'])[0]=='1': return self.js(lib.review_report())
                return self.js(lib.review())
            if p=='/search-image':
                pid=int(q.get('id',['0'])[0])
                with lib.connect() as c:
                    r=c.execute('SELECT thumb FROM photos WHERE id=? AND trash_from IS NULL',(pid,)).fetchone()
                if not r: return self.js({'error':'Active photo not found'},404)
                return self.send(200,r[0],'image/jpeg',{'Content-Disposition':f'attachment; filename="search-photo-{pid}.jpg"'})
            if p.startswith('/thumb/'):
                _,_,kind,num=p.split('/'); data=lib.thumb(kind,int(num)); return self.send(200,data,'image/jpeg') if data else self.js({'error':'Not found'},404)
            return self.js({'error':'Not found'},404)
        except (ValueError,KeyError) as e:
            self.error_reason=validation_reason(e); return self.js({'error':str(e)},400)
        except DatabaseBusy as e: return self.send(503,json.dumps({'error':str(e)}).encode(),headers={'Retry-After':'3'})
        except sqlite3.OperationalError as e:
            if is_database_busy(e): return self.send(503,b'{"error":"SQLite is busy. Stop other database users and retry."}',headers={'Retry-After':'3'})
            self.diagnostic(logging.ERROR,'Database exception',e); traceback.print_exc(); return self.js({'error':'Local database error; see Logs'},500)
        except Exception as e: self.diagnostic(logging.ERROR,'Server exception',e); traceback.print_exc(); return self.js({'error':'Local server error; see Logs'},500)
    def do_POST(self):
        # Reset has exclusive access to HTTP mutations, including in-flight
        # searches and sign-ins. Normal requests keep their existing concurrency.
        reset=urlsplit(self.path).path=='/api/database/reset'
        server=self.server
        with server.mutation_lock:
            admitted=not server.resetting and not (reset and server.active_posts)
            if admitted:
                if reset: server.resetting=True
                else: server.active_posts+=1
        if not admitted:
            return self.js({'error':'Another operation is running. Wait for it to finish and retry.'},503)
        try:
            self.handle_post()
        finally:
            with server.mutation_lock:
                if reset: server.resetting=False
                else: server.active_posts-=1
    def handle_post(self):
        if not self.host_ok() or not self.origin_ok() or self.headers.get('X-Organizer')!='1':
            return self.js({'error':'Forbidden'},403)
        p=urlsplit(self.path).path
        if p!='/api/login' and not self.authorized():
            self.error_reason='Session missing or expired'; return self.js({'error':'Admin login required'},401)
        try:
            n=int(self.headers.get('Content-Length','0'))
            if n<0 or n>(4096 if p=='/api/login' else 200000): return self.js({'error':'Request too large'},413)
            d=json.loads(self.rfile.read(n))
            if not isinstance(d,dict): return self.js({'error':'Invalid request'},400)
            if p=='/api/login':
                token,retry=self.server.auth.login(d.get('username'),d.get('password'))
                if retry:
                    self.error_reason='Login cooldown active'; return self.send(429,json.dumps({'error':f'Too many attempts. Try again in {retry} seconds.'}).encode(),headers={'Retry-After':str(retry)})
                if not token:
                    self.error_reason='Invalid username or password'; return self.js({'error':'Invalid username or password'},401)
                self.server.auth.logout(self.session_token())
                return self.send(200,b'{"ok":true}',headers={'Set-Cookie':self.cookie(token,SESSION_SECONDS)})
            if p=='/api/logout':
                self.server.auth.logout(self.session_token())
                return self.send(200,b'{"ok":true}',headers={'Set-Cookie':self.cookie()})
            if p=='/api/database/reset':
                result=self.server.lib.reset_library(d)
                # Old tabs may contain stale photo/group IDs. Require a new login.
                self.server.auth.revoke_all()
                return self.send(200,json.dumps(result).encode(),headers={'Set-Cookie':self.cookie()})
            if p=='/api/logs/clear':
                if d.get('confirm') is not True: raise ValueError('Confirm log deletion')
                self.server.lib.diagnostics.clear(); return self.js({'ok':True})
            if p=='/api/providers': return self.js(self.server.lib.provider_action(d))
            if p=='/api/training': return self.js(self.server.lib.training.action(d))
            if p=='/api/object-reviews': return self.js(self.server.lib.object_review_action(d))
            if p=='/api/objects/scan': return self.js(self.server.lib.start_objects(d))
            if p=='/api/objects/stop': return self.js(self.server.lib.stop_objects())
            if p=='/api/media-repair': return self.js(self.server.lib.repair_action(d))
            if p=='/api/scan-failures/retry': return self.js(self.server.lib.retry_failure(d))
            if p=='/api/scan': self.server.lib.start_scan(); return self.js({'ok':True})
            if p=='/api/scan/stop': return self.js(self.server.lib.stop_scan())
            if p=='/api/files': return self.js(self.server.lib.file_action(d))
            if p=='/api/source-metadata':
                lib=self.server.lib
                photo=lib.photo_detail(d.get('photo_id'))['photo']
                if photo['trash_from']: raise ValueError('Active photo required')
                try:
                    if d.get('mode')=='embedded': result=source_metadata.embedded(lib.file_path(photo['filename']))
                    elif d.get('mode')=='page' and d.get('consent') is True: result=source_metadata.fetch(d.get('url'))
                    else: raise ValueError('Confirm source page request')
                except Exception as e:
                    self.diagnostic(logging.WARNING,'Source metadata extraction failed',e)
                    if isinstance(e,ValueError): raise
                    raise ValueError('Metadata extraction failed; see Logs') from e
                return self.js(result)
            if p=='/api/sources': return self.js(self.server.lib.source_action(d))
            if p=='/api/web-sources/search': return self.js(self.server.lib.provenance_search(d))
            if p=='/api/web-sources/clear': return self.js(self.server.lib.provenance_clear(d))
            if p=='/api/cleanup': return self.js(self.server.lib.cleanup_action(d))
            if p=='/api/cleanup/settings': return self.js(self.server.lib.set_cleanup(d))
            if p=='/api/photo-reviews': return self.js(self.server.lib.photo_review_action(d))
            if p=='/api/edit': return self.js(self.server.lib.edit(d))
            if p=='/api/grouping': return self.js(self.server.lib.set_grouping(d))
            return self.js({'error':'Not found'},404)
        except (ValueError,KeyError,TypeError) as e:
            self.error_reason=validation_reason(e); return self.js({'error':str(e)},400)
        except DatabaseBusy as e: return self.send(503,json.dumps({'error':str(e)}).encode(),headers={'Retry-After':'3'})
        except sqlite3.OperationalError as e:
            if is_database_busy(e): return self.send(503,b'{"error":"SQLite is busy. Stop other database users and retry."}',headers={'Retry-After':'3'})
            self.diagnostic(logging.ERROR,'Database exception',e); traceback.print_exc(); return self.js({'error':'Local database error; see Logs'},500)
        except Exception as e: self.diagnostic(logging.ERROR,'Server exception',e); traceback.print_exc(); return self.js({'error':'Local server error; see Logs'},500)

def prompt_password(auth):
    if not sys.stdin.isatty(): raise ValueError('Run password setup interactively in Termux.')
    while True:
        password=getpass.getpass('Set admin password (12–256 characters): ')
        if not 12<=len(password)<=256:
            print('Use a password with 12–256 characters.',file=sys.stderr); continue
        if password!=getpass.getpass('Confirm admin password: '):
            print('Passwords do not match.',file=sys.stderr); continue
        auth.set_password(password); return

def main():
    os.umask(0o077)
    p=argparse.ArgumentParser(description='Private, consent-based local photo organizer')
    p.add_argument('--folder'); p.add_argument('--detector'); p.add_argument('--recognizer')
    p.add_argument('--db',default=str(Path.home()/'.local/share/people-organizer/library.sqlite3')); p.add_argument('--port',type=int,default=8771)
    p.add_argument('--reset-admin-password',action='store_true',help='Reset the admin password locally and exit; stop the server first')
    p.add_argument('--confirm-consent',action='store_true',help='Confirm that the collection is authorized for biometric grouping')
    a=p.parse_args(); db=Path(a.db).expanduser().resolve()
    try:
        if a.reset_admin_password:
            if not db.is_file(): raise ValueError('Database not found: '+str(db))
            with database_lock(db):
                auth=AdminAuth(db); prompt_password(auth)
            print('Admin password reset. Restart the organizer to sign in.'); return
        if not all((a.folder,a.detector,a.recognizer)): p.error('--folder, --detector and --recognizer are required to start the server')
        if not a.confirm_consent: p.error('Only import authorized personal photos with the depicted persons’ consent. Pass --confirm-consent if true.')
        folder=Path(a.folder).expanduser().resolve()
        if not folder.is_dir(): p.error('Selected folder must exist')
        if not 1<=a.port<=65535: p.error('Port must be 1–65535')
        with database_lock(db):
            weights=[Path(x).expanduser().resolve() for x in (a.detector,a.recognizer)]
            for path in weights:
                if not path.is_file(): raise ValueError('Missing model: '+str(path))
            engine=Engine(*weights); lib=Library(db,folder,engine)
            # Prevent silently mixing incompatible embedding models in one library.
            digest=hashlib.sha256(weights[1].read_bytes()).hexdigest()
            with lib.connect() as c:
                old=c.execute('SELECT value FROM config WHERE key="recognizer_sha256"').fetchone()
                if old and old[0]!=digest: raise ValueError('Recognition model changed. Use a new database.')
                c.execute('INSERT OR IGNORE INTO config VALUES(?,?)',('recognizer_sha256',digest))
            lib.training.record_model_paths(weights)
            auth=AdminAuth(db)
            if not auth.configured():
                print('First-time admin setup. Username: admin',flush=True); prompt_password(auth)
            srv=Server(('127.0.0.1',a.port),lib)
            lib.diagnostics.event(logging.INFO,'server',f'Server started | version=1.10.11 pid={os.getpid()} port={srv.server_port}')
            print(f'Admin login: http://127.0.0.1:{srv.server_port}/',flush=True)
            print('Username: admin. Ctrl+C to stop. Source files change through administrator file actions or enabled automatic corrupt-image Trash.',flush=True)
            try: srv.serve_forever()
            finally:
                srv.server_close(); lib.diagnostics.event(logging.INFO,'server',f'Server stopped | pid={os.getpid()}'); lib.diagnostics.close()
    except KeyboardInterrupt: pass
    except (Exception, EOFError) as e: p.error(str(e) or 'Interactive password setup cancelled')
if __name__=='__main__': main()
