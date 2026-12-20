"""Review exact duplicate copies and damaged images without altering indexed originals.
All physical actions are scoped to the library and journaled in SQLite.
"""
import hashlib
import os
import uuid
from pathlib import PurePosixPath
from file_manager import TRASH, rename_no_replace

PENDING=('moving','restoring','purging')


def clearly_corrupt(data, exc):
    # Only known image signatures plus explicit decoder damage errors are eligible
    # for unattended removal. Unsupported formats, IO failures and size limits
    # must not be treated as corruption.
    signature=(data.startswith(b'\xff\xd8\xff') or data.startswith(b'\x89PNG\r\n\x1a\n')
               or (data.startswith(b'RIFF') and data[8:12]==b'WEBP')
               or data.startswith((b'BM',b'II*\x00',b'MM\x00*')))
    message=str(exc).lower()
    return signature and any(x in message for x in (
        'truncated', 'broken data stream', 'broken png', 'bad header checksum',
        'bad checksum', 'crc error', 'checksum error', 'not enough image data'))


class CleanupManager:
    def init_cleanup(self):
        with self.write() as c:
            c.execute('''CREATE TABLE IF NOT EXISTS cleanup_files(
                id INTEGER PRIMARY KEY AUTOINCREMENT, path TEXT NOT NULL, sha TEXT NOT NULL,
                bytes INTEGER NOT NULL, kind TEXT NOT NULL, reason TEXT NOT NULL,
                keeper_id INTEGER REFERENCES photos(id) ON DELETE SET NULL,
                state TEXT NOT NULL DEFAULT 'active', trash_path TEXT)''')
            c.execute("CREATE UNIQUE INDEX IF NOT EXISTS cleanup_active_path ON cleanup_files(path) WHERE state='active'")
            c.execute('CREATE INDEX IF NOT EXISTS cleanup_state_kind ON cleanup_files(state,kind)')
            c.execute("INSERT OR IGNORE INTO config VALUES('auto_trash_corrupt','0')")
        self.recover_cleanup()

    def cleanup_enabled(self):
        with self.connect() as c:
            return c.execute("SELECT value FROM config WHERE key='auto_trash_corrupt'").fetchone()[0]=='1'

    def set_cleanup(self,d):
        enabled=d.get('enabled')
        if type(enabled) is not bool or (enabled and d.get('confirm') is not True):
            raise ValueError('Confirm automatic recoverable trash for clearly damaged images')
        with self.write() as c:
            c.execute("UPDATE config SET value=? WHERE key='auto_trash_corrupt'",('1' if enabled else '0',))
        return {'enabled':enabled}

    def record_cleanup(self,path,sha,size,kind,reason,keeper_id=None):
        with self.write() as c:
            # A photo with stored faces/metadata must use the original file manager.
            if c.execute('SELECT 1 FROM photos WHERE filename=?',(path,)).fetchone(): return None
            r=c.execute("SELECT id FROM cleanup_files WHERE path=? AND state='active'",(path,)).fetchone()
            if r:
                c.execute('UPDATE cleanup_files SET sha=?,bytes=?,kind=?,reason=?,keeper_id=? WHERE id=?',(sha,size,kind,reason[:500],keeper_id,r[0]))
                return r[0]
            return c.execute('INSERT INTO cleanup_files(path,sha,bytes,kind,reason,keeper_id) VALUES(?,?,?,?,?,?)',(path,sha,size,kind,reason[:500],keeper_id)).lastrowid

    def cleanup_pending(self):
        with self.connect() as c:
            return c.execute("SELECT COUNT(*) FROM cleanup_files WHERE state IN ('moving','restoring','purging')").fetchone()[0]

    def guard_cleanup(self):
        self.recover_cleanup()
        self.recover_repairs()
        with self.connect() as c:
            if c.execute('SELECT 1 FROM repair_journal').fetchone(): raise ValueError('Interrupted repair needs review')
        if self.cleanup_pending(): raise ValueError('Interrupted cleanup needs review; see Termux terminal')

    def cleanup_finish(self,id,state):
        with self.write() as c:
            if state=='purging': c.execute('DELETE FROM cleanup_files WHERE id=?',(id,))
            elif state=='moving': c.execute("UPDATE cleanup_files SET state='trash' WHERE id=?",(id,))
            elif state=='restoring': c.execute("DELETE FROM cleanup_files WHERE id=?",(id,))

    def cleanup_rollback(self,id,state):
        with self.write() as c:
            if state=='moving': c.execute("UPDATE cleanup_files SET state='active',trash_path=NULL WHERE id=?",(id,))
            else: c.execute("UPDATE cleanup_files SET state='trash' WHERE id=?",(id,))

    def recover_cleanup(self):
        with self.connect() as c:
            jobs=[dict(r) for r in c.execute("SELECT * FROM cleanup_files WHERE state IN ('moving','restoring','purging')")]
        for j in jobs:
            try:
                source=self.file_path(j['path']); trash=self.file_path(j['trash_path'],True)
                if j['state']=='purging':
                    if trash.exists(): self.check_hash(trash,j['sha']); self.cleanup_rollback(j['id'],j['state'])
                    else: self.cleanup_finish(j['id'],j['state'])
                else:
                    src,dst=(source,trash) if j['state']=='moving' else (trash,source)
                    if src.exists() and not dst.exists(): self.check_hash(src,j['sha']); self.cleanup_rollback(j['id'],j['state'])
                    elif dst.exists() and not src.exists(): self.check_hash(dst,j['sha']); self.cleanup_finish(j['id'],j['state'])
                    else: raise ValueError('Ambiguous cleanup operation; files left untouched')
            except Exception as e: self.diagnostics.event(40,'cleanup','Recovery needs review',e); print(f'Cleanup recovery needs review (item {j["id"]}): {e}',flush=True)

    def cleanup_list(self,kind='all',offset=0):
        filters={'all':"q.state='active'",'duplicate':"q.state='active' AND q.kind='duplicate'",'corrupt':"q.state='active' AND q.kind='corrupt'",'unreadable':"q.state='active' AND q.kind='unreadable'",'trash':"q.state='trash'"}
        if kind not in filters: raise ValueError('Unknown cleanup filter')
        with self.connect() as c:
            where=filters[kind]
            rows=[dict(r) for r in c.execute(f'''SELECT q.*,p.filename keeper_path,p.trash_from keeper_trash
                FROM cleanup_files q LEFT JOIN photos p ON p.id=q.keeper_id WHERE {where}
                ORDER BY q.sha,q.path,q.id LIMIT 100 OFFSET ?''',(max(0,offset),))]
            total=c.execute(f'SELECT COUNT(*) FROM cleanup_files q WHERE {where}').fetchone()[0]
            counts={r[0]:r[1] for r in c.execute("SELECT kind,COUNT(*) FROM cleanup_files WHERE state='active' GROUP BY kind")}
            counts['trash']=c.execute("SELECT COUNT(*) FROM cleanup_files WHERE state='trash'").fetchone()[0]
            return {'rows':rows,'total':total,'counts':counts,'enabled':c.execute("SELECT value FROM config WHERE key='auto_trash_corrupt'").fetchone()[0]=='1','pending':c.execute("SELECT COUNT(*) FROM cleanup_files WHERE state IN ('moving','restoring','purging')").fetchone()[0]}

    def cleanup_one(self,id,action,automatic=False):
        with self.connect() as c:
            r=c.execute('SELECT * FROM cleanup_files WHERE id=?',(id,)).fetchone()
            if r is None: raise ValueError('Cleanup item no longer exists')
            r=dict(r)
            if r['state']!=('active' if action=='trash' else 'trash'): raise ValueError('Item not in the expected state')
            if automatic and (r['kind']!='corrupt' or action!='trash'): raise ValueError('Not eligible for automatic trash')
            if action=='trash':
                if c.execute('SELECT 1 FROM photos WHERE filename=?',(r['path'],)).fetchone(): raise ValueError('File is now indexed; use Photos instead')
            if action in ('trash','purge') and r['kind']=='duplicate':
                keep=c.execute('SELECT filename,sha,trash_from FROM photos WHERE id=?',(r['keeper_id'],)).fetchone()
                if not keep or keep['trash_from'] is not None or keep['sha']!=r['sha'] or keep['filename']==r['path']:
                    raise ValueError('No active verified keeper; duplicate retained')
                self.check_hash(self.file_path(keep['filename']),r['sha'])
            if action=='restore' and c.execute('SELECT 1 FROM photos WHERE filename=?',(r['path'],)).fetchone():
                raise ValueError('Original path is now indexed; nothing overwritten')
        source=self.file_path(r['path']); target=r['trash_path']
        if action=='trash': target=f'{TRASH}/{uuid.uuid4().hex}/{source.name}'
        trash=self.file_path(target,True)
        src,dst=(source,trash) if action=='trash' else (trash,source)
        self.check_hash(src,r['sha'])
        if action!='purge':
            if dst.exists() or dst.is_symlink(): raise ValueError('Destination exists; nothing overwritten')
            dst.parent.mkdir(parents=True,exist_ok=True)
        state={'trash':'moving','restore':'restoring','purge':'purging'}[action]
        with self.write() as c:
            c.execute('UPDATE cleanup_files SET state=?,trash_path=? WHERE id=?',(state,target,id))
        try:
            if action=='purge': src.unlink()
            else: rename_no_replace(src,dst)
        except Exception:
            self.recover_cleanup(); raise
        self.cleanup_finish(id,state)

    def cleanup_action(self,d):
        action=d.get('action'); ids=d.get('ids')
        if action not in ('trash','restore','purge'): raise ValueError('Invalid cleanup action')
        if not isinstance(ids,list) or not 1<=len(ids)<=1000 or any(type(x)!=int or x<=0 for x in ids): raise ValueError('Select 1–1000 cleanup items')
        if action=='trash' and d.get('confirm') is not True: raise ValueError('Confirm moving files to Trash')
        if action=='purge' and d.get('confirm')!='DELETE': raise ValueError('Type DELETE to permanently delete')
        results=[]
        with self.lock:
            if self.status['running']: raise ValueError('Stop or finish scan before cleanup')
            self.recover_files(); self.guard_cleanup()
            with self.connect() as c:
                if c.execute('SELECT 1 FROM file_journal').fetchone(): raise ValueError('Interrupted file operation needs review')
            for id in dict.fromkeys(ids):
                try: self.cleanup_one(id,action); results.append({'id':id,'ok':True})
                except Exception as e:
                    results.append({'id':id,'ok':False,'error':str(e)})
                    if self.cleanup_pending(): break
        return {'results':results,'succeeded':sum(r['ok'] for r in results),'failed':sum(not r['ok'] for r in results),'unprocessed':len(set(ids))-len(results)}
