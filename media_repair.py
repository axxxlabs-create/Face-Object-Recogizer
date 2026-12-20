"""Local, bounded image inspection and recoverable repair. No network access."""
import hashlib, io, json, os, shutil, subprocess, tempfile, uuid
from pathlib import Path
from PIL import Image, ImageOps
from scan_failures import signature, file_fingerprint, ImportFailure
from file_manager import rename_no_replace

FORMATS={'JPEG':('image/jpeg','.jpg',('.jpg','.jpeg')), 'PNG':('image/png','.png',('.png',)), 'WebP':('image/webp','.webp',('.webp',)), 'GIF':('image/gif','.gif',('.gif',)), 'BMP':('image/bmp','.bmp',('.bmp',)), 'TIFF':('image/tiff','.tiff',('.tif','.tiff')), 'AVIF':('image/avif','.avif',('.avif',)), 'HEIF':('image/heif','.heic',('.heic','.heif'))}
LIMIT=40_000_000
MAX_BYTES=80_000_000

def decoder_info():
    Image.init()
    return {'pillow_avif':'AVIF' in Image.OPEN,'pillow_heif':any(k in Image.OPEN for k in ('HEIF','HEIC')), 'ffmpeg':bool(shutil.which('ffmpeg') and shutil.which('ffprobe')), 'file':bool(shutil.which('file'))}

def ffmpeg_image(data):
    """Only recognized still-image containers; bounded first-frame decode, no URLs."""
    if signature(data) not in ('AVIF','HEIF') or not decoder_info()['ffmpeg']:
        raise ValueError('FFmpeg/ffprobe unavailable or unsupported image container')
    with tempfile.TemporaryDirectory(prefix='po-decode-') as td:
        src=Path(td)/'input'; out=Path(td)/'output.png'; src.write_bytes(data)
        common=['-v','error','-protocol_whitelist','file,pipe','-max_alloc','268435456']
        try:
            p=subprocess.run(['ffprobe',*common,'-select_streams','v:0','-show_entries','stream=width,height','-of','json',str(src)],capture_output=True,timeout=12,check=True)
            stream=json.loads(p.stdout)['streams'][0]; w,h=int(stream['width']),int(stream['height'])
            if min(w,h)<1 or w*h>LIMIT: raise ImportFailure('oversized','FFmpeg image exceeds pixel limit',cacheable=True)
            subprocess.run(['ffmpeg','-nostdin',*common,'-threads','1','-max_pixels',str(LIMIT),'-i',str(src),'-map','0:v:0','-frames:v','1','-an','-sn','-threads','1','-fs','170000000','-y',str(out)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=35,check=True)
            with Image.open(out) as im:
                if im.width*im.height>LIMIT: raise ImportFailure('oversized','Decoded image exceeds pixel limit',cacheable=True)
                im.load(); return im.convert('RGB')
        except ImportFailure: raise
        except (OSError,subprocess.SubprocessError,KeyError,IndexError,ValueError) as e: raise ValueError('FFmpeg could not decode this image') from e

def inspect_file(path):
    st=path.stat();
    with path.open('rb') as f: head=f.read(4096)
    sig=signature(head); mime=FORMATS.get(sig,({'HTML':'text/html','JSON':'application/json','empty':'inode/x-empty','PDF':'application/pdf','ZIP':'application/zip'}.get(sig,'application/octet-stream'),None,()))[0]
    if shutil.which('file'):
        try:
            result=subprocess.run(['file','-b','--mime-type','--',str(path)],capture_output=True,text=True,timeout=3,check=True).stdout.strip()
            if result and '/' in result and len(result)<100 and (sig=='unknown' or sig=='HEIF'): mime=result
        except (OSError,subprocess.SubprocessError): pass
    fmt=FORMATS.get(sig); decoded=False; dimensions=None
    if st.st_size<=MAX_BYTES:
        try:
            with Image.open(path) as im:
                dimensions=[im.width,im.height]
                if im.width*im.height<=LIMIT:
                    im.verify()
                    with Image.open(path) as full: full.load()
                    decoded=True
        except (OSError,SyntaxError,ValueError,Image.DecompressionBombError): pass
    return {'bytes':st.st_size,'signature':sig,'mime':mime,'header_hex':head[:16].hex(' '),'expected_extension':fmt[1] if fmt else None,'extension_mismatch':bool(fmt and path.suffix.lower() not in fmt[2]),'pillow_decoded':decoded,'dimensions':dimensions}

class MediaRepair:
    def init_repairs(self):
        with self.write() as c:
            c.execute('CREATE TABLE IF NOT EXISTS repair_journal(src TEXT PRIMARY KEY,dst TEXT NOT NULL,sha TEXT NOT NULL)')
        self.recover_repairs()
    def finish_repair(self,j):
        with self.write() as c:
            c.execute('UPDATE photos SET filename=? WHERE filename=?',(j['dst'],j['src']))
            c.execute('UPDATE scan_failures SET path=?,fingerprint=NULL WHERE path=?',(j['dst'],j['src']))
            c.execute("UPDATE cleanup_files SET path=? WHERE path=? AND state='active'",(j['dst'],j['src']))
            c.execute('DELETE FROM repair_journal WHERE src=?',(j['src'],))
    def recover_repairs(self):
        with self.connect() as c: jobs=[dict(r) for r in c.execute('SELECT * FROM repair_journal')]
        for j in jobs:
            try:
                src=self.file_path(j['src']); dst=self.file_path(j['dst'])
                if not src.exists() and dst.is_file(): self.check_hash(dst,j['sha']); self.finish_repair(j)
                elif src.is_file() and not dst.exists():
                    self.check_hash(src,j['sha'])
                    with self.write() as c: c.execute('DELETE FROM repair_journal WHERE src=?',(j['src'],))
                else: raise ValueError('Ambiguous repair journal')
            except Exception as e: self.diagnostics.event(40,'repair','Repair recovery needs review',e)
    def repair_guard(self):
        if self.status['running'] or self.object_status['running'] or self.training.status['running']: raise ValueError('Stop active jobs before repairing files')
        self.recover_files(); self.guard_cleanup()
        with self.connect() as c:
            if c.execute('SELECT 1 FROM file_journal').fetchone(): raise ValueError('Interrupted file operation needs review')
    def repair_path(self,d):
        path=self.file_path(d.get('path'))
        if path.name.startswith('.pending-') or not path.is_file(): raise ValueError('Original unavailable or temporary')
        return path
    def repair_action(self,d):
        action=d.get('action')
        if action=='inspect': return inspect_file(self.repair_path(d))
        if action=='retry':
            ids=self.repair_ids(d); results=[]
            for ident in ids:
                try: results.append({'id':ident,**self.retry_failure({'id':ident})})
                except Exception as e: results.append({'id':ident,'ok':False,'error':str(e)})
            return {'results':results}
        if d.get('confirm') is not True: raise ValueError('Confirm repair action')
        with self.lock:
            self.repair_guard()
            if action in ('quarantine','forget_missing','restore'):
                results=[]
                for ident in self.repair_ids(d):
                    try:
                        if action=='restore':
                            self.cleanup_one(ident,'restore')
                        else:
                            with self.connect() as c: row=c.execute('SELECT * FROM scan_failures WHERE id=?',(ident,)).fetchone()
                            if not row: raise ValueError('Failure no longer exists')
                            path=self.file_path(row['path'])
                            if action=='forget_missing':
                                try: path.stat(); raise ValueError('File still exists')
                                except FileNotFoundError: pass
                                with self.write() as c:
                                    c.execute('DELETE FROM scan_failures WHERE id=?',(ident,))
                                    c.execute("DELETE FROM cleanup_files WHERE path=? AND state='active'",(row['path'],))
                            else:
                                if not path.is_file() or path.name.startswith('.pending-'): raise ValueError('Original unavailable or temporary')
                                if path.stat().st_size>MAX_BYTES: raise ValueError('File exceeds repair size limit')
                                before=file_fingerprint(path); sha=hashlib.sha256(path.read_bytes()).hexdigest()
                                if before!=file_fingerprint(path): raise ValueError('File changed during inspection')
                                with self.connect() as c: old=c.execute("SELECT id,sha FROM cleanup_files WHERE path=? AND state='active'",(row['path'],)).fetchone()
                                if old and old['sha']!=sha: raise ValueError('File changed; retry import first')
                                if not old:
                                    if row['fingerprint'] and row['fingerprint']!=before: raise ValueError('File changed; retry import first')
                                    qid=self.record_cleanup(row['path'],sha,path.stat().st_size,'unreadable','Administrator quarantine')
                                else: qid=old['id']
                                if not qid: raise ValueError('Indexed file; use Photos file manager')
                                self.cleanup_one(qid,'trash')
                                self.resolve_failure(path)
                        results.append({'id':ident,'ok':True})
                    except Exception as e:
                        results.append({'id':ident,'ok':False,'error':str(e)})
                        if self.cleanup_pending(): break
                return {'results':results}
            if action not in ('rename','convert'): raise ValueError('Unknown repair action')
            path=self.repair_path(d); before=file_fingerprint(path)
            if path.stat().st_size>MAX_BYTES: raise ValueError('File exceeds repair size limit')
            data=path.read_bytes(); sha=hashlib.sha256(data).hexdigest(); rel=str(path.relative_to(self.folder)); sig=signature(data)
            if before!=file_fingerprint(path): raise ValueError('File changed during inspection')
            if action=='rename':
                info=inspect_file(path)
                if not info['extension_mismatch']: raise ValueError('No recognized extension mismatch')
                if not info['pillow_decoded']: ffmpeg_image(data) # require successful decoding before rename
                dst=path.with_suffix(info['expected_extension']); target=str(dst.relative_to(self.folder)); self.file_path(target)
                with self.connect() as c:
                    indexed=c.execute('SELECT sha FROM photos WHERE filename=?',(rel,)).fetchone()
                    if indexed and indexed['sha']!=sha: raise ValueError('Indexed original changed; repair refused')
                    if any(c.execute(q,(target,)).fetchone() for q in ('SELECT 1 FROM photos WHERE filename=?','SELECT 1 FROM scan_failures WHERE path=?',"SELECT 1 FROM cleanup_files WHERE path=? AND state='active'")): raise ValueError('Destination already cataloged')
                if dst.exists() or dst.is_symlink(): raise ValueError('Destination exists; nothing overwritten')
                self.check_hash(path,sha)
                j={'src':rel,'dst':target,'sha':sha}
                with self.write() as c: c.execute('INSERT INTO repair_journal VALUES(:src,:dst,:sha)',j)
                try: rename_no_replace(path,dst); self.finish_repair(j)
                except Exception: self.recover_repairs(); raise
                return {'ok':True,'path':target,'original_bytes_preserved':True}
            try:
                with Image.open(io.BytesIO(data)) as im:
                    if im.width*im.height>LIMIT: raise ValueError('Image exceeds pixel limit')
                    image=ImageOps.exif_transpose(im).convert('RGB')
            except (OSError,SyntaxError): image=ffmpeg_image(data)
            except Image.DecompressionBombError as e: raise ValueError('Image exceeds pixel limit') from e
            if shutil.disk_usage(path.parent).free<image.width*image.height*4+16*1024*1024: raise ValueError('Insufficient storage for conversion')
            dst=path.with_name(path.stem+'.recovered-'+uuid.uuid4().hex[:10]+'.png')
            fd,temp=tempfile.mkstemp(prefix='.pending-po-',dir=path.parent); os.close(fd)
            try:
                image.save(temp,'PNG');
                with Image.open(temp) as check: check.verify()
                if before!=file_fingerprint(path): raise ValueError('Original changed during conversion')
                rename_no_replace(Path(temp),dst)
            finally: Path(temp).unlink(missing_ok=True)
            return {'ok':True,'path':str(dst.relative_to(self.folder)),'original_bytes_preserved':True,'message':'Scan to import the recovered copy'}
    @staticmethod
    def repair_ids(d):
        ids=d.get('ids')
        if not isinstance(ids,list) or not 1<=len(ids)<=100 or any(type(x)!=int or x<=0 for x in ids): raise ValueError('Select 1–100 records')
        return list(dict.fromkeys(ids))
