"""Optional, explicitly authorized whole-image provenance, not person identification.
No provider credentials, identity data, automatic external image loads or retries.
"""
import asyncio
import importlib.util
import io
import math
import ipaddress
import os
import threading
import time
from urllib.parse import urlsplit
from PIL import Image

PROVIDERS = ('Bing', 'Google Lens', 'TinEye', 'Yandex')
MAX_RESULTS = 40
DEFAULT_ORDER = ('Yandex', 'Bing', 'Google Lens', 'TinEye')
CACHE_HOURS = 24
HISTORY_LIMIT = 200

class ProviderFailure(RuntimeError):
    pass

def response_check(status, body=''):
    if status == 429: raise ProviderFailure('Rate limited (HTTP 429)')
    if status >= 400: raise ProviderFailure('Provider HTTP error '+str(status))
    if 'please solve the challenge below to continue' in body.lower():
        raise ProviderFailure('Verification required; use the normal provider website')

SCHEMA = '''
CREATE TABLE IF NOT EXISTS provider_settings (provider TEXT PRIMARY KEY, enabled INTEGER NOT NULL DEFAULT 1, timeout INTEGER NOT NULL DEFAULT 35);
CREATE TABLE IF NOT EXISTS provider_history (id INTEGER PRIMARY KEY, provider TEXT NOT NULL, status TEXT NOT NULL, duration REAL NOT NULL, message TEXT NOT NULL, created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS web_source_runs (
 photo_id INTEGER NOT NULL REFERENCES photos(id) ON DELETE CASCADE,
 provider TEXT NOT NULL, status TEXT NOT NULL, message TEXT NOT NULL DEFAULT '',
 searched_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 PRIMARY KEY(photo_id,provider)
);
CREATE TABLE IF NOT EXISTS web_source_results (
 photo_id INTEGER NOT NULL, provider TEXT NOT NULL, page_url TEXT NOT NULL,
 title TEXT NOT NULL, publisher TEXT NOT NULL, match_type TEXT NOT NULL, rank INTEGER NOT NULL,
 PRIMARY KEY(photo_id,provider,page_url),
 FOREIGN KEY(photo_id,provider) REFERENCES web_source_runs(photo_id,provider) ON DELETE CASCADE
);
'''


def public_link(value):
    """Only validated web hyperlinks. No automatic URL fetching or embedded images."""
    if not isinstance(value, str) or not value or len(value) > 2048:
        return ''
    if any(ord(x)<33 or ord(x)==127 or x=='\\' for x in value):
        return ''
    try:
        u=urlsplit(value)
        if u.scheme not in ('https','http') or not u.hostname or u.username is not None or u.password is not None:
            return ''
        host=u.hostname.lower().rstrip('.')
        if '.' not in host or host.endswith(('.local','.localhost','.internal','.onion')):
            return ''
        try:
            if not ipaddress.ip_address(host).is_global: return ''
        except ValueError: pass
        _=u.port
        return value
    except ValueError: return ''


def clean_text(value, length=240):
    return ' '.join(value.split())[:length] if isinstance(value,str) else ''


def normalize(provider, response):
    """Provider-reported page candidates only; omit people/entity/profile suggestions.
    Similarity is not proof of original publication. No image URL requests.
    """
    if provider=='Bing':
        rows=getattr(response,'pages_including',None)
        fields=('name','', 'page-containing-image')
    elif provider=='Google Lens':
        rows=getattr(response,'raw',None)
        fields=('title','site_name','provider-reported-exact-match')
    elif provider=='TinEye':
        rows=getattr(response,'raw',None)
        fields=('','domain','provider-reported-copy')
    elif provider=='Yandex':
        rows=getattr(response,'raw',None)
        fields=('title','source','unverified-image-match')
    else: raise ValueError('Unknown provider')
    if not isinstance(rows,(list,tuple)):
        raise RuntimeError('Unsupported response format')
    results=[]; seen=set()
    for item in rows[:250]:
        url=public_link(getattr(item,'url',None))
        if not url or url in seen: continue
        seen.add(url)
        title=clean_text(getattr(item,fields[0],None)) if fields[0] else ''
        publisher=clean_text(getattr(item,fields[1],None)) if fields[1] else ''
        results.append(dict(page_url=url,title=title or urlsplit(url).hostname,publisher=publisher or urlsplit(url).hostname,match_type=fields[2],rank=len(results)+1))
        if len(results)>=MAX_RESULTS: break
    return results


def installed():
    return importlib.util.find_spec('PicImageSearch') is not None


async def _request(provider, path):
    # The package is optional. Use a fresh client, a transparent UA and verified TLS.
    from PicImageSearch import Network, Bing, GoogleLens, Tineye, Yandex
    engines={'Bing':Bing,'Google Lens':GoogleLens,'TinEye':Tineye,'Yandex':Yandex}
    async with Network(timeout=20,verify_ssl=True,headers={'User-Agent':'PeopleOrganizer/1.10.7 (authorized image provenance)'}) as client:
        # Reject cross-provider redirects and stop on access denials, rate limits, and challenge URLs.
        domains={'Bing':('bing.com',),'Google Lens':('google.com',),'TinEye':('tineye.com',),'Yandex':('yandex.com','yandex.ru')}[provider]
        async def guard_request(request):
            host=request.url.host.lower().rstrip('.')
            if request.url.scheme!='https' or not any(host==domain or host.endswith('.'+domain) for domain in domains):
                raise RuntimeError('Unexpected provider destination')
            if any(x in request.url.path.lower() for x in ('/captcha','/sorry','/challenge','/showcaptcha')):
                raise RuntimeError('Provider requires verification')
        async def guard_response(response):
            response_check(response.status_code)
            if hasattr(response,'aread'):
                await response.aread()
                response_check(response.status_code,response.text)
        client.event_hooks['request'].append(guard_request)
        client.event_hooks['response'].append(guard_response)
        kwargs={'client':client}
        if provider=='Google Lens': kwargs['search_type']='exact_matches'
        engine=engines[provider](**kwargs)
        response=await engine.search(file=str(path))
        return normalize(provider,response)


def search_provider(provider, jpeg, timeout=35):
    # No file names, EXIF, embeddings, cookies or library paths are sent intentionally.
    import tempfile
    with tempfile.TemporaryDirectory(prefix='po-provenance-') as td:
        path=os.path.join(td,'query.jpg')
        with open(path,'wb') as f: f.write(jpeg)
        async def run():
            return await asyncio.wait_for(_request(provider,path),timeout=timeout)
        return asyncio.run(run())


def provider_message(e):
    if isinstance(e,ProviderFailure): return str(e)
    if isinstance(e,TimeoutError): return 'Provider timed out; no automatic retry'
    if isinstance(e,ValueError) and str(e)=='BCID not found on page.': return 'Bing BCID missing; possible verification or response change'
    return 'Provider unavailable or incompatible; no automatic retry'

class Provenance:
    def init_provenance(self):
        self.provenance_lock=threading.Lock()
        self.provenance_last=0.0
        with self.write() as c:
            # Execute one statement at a time to preserve the single-writer transaction.
            for statement in SCHEMA.split(';'):
                if statement.strip(): c.execute(statement)
            for table, column, definition in (
                ('provider_settings','priority','INTEGER NOT NULL DEFAULT 0'),
                ('provider_history','kind',"TEXT NOT NULL DEFAULT 'test'"),
                ('provider_history','candidate_count','INTEGER'),
                ('web_source_runs','results_at','TEXT'),
            ):
                if column not in {r['name'] for r in c.execute(f'PRAGMA table_info({table})')}:
                    c.execute(f'ALTER TABLE {table} ADD COLUMN {column} {definition}')
                    if column=='results_at':
                        c.execute("UPDATE web_source_runs SET results_at=searched_at WHERE status='results'")
            for i,provider in enumerate(DEFAULT_ORDER,1):
                c.execute('INSERT OR IGNORE INTO provider_settings(provider,enabled,timeout,priority) VALUES(?,1,35,?)',(provider,i))
                c.execute('UPDATE provider_settings SET priority=? WHERE provider=? AND priority=0',(i,provider))
            # Preserve historical tests and classify legacy completed rows using their known message format.
            for row in c.execute("SELECT id,message FROM provider_history WHERE status='completed'").fetchall():
                import re
                match=re.fullmatch(r'(\d+) candidate pages parsed',row['message'])
                if match:
                    n=int(match[1]); c.execute('UPDATE provider_history SET status=?,candidate_count=? WHERE id=?',('results' if n else 'empty',n,row['id']))

    def provider_overview(self):
        with self.connect() as c:
            settings=[dict(r) for r in c.execute('SELECT * FROM provider_settings ORDER BY priority,provider') if r['provider'] in PROVIDERS]
            history=[dict(r) for r in c.execute('SELECT * FROM provider_history ORDER BY id DESC LIMIT ?', (HISTORY_LIMIT,))]
        stats={}
        for p in settings:
            rows=[r for r in history if r['provider']==p['provider']]
            stats[p['provider']]=dict(attempts=len(rows),results=sum(r['status']=='results' for r in rows),empty=sum(r['status']=='empty' for r in rows),failed=sum(r['status']=='failed' for r in rows),candidates=sum(r['candidate_count'] or 0 for r in rows),mean_seconds=round(sum(r['duration'] for r in rows)/len(rows),3) if rows else None,latest=rows[0] if rows else None)
        return {'providers':settings,'default_provider':next((p['provider'] for p in settings if p['enabled']),None),'history':history,'stats':stats,'history_limit':HISTORY_LIMIT,'cooldown_seconds':max(0,math.ceil(15-(time.monotonic()-self.provenance_last))),'search_running':self.provenance_lock.locked()}

    def _record_provider(self,c,provider,status,duration,message,kind,count):
        c.execute('INSERT INTO provider_history(provider,status,duration,message,kind,candidate_count) VALUES(?,?,?,?,?,?)',(provider,status,round(duration,3),message,kind,count))
        recent=c.execute('SELECT status,message FROM provider_history WHERE provider=? ORDER BY id DESC LIMIT 2',(provider,)).fetchall()
        if len(recent)==2 and all(r['status']=='failed' and r['message']=='Provider HTTP error 403' for r in recent):
            c.execute('UPDATE provider_settings SET enabled=0 WHERE provider=?',(provider,))
            self.diagnostics.event(30,'provenance','Provider disabled after two consecutive HTTP 403 responses')
        c.execute('DELETE FROM provider_history WHERE id NOT IN (SELECT id FROM provider_history ORDER BY id DESC LIMIT ?)',(HISTORY_LIMIT,))

    def provider_action(self,d):
        action=d.get('action')
        if action=='order':
            order=d.get('order')
            if not isinstance(order,list) or len(order)!=len(PROVIDERS) or any(not isinstance(p,str) for p in order) or set(order)!=set(PROVIDERS): raise ValueError('Order must contain every provider once')
            with self.write() as c:
                for i,p in enumerate(order,1): c.execute('UPDATE provider_settings SET priority=? WHERE provider=?',(i,p))
            return self.provider_overview()
        provider=d.get('provider')
        if provider not in PROVIDERS: raise ValueError('Invalid provider')
        if action=='settings':
            timeout=d.get('timeout'); enabled=d.get('enabled')
            if type(timeout) is not int or not 10<=timeout<=60 or type(enabled) is not bool: raise ValueError('Invalid settings')
            with self.write() as c: c.execute('UPDATE provider_settings SET enabled=?,timeout=? WHERE provider=?',(int(enabled),timeout,provider))
        elif action=='test':
            if d.get('consent') is not True: raise ValueError('Confirm synthetic image upload')
            if not self.provenance_lock.acquire(False): raise ValueError('Search already running')
            try:
                if time.monotonic()-self.provenance_last<15: raise ValueError('Wait 15 seconds between requests')
                setting=next(x for x in self.provider_overview()['providers'] if x['provider']==provider)
                if not setting['enabled']: raise ValueError('Provider disabled')
                buf=io.BytesIO(); Image.new('RGB',(640,480),'blue').save(buf,'JPEG')
                start=time.monotonic(); count=None
                try:
                    results=search_provider(provider,buf.getvalue(),setting['timeout']); count=len(results)
                    status='results' if count else 'empty'; message=f'{count} candidate pages parsed'
                except Exception as e:
                    status='failed'; message=provider_message(e); self.diagnostics.event(30,'provenance',message,e)
                finally: self.provenance_last=time.monotonic()
                with self.write() as c: self._record_provider(c,provider,status,time.monotonic()-start,message,'test',count)
            finally: self.provenance_lock.release()
        else: raise ValueError('Invalid action')
        return self.provider_overview()

    def provenance_detail(self,pid):
        if type(pid) is not int or pid<=0: raise ValueError('Invalid photo ID')
        with self.connect() as c:
            photo=c.execute('SELECT state,trash_from FROM photos WHERE id=?',(pid,)).fetchone()
            if photo is None: raise ValueError('Photo not found')
            face=c.execute('SELECT 1 FROM faces WHERE photo_id=? LIMIT 1',(pid,)).fetchone()
            eligible=photo['state']=='done' and photo['trash_from'] is None and not face
            runs=[]
            for r in c.execute('SELECT provider,status,message,searched_at,results_at FROM web_source_runs WHERE photo_id=? ORDER BY searched_at DESC,provider',(pid,)):
                runs.append(dict(r,results=[dict(x) for x in c.execute('SELECT page_url,title,publisher,match_type,rank FROM web_source_results WHERE photo_id=? AND provider=? ORDER BY rank',(pid,r['provider']))]))
            settings=self.provider_overview()
            return {'available':installed(),'eligible':bool(eligible),'providers':[p['provider'] for p in settings['providers'] if p['enabled']], 'default_provider':settings['default_provider'],'runs':runs,'cache_hours':CACHE_HOURS}

    def provenance_search(self,d):
        pid=d.get('photo_id'); provider=d.get('provider')
        if type(pid) is not int or pid<=0 or not isinstance(provider,str) or provider not in PROVIDERS:
            raise ValueError('Choose a valid photo and provider')
        if d.get('consent') is not True or d.get('non_person') is not True or d.get('provider_permission') is not True:
            raise ValueError('Confirm permission to share this non-person image and use the provider programmatically')
        if not self.provenance_lock.acquire(blocking=False):
            raise ValueError('A search is already in progress. Try again after it finishes.')
        try:
            # Never send people photos or images with recorded detections, even if excluded/ungrouped.
            with self.connect() as c:
                p=c.execute('SELECT thumb,state,trash_from FROM photos WHERE id=?',(pid,)).fetchone()
                if not p or p['state']!='done' or p['trash_from'] is not None:
                    raise ValueError('Choose an active, scanned photo')
                if c.execute('SELECT 1 FROM faces WHERE photo_id=? LIMIT 1',(pid,)).fetchone():
                    raise ValueError('Automated web search is restricted to non-person images; faces were detected in this photo')
                jpeg=p['thumb']
            if d.get('use_cache') is True:
                with self.connect() as c:
                    cached=c.execute("SELECT 1 FROM web_source_runs WHERE photo_id=? AND provider=? AND results_at>=datetime('now',?) AND EXISTS(SELECT 1 FROM web_source_results WHERE photo_id=? AND provider=?)",(pid,provider,f'-{CACHE_HOURS} hours',pid,provider)).fetchone()
                if cached:
                    return self.provenance_detail(pid)|{'cache_hit':True}
            setting=next(x for x in self.provider_overview()['providers'] if x['provider']==provider)
            if not setting['enabled']: raise ValueError('Provider disabled')
            if not installed(): raise ValueError('Optional PicImageSearch dependency is not installed. Use browser search or install requirements-search.txt.')
            if time.monotonic()-self.provenance_last<15:
                raise ValueError('Please allow 15 seconds between external searches')
            # Re-encode from decoded pixels; do not trust old thumbnail metadata.
            with Image.open(io.BytesIO(jpeg)) as im:
                im=im.convert('RGB'); im.thumbnail((800,800)); buf=io.BytesIO()
                im.save(buf,'JPEG',quality=85); jpeg=buf.getvalue()
            self.provenance_last=time.monotonic()
            start=time.monotonic()
            try:
                results=search_provider(provider,jpeg) if setting['timeout']==35 else search_provider(provider,jpeg,setting['timeout'])
                status='results' if results else 'empty'
                message='Candidate pages, not verified originals.' if results else 'No parseable candidate pages returned. This may also mean the provider changed or refused the request.'
            except Exception as e:
                self.diagnostics.event(30,'provenance','Provider unavailable',e)
                # Provider failures may contain cookies/URLs, so do not store or echo exception data.
                results=[];status='unavailable';message=provider_message(e)
            finally:
                self.provenance_last=time.monotonic()
            with self.write() as c:
                if not c.execute('SELECT 1 FROM photos WHERE id=? AND trash_from IS NULL',(pid,)).fetchone():
                    raise ValueError('Photo is no longer active; results not saved')
                # Preserve earlier useful results on a failed/empty request.
                c.execute('''INSERT INTO web_source_runs(photo_id,provider,status,message) VALUES(?,?,?,?)
                  ON CONFLICT(photo_id,provider) DO UPDATE SET status=excluded.status,message=excluded.message,searched_at=CURRENT_TIMESTAMP''',(pid,provider,status,message))
                self._record_provider(c,provider,'failed' if status=='unavailable' else status,time.monotonic()-start,message,'search',None if status=='unavailable' else len(results))
                if status=='results':
                    c.execute('UPDATE web_source_runs SET results_at=CURRENT_TIMESTAMP WHERE photo_id=? AND provider=?',(pid,provider))
                    c.execute('DELETE FROM web_source_results WHERE photo_id=? AND provider=?',(pid,provider))
                    c.executemany('INSERT INTO web_source_results(photo_id,provider,page_url,title,publisher,match_type,rank) VALUES(?,?,?,?,?,?,?)',[(pid,provider,r['page_url'],r['title'],r['publisher'],r['match_type'],r['rank']) for r in results])
            return self.provenance_detail(pid)
        finally: self.provenance_lock.release()

    def provenance_clear(self,d):
        pid=d.get('photo_id')
        if type(pid) is not int or pid<=0 or d.get('confirm') is not True: raise ValueError('Confirm clearing cached candidates')
        if not self.provenance_lock.acquire(blocking=False): raise ValueError('Search in progress')
        try:
            with self.write() as c:
                c.execute('DELETE FROM web_source_runs WHERE photo_id=?',(pid,))
            return self.provenance_detail(pid)
        finally: self.provenance_lock.release()
