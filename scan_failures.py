"""Persistent private import-failure queue; no file deletion or replacement."""
import json, logging, sqlite3, stat, shutil, os
import PIL
from PIL import Image

KINDS=('corrupt','unreadable','unsupported','oversized','changed','missing','permission','processing','other','empty','nonimage')
class ImportFailure(ValueError):
    def __init__(self,kind,reason,cacheable=False):
        super().__init__(reason); self.kind=kind; self.cacheable=cacheable

def file_fingerprint(path):
    """Metadata identity, not a content hash. Never cache inaccessible files."""
    try:
        st=path.stat(follow_symlinks=False)
        if not stat.S_ISREG(st.st_mode): return None
        tools=[(x,os.stat(x).st_mtime_ns) for x in (shutil.which("ffmpeg"),shutil.which("ffprobe")) if x]
        return json.dumps([2,tools,PIL.__version__,Image.MAX_IMAGE_PIXELS,st.st_dev,st.st_ino,
                           st.st_size,st.st_mtime_ns,st.st_ctime_ns],separators=(',',':'))
    except OSError:
        return None

def signature(data):
    """Recognize common headers without treating unknown bytes as proof of corruption."""
    if not data: return 'empty'
    if data.startswith(b'\xff\xd8\xff'): return 'JPEG'
    if data.startswith(b'\x89PNG\r\n\x1a\n'): return 'PNG'
    if data.startswith(b'RIFF') and data[8:12]==b'WEBP': return 'WebP'
    if data.startswith((b'GIF87a',b'GIF89a')): return 'GIF'
    if data.startswith(b'BM'): return 'BMP'
    if data.startswith((b'II*\x00',b'MM\x00*')): return 'TIFF'
    if data[4:8]==b'ftyp':
        brand=data[8:12]
        brands=[brand]+[data[i:i+4] for i in range(16,min(len(data),int.from_bytes(data[:4],'big'),256),4)]
        if any(b in (b'avif',b'avis') for b in brands): return 'AVIF'
        if any(b in (b'heic',b'heix',b'hevc',b'hevx',b'mif1',b'msf1') for b in brands): return 'HEIF'
        if brand in (b'heic',b'heix',b'hevc',b'hevx',b'mif1',b'msf1'): return 'HEIF'
        if brand in (b'avif',b'avis'): return 'AVIF'
        if brand in (b'mp41',b'mp42',b'qt  ',b'M4V '): return 'video container'
        return 'ISO media container'
    head=data[:4096].lstrip(b'\xef\xbb\xbf \t\r\n').lower()
    if head.startswith((b'<!doctype html',b'<html',b'<head',b'<body')): return 'HTML'
    if head.startswith((b'{',b'[')) and len(data)<=1_000_000:
        try:
            json.loads(data.decode('utf-8-sig')); return 'JSON'
        except (ValueError,UnicodeError): pass
    if data.startswith(b'%PDF-'): return 'PDF'
    if data.startswith(b'PK\x03\x04'): return 'ZIP'
    return 'unknown'

def classify_failure(exc):
    if isinstance(exc,ImportFailure): return exc.kind,str(exc)
    if isinstance(exc,Image.DecompressionBombError): return 'oversized','Image exceeds Pillow safety limit'
    if isinstance(exc,FileNotFoundError): return 'missing','File no longer exists'
    if isinstance(exc,PermissionError): return 'permission','File access denied'
    if isinstance(exc,OSError): return 'unreadable','File read failed: '+type(exc).__name__
    return 'other','Import failed: '+type(exc).__name__

def bounded(text,n=500):
    return ''.join(ch if ch.isprintable() else ' ' for ch in str(text))[:n]

class ScanFailures:
    def init_scan_failures(self):
        with self.write() as c:
            c.execute('''CREATE TABLE IF NOT EXISTS scan_failures(
                id INTEGER PRIMARY KEY AUTOINCREMENT, path TEXT UNIQUE NOT NULL,
                kind TEXT NOT NULL, reason TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 1,
                first_seen TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                last_seen TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)''')
            # Migrate older failure queues before indexing or querying 'kind'.
            # Only add columns; preserve historical failure IDs, reasons and attempts.
            columns={r['name'] for r in c.execute('PRAGMA table_info(scan_failures)')}
            if 'kind' not in columns:
                c.execute("ALTER TABLE scan_failures ADD COLUMN kind TEXT NOT NULL DEFAULT 'other'")
                if 'category' in columns:
                    c.execute('UPDATE scan_failures SET kind=category WHERE category IS NOT NULL')
            if 'reason' not in columns:
                c.execute("ALTER TABLE scan_failures ADD COLUMN reason TEXT NOT NULL DEFAULT 'Imported from earlier schema'")
            if 'attempts' not in columns:
                c.execute('ALTER TABLE scan_failures ADD COLUMN attempts INTEGER NOT NULL DEFAULT 1')
            if 'first_seen' not in columns:
                c.execute('ALTER TABLE scan_failures ADD COLUMN first_seen TEXT')
                source='updated_at' if 'updated_at' in columns else ('last_seen' if 'last_seen' in columns else None)
                c.execute(f"UPDATE scan_failures SET first_seen=COALESCE({source}, CURRENT_TIMESTAMP)" if source else
                          'UPDATE scan_failures SET first_seen=CURRENT_TIMESTAMP')
            if 'last_seen' not in columns:
                c.execute('ALTER TABLE scan_failures ADD COLUMN last_seen TEXT')
                source='updated_at' if 'updated_at' in columns else ('first_seen' if 'first_seen' in columns else None)
                c.execute(f"UPDATE scan_failures SET last_seen=COALESCE({source}, CURRENT_TIMESTAMP)" if source else
                          'UPDATE scan_failures SET last_seen=CURRENT_TIMESTAMP')
            if 'fingerprint' not in columns:
                c.execute('ALTER TABLE scan_failures ADD COLUMN fingerprint TEXT')
            c.execute('CREATE INDEX IF NOT EXISTS scan_failure_kind ON scan_failures(kind,id)')
            # Recover historical decoder failures from the existing cleanup queue once.
            if not c.execute("SELECT 1 FROM config WHERE key='scan_failures_migrated'").fetchone():
                c.execute("INSERT OR IGNORE INTO scan_failures(path,kind,reason) SELECT path,kind,substr(reason,1,500) FROM cleanup_files WHERE state='active' AND kind IN ('corrupt','unreadable')")
                c.execute("INSERT INTO config VALUES('scan_failures_migrated','1')")
    def cached_failures(self):
        with self.connect() as c:
            return dict(c.execute('SELECT path,fingerprint FROM scan_failures WHERE fingerprint IS NOT NULL'))
    def record_failure(self,path,exc,before=None):
        kind,reason=classify_failure(exc); reason=bounded(reason)
        relative=str(path.relative_to(self.folder))
        # Cache only deterministic decoder/size failures observed on stable files.
        # Transient IO, permission, processing and database errors must be retried.
        eligible=(isinstance(exc,ImportFailure) and exc.cacheable) or isinstance(exc,Image.DecompressionBombError)
        fingerprint=before if eligible and before and before==file_fingerprint(path) else None
        with self.write() as c:
            c.execute('''INSERT INTO scan_failures(path,kind,reason,fingerprint) VALUES(?,?,?,?)
                ON CONFLICT(path) DO UPDATE SET kind=excluded.kind,reason=excluded.reason,
                fingerprint=excluded.fingerprint,attempts=attempts+1,last_seen=CURRENT_TIMESTAMP''',(relative,kind,reason,fingerprint))
            ident=c.execute('SELECT id FROM scan_failures WHERE path=?',(relative,)).fetchone()[0]
        # Private paths and raw decoder messages stay in the authenticated queue.
        self.diagnostics.event(logging.ERROR if kind in ('processing','other') else logging.WARNING,
            'scan',f'Import skipped [#{ident}] {kind}',exc)
        return {'kind':kind,'reason':reason}
    def resolve_failure(self,path):
        relative=str(path.relative_to(self.folder))
        with self.connect() as c:
            exists=c.execute('SELECT 1 FROM scan_failures WHERE path=?',(relative,)).fetchone()
        if exists:
            with self.write() as c: c.execute('DELETE FROM scan_failures WHERE path=?',(relative,))
    def failure_list(self,kind='all',offset=0):
        if kind not in ('all',*KINDS): raise ValueError('Invalid failure category')
        where='' if kind=='all' else ' WHERE kind=?'; args=() if kind=='all' else (kind,)
        with self.connect() as c:
            counts={r[0]:r[1] for r in c.execute('SELECT kind,COUNT(*) FROM scan_failures GROUP BY kind')}
            rows=[dict(r) for r in c.execute('SELECT * FROM scan_failures'+where+' ORDER BY id DESC LIMIT 100 OFFSET ?',(*args,offset))]
        for row in rows:
            try:
                path=self.file_path(row['path']); row['available']=path.is_file()
                row['cached']=bool(row['fingerprint'] and row['fingerprint']==file_fingerprint(path))
                if row['available']:
                    row['bytes']=path.stat().st_size
                    with path.open('rb') as f: head=f.read(4096)
                    row['signature']=signature(head); row['header_hex']=head[:16].hex(' ')
            except (ValueError,OSError): row['available']=False; row['cached']=False
            row.pop('fingerprint',None)
        return {'rows':rows,'counts':counts,'total':sum(counts.values()) if kind=='all' else counts.get(kind,0),'running':self.status['running'] or self.object_status['running'] or self.training.status['running']}
    def failure_report(self):
        with self.connect() as c:
            rows=[dict(r) for r in c.execute('SELECT * FROM scan_failures ORDER BY id DESC LIMIT 10000')]
            total=c.execute('SELECT COUNT(*) FROM scan_failures').fetchone()[0]
        for row in rows: row.pop('fingerprint',None)
        return json.dumps({'total':total,'truncated':total>len(rows),'failures':rows},ensure_ascii=True,indent=2).encode()
    def retry_failure(self,d):
        ident=d.get('id')
        if type(ident) is not int or ident<=0: raise ValueError('Invalid failure ID')
        with self.lock:
            if self.status['running'] or self.object_status['running'] or self.training.status['running']: raise ValueError('Stop active jobs before retrying')
            self.recover_files(); self.guard_cleanup()
            with self.connect() as c:
                if c.execute('SELECT 1 FROM file_journal').fetchone(): raise ValueError('Interrupted file operation needs review')
                row=c.execute('SELECT path FROM scan_failures WHERE id=?',(ident,)).fetchone()
            if not row: raise ValueError('Failure no longer exists')
            path=self.file_path(row['path'])
            if not path.is_file(): raise ValueError('Original unavailable; restore it before retrying')
            # Mark scan busy to exclude concurrent scans, file changes and resets.
            self.status['running']=True
        try:
            before=file_fingerprint(path)
            try: added=self.import_photo(path,allow_auto_trash=False)
            except sqlite3.Error: raise
            except Exception as exc:
                # DatabaseBusy is defined in organizer; do not classify transient DB locks as image failures.
                if type(exc).__name__=='DatabaseBusy': raise
                return {'ok':False,**self.record_failure(path,exc,before)}
            self.resolve_failure(path)
            return {'ok':True,'added':added}
        finally:
            with self.lock: self.status['running']=False
