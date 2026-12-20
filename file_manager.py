"""Journaled, administrator-requested operations within the selected photo root."""
import hashlib
import ctypes
import errno
import os
import uuid
from pathlib import Path, PurePosixPath

TRASH = '.people-organizer-trash'

def rename_no_replace(src,dst):
    """Use kernel no-clobber rename when available; old filesystems use checked rename."""
    try:
        f=ctypes.CDLL(None,use_errno=True).renameat2
    except (AttributeError,OSError): f=None
    if f is not None:
        f.argtypes=[ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint]
        f.restype=ctypes.c_int
        if f(-100,os.fsencode(src),-100,os.fsencode(dst),1)==0: return
        err=ctypes.get_errno()
        if err not in (errno.ENOSYS,errno.EINVAL,errno.EOPNOTSUPP):
            raise OSError(err,os.strerror(err),str(dst))
    # Older Android/FUSE: single-writer check. Do not edit the collection externally during operations.
    if dst.exists() or dst.is_symlink(): raise FileExistsError('Destination already exists')
    os.rename(src,dst)


class FileManager:
    def init_files(self):
        with self.connect() as c:
            cols={r[1] for r in c.execute('PRAGMA table_info(photos)')}
            if 'trash_from' not in cols:
                c.execute('ALTER TABLE photos ADD COLUMN trash_from TEXT')
            c.execute('''CREATE TABLE IF NOT EXISTS file_journal(
                photo_id INTEGER PRIMARY KEY, action TEXT NOT NULL,
                src TEXT NOT NULL, dst TEXT, sha TEXT NOT NULL)''')
        self.recover_files()

    def file_path(self, relative, allow_trash=False):
        if not isinstance(relative,str) or not relative or '\x00' in relative or len(relative)>4000:
            raise ValueError('Invalid relative path')
        parts=relative.split('/')
        if any(p in ('','.','..') for p in parts) or relative.startswith('/'):
            raise ValueError('Use a relative path inside the library')
        if TRASH in parts and (not allow_trash or parts[0]!=TRASH):
            raise ValueError('Trash is reserved')
        p=self.folder
        for part in parts:
            p=p/part
            if p.is_symlink(): raise ValueError('Symbolic links are not allowed')
        if not p.resolve().is_relative_to(self.folder): raise ValueError('Outside library')
        return p

    def check_hash(self, p, sha):
        if not p.is_file() or p.is_symlink(): raise ValueError('Original is missing or not a regular file')
        h=hashlib.sha256()
        with p.open('rb') as f:
            for block in iter(lambda:f.read(1024*1024),b''): h.update(block)
        if h.hexdigest()!=sha: raise ValueError('File content changed since import; operation refused')

    def list_files(self, offset=0, trash=False):
        with self.connect() as c:
            where='IS NOT NULL' if trash else 'IS NULL'
            total=c.execute(f'SELECT COUNT(*) FROM photos WHERE trash_from {where}').fetchone()[0]
            rows=[dict(r) for r in c.execute(f'''SELECT p.id,p.filename,p.trash_from,COUNT(f.id) faces
                FROM photos p LEFT JOIN faces f ON p.id=f.photo_id WHERE p.trash_from {where}
                GROUP BY p.id ORDER BY p.id DESC LIMIT 100 OFFSET ?''',(offset,))]
            folders=sorted({str(PurePosixPath(r[0]).parent) for r in c.execute('SELECT filename FROM photos WHERE trash_from IS NULL')})[:1000]
            pending=c.execute('SELECT COUNT(*) FROM file_journal').fetchone()[0]
        return {'rows':rows,'total':total,'folders':folders,'pending':pending}

    def cleanup_people(self,c):
        c.execute('UPDATE people SET cover=NULL WHERE cover IS NOT NULL AND NOT EXISTS (SELECT 1 FROM faces WHERE id=people.cover AND person_id=people.id)')
        c.execute('DELETE FROM people WHERE NOT EXISTS (SELECT 1 FROM faces WHERE person_id=people.id)')
        c.execute('DELETE FROM rejected WHERE a NOT IN (SELECT id FROM people) OR b NOT IN (SELECT id FROM people)')

    def finish_file(self,j):
        with self.write() as c:
            if j['action']=='purge':
                c.execute('DELETE FROM photos WHERE id=?',(j['photo_id'],)); self.cleanup_people(c)
            elif j['action']=='trash':
                c.execute('UPDATE photos SET filename=?,trash_from=? WHERE id=?',(j['dst'],j['src'],j['photo_id']))
            else:
                c.execute('UPDATE photos SET filename=?,trash_from=NULL WHERE id=?',(j['dst'],j['photo_id']))
            c.execute('DELETE FROM file_journal WHERE photo_id=?',(j['photo_id'],))

    def recover_files(self):
        """Finalize interrupted operations only when source/destination evidence is unambiguous."""
        with self.connect() as c: jobs=[dict(r) for r in c.execute('SELECT * FROM file_journal')]
        for j in jobs:
            try:
                src=self.file_path(j['src'],True)
                dst=self.file_path(j['dst'],True) if j['dst'] else None
                if dst is not None and not src.exists() and dst.is_file():
                    self.check_hash(dst,j['sha']); self.finish_file(j)
                elif src.is_file() and (dst is None or not dst.exists()):
                    self.check_hash(src,j['sha'])
                    with self.write() as c: c.execute('DELETE FROM file_journal WHERE photo_id=?',(j['photo_id'],))
                elif j['action']=='purge' and not src.exists(): self.finish_file(j)
                else: raise ValueError('Ambiguous interrupted file operation')
            except Exception as e: self.diagnostics.event(40,'file_manager','Recovery needs review',e); print(f'File operation needs review (photo {j["photo_id"]}): {e}',flush=True)

    def file_action(self,d):
        action=d.get('action'); ids=d.get('ids')
        if action not in ('move','trash','restore','purge'): raise ValueError('Invalid file action')
        if not isinstance(ids,list) or not 1<=len(ids)<=1000 or any(type(x)!=int or x<=0 for x in ids): raise ValueError('Select 1–1000 photos')
        if action=='purge' and d.get('confirm')!='DELETE': raise ValueError('Type DELETE to permanently delete files')
        if action=='trash' and d.get('confirm') is not True: raise ValueError('Confirm moving original files to Trash')
        if action=='move':
            dest=d.get('destination')
            if not isinstance(dest,str): raise ValueError('Choose a destination folder')
            dest=dest.strip()
            if dest.startswith('/'): raise ValueError('Use a relative destination inside the library')
            dest=dest.rstrip('/')
            if dest in ('','.'): dest=''
            else: self.file_path(dest)
        results=[]
        with self.lock:
            if self.status['running']: raise ValueError('Wait until the scan finishes before changing files')
            self.recover_files()
            self.guard_cleanup()
            with self.connect() as c:
                if c.execute('SELECT 1 FROM file_journal').fetchone(): raise ValueError('Interrupted file operation needs review; check terminal before making more changes')
            for pid in dict.fromkeys(ids):
                try:
                    with self.connect() as c:
                        r=c.execute('SELECT id,filename,sha,trash_from FROM photos WHERE id=?',(pid,)).fetchone()
                    if not r: raise ValueError('Photo not found')
                    if (r['trash_from'] is not None)!=(action in ('restore','purge')): raise ValueError('File is not in the expected library or Trash state')
                    src=self.file_path(r['filename'],True); self.check_hash(src,r['sha'])
                    if action=='trash': target=f'{TRASH}/{uuid.uuid4().hex}/{src.name}'
                    elif action=='restore': target=r['trash_from']
                    elif action=='move': target=f'{dest}/{src.name}' if dest else src.name
                    else: target=None
                    dst=self.file_path(target,action=='trash') if target is not None else None
                    if dst==src: results.append({'id':pid,'ok':True,'path':r['filename'],'message':'Already in folder'}); continue
                    if dst is not None:
                        if dst.exists() or dst.is_symlink(): raise ValueError('Destination already exists; nothing overwritten')
                        with self.connect() as c:
                            if c.execute('SELECT 1 FROM photos WHERE filename=? AND id!=?',(target,pid)).fetchone(): raise ValueError('Destination belongs to another library record')
                        dst.parent.mkdir(parents=True,exist_ok=True)
                        self.file_path(target,action=='trash')
                    j={'photo_id':pid,'action':action,'src':r['filename'],'dst':target,'sha':r['sha']}
                    with self.write() as c: c.execute('INSERT INTO file_journal VALUES(:photo_id,:action,:src,:dst,:sha)',j)
                    try:
                        if dst is None: src.unlink()
                        else:
                            # Same filesystem rename. Never fall back to copy/delete across mounts.
                            if dst.exists() or dst.is_symlink(): raise ValueError('Destination already exists')
                            rename_no_replace(src,dst)
                    except Exception:
                        try:
                            self.check_hash(src,j['sha'])
                            with self.write() as c: c.execute('DELETE FROM file_journal WHERE photo_id=?',(pid,))
                        except Exception: self.recover_files()
                        raise
                    self.finish_file(j)
                    results.append({'id':pid,'ok':True,'path':target})
                except Exception as e:
                    results.append({'id':pid,'ok':False,'error':str(e)})
                    with self.connect() as c:
                        if c.execute('SELECT 1 FROM file_journal').fetchone(): break
        return {'results':results,'succeeded':sum(x['ok'] for x in results),'failed':sum(not x['ok'] for x in results),'unprocessed':len(set(ids))-len(results)}
