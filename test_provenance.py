"""No network calls. Test local routes, adapter shapes, and stored provenance."""
import io, json, sys, unittest, urllib.error
from types import SimpleNamespace as N, ModuleType
from unittest.mock import patch
from pathlib import Path
from PIL import Image
from test_organizer import Tests as BaseTests, SyntheticEngine
from organizer import Library
import provenance as prov

class NoFaces:
    def extract(self,im): return []

class ProvenanceTests(unittest.TestCase):
    setUp=BaseTests.setUp;tearDown=BaseTests.tearDown;photo=BaseTests.photo
    start_server=BaseTests.start_server;request=BaseTests.request;login=BaseTests.login
    def nonperson(self):
        self.lib.engine=NoFaces(); self.lib.import_photo(self.photo('landscape.png',(20,30,40)))
        return self.lib.photos(0)[0]['id']
    def data(self,pid,provider='Bing',**kw):
        return dict(photo_id=pid,provider=provider,consent=True,non_person=True,provider_permission=True)|kw
    def result(self):
        return prov.normalize('Bing',N(pages_including=[N(url='https://example.org/a',name='Photo publication')],entities=[N(name='Ignored')]))
    def test_normalization(self):
        common=N(url='https://example.org/a',name='Bing title',title='Lens/Yandex title',site_name='Publication',domain='example.org',source='Publisher')
        for provider in prov.PROVIDERS:
            with self.subTest(provider=provider):
                data=N(raw=[common,common],pages_including=[common,common],entities=[N(name='ignored')]);results=prov.normalize(provider,data)
                self.assertEqual(len(results),1);self.assertEqual(results[0]['page_url'],common.url);self.assertNotIn('entities',results[0]);self.assertTrue(results[0]['title'])
        self.assertEqual(prov.normalize('Bing',N(pages_including=[],visual_search=[common])),[])
        with self.assertRaises(RuntimeError):prov.normalize('Bing',N(raw=[]))
    def test_bad_links_and_cap(self):
        bad=['javascript:alert(1)','file:///etc/passwd','https://user:pw@example.org','http://127.0.0.1','https://localhost','http://192.168.1.1','http://[::1]','https://x.local/a','https://example.org\\foo','https://example.org:bad']
        rows=[N(url=u,name='bad') for u in bad]+[N(url=f'https://example.org/{i}',name='<script>') for i in range(100)]
        results=prov.normalize('Bing',N(pages_including=rows));self.assertEqual(len(results),40);self.assertEqual(results[0]['page_url'],'https://example.org/0')
    def test_consent_and_faces_gate(self):
        pid=self.nonperson()
        self.lib.engine=SyntheticEngine();self.lib.import_photo(self.photo('person.png',(255,0,0)));faceid=self.lib.photos(0)[0]['id']
        with patch('provenance.installed',return_value=True),patch('provenance.search_provider') as search:
            for extra in ({'consent':False},{'non_person':False},{'provider_permission':False},{'provider':'Other'},{'photo_id':True}):
                with self.subTest(extra=extra),self.assertRaises(ValueError):self.lib.provenance_search(self.data(pid)|extra)
            with self.assertRaises(ValueError): self.lib.provenance_search(self.data(faceid))
            self.assertFalse(self.lib.provenance_detail(faceid)['eligible']);search.assert_not_called()
    def test_persist_moves_trash_purge(self):
        pid=self.nonperson()
        with patch('provenance.installed',return_value=True),patch('provenance.search_provider',return_value=self.result()) as search:
            d=self.lib.provenance_search(self.data(pid));self.assertEqual(d['runs'][0]['status'],'results')
            provider,jpeg=search.call_args.args;self.assertEqual(provider,'Bing')
            im=Image.open(io.BytesIO(jpeg));self.assertEqual(im.format,'JPEG');self.assertFalse(im.getexif());self.assertLessEqual(max(im.size),800)
        self.lib.file_action({'action':'move','ids':[pid],'destination':'sorted'})
        self.lib=Library(self.root/'db.sqlite',self.folder,NoFaces());self.assertEqual(len(self.lib.provenance_detail(pid)['runs'][0]['results']),1)
        self.lib.file_action({'action':'trash','ids':[pid],'confirm':True});self.assertFalse(self.lib.provenance_detail(pid)['eligible'])
        self.lib.file_action({'action':'restore','ids':[pid]});self.assertTrue(self.lib.provenance_detail(pid)['eligible'])
        self.lib.file_action({'action':'trash','ids':[pid],'confirm':True});self.lib.file_action({'action':'purge','ids':[pid],'confirm':'DELETE'})
        with self.lib.connect() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM web_source_results').fetchone()[0],0)
    def test_provider_error_preserves_old_candidates_and_no_retry(self):
        pid=self.nonperson()
        with patch('provenance.installed',return_value=True),patch('provenance.search_provider',return_value=self.result()):self.lib.provenance_search(self.data(pid))
        self.lib.provenance_last=0
        with patch('provenance.installed',return_value=True),patch('provenance.search_provider',side_effect=RuntimeError('private provider details')) as search:
            d=self.lib.provenance_search(self.data(pid));self.assertEqual(d['runs'][0]['status'],'unavailable');self.assertEqual(len(d['runs'][0]['results']),1);self.assertNotIn('private',d['runs'][0]['message']);search.assert_called_once()
            with self.assertRaises(ValueError):self.lib.provenance_search(self.data(pid))
    def test_missing_optional_module_and_busy(self):
        pid=self.nonperson()
        with patch('provenance.installed',return_value=False),patch('provenance.search_provider') as search:
            with self.assertRaisesRegex(ValueError,'not installed'):self.lib.provenance_search(self.data(pid))
            search.assert_not_called()
        self.lib.provenance_lock.acquire()
        try:
            with self.assertRaisesRegex(ValueError,'progress'):self.lib.provenance_search(self.data(pid))
        finally:self.lib.provenance_lock.release()
    def test_clear_only_cached_not_saved(self):
        pid=self.nonperson();self.lib.source_action({'photo_id':pid,'action':'add','url':'https://example.org/saved'})
        with patch('provenance.installed',return_value=True),patch('provenance.search_provider',return_value=self.result()):self.lib.provenance_search(self.data(pid))
        self.assertEqual(self.lib.provenance_clear({'photo_id':pid,'confirm':True})['runs'],[]);self.assertEqual(len(self.lib.photo_detail(pid)['sources']),1)
    def test_routes_require_admin_and_same_origin(self):
        pid=self.nonperson();_,base=self.start_server();route='/api/web-sources/search'
        with patch('provenance.installed',return_value=True),patch('provenance.search_provider',return_value=self.result()) as search:
            for path,body in ((f'/api/web-sources?id={pid}',None),(route,self.data(pid))):
                with self.assertRaises(urllib.error.HTTPError) as err:self.request(base,path,body)
                self.assertEqual(err.exception.code,401)
            cookie=self.login(base)
            with self.assertRaises(urllib.error.HTTPError) as err:self.request(base,route,self.data(pid),cookie,origin='https://evil.example')
            self.assertEqual(err.exception.code,403);search.assert_not_called()
            with self.request(base,route,self.data(pid),cookie) as r:self.assertEqual(json.load(r)['runs'][0]['status'],'results')
            with self.request(base,f'/api/web-sources?id={pid}',cookie=cookie) as r:self.assertEqual(len(json.load(r)['runs']),1)
    def test_adapter_contract_no_real_network(self):
        events=[];fake=ModuleType('PicImageSearch')
        class FakeNetwork:
            def __init__(self,**kw):events.append(('network',kw));self.client=N(event_hooks={'request':[],'response':[]})
            async def __aenter__(self):return self.client
            async def __aexit__(self,*args):pass
        class FakeEngine:
            def __init__(self,**kw):events.append(('engine',kw));self.client=kw['client']
            async def search(self,file):
                from urllib.parse import urlsplit
                req=N(url=N(host='www.google.com',scheme='https',path='/search'))
                for hook in self.client.event_hooks['request']:await hook(req)
                for hook in self.client.event_hooks['request']:
                    with self_test.assertRaises(RuntimeError):await hook(N(url=N(host='127.0.0.1',scheme='http',path='/')))
                for hook in self.client.event_hooks['response']:
                    with self_test.assertRaises(RuntimeError):await hook(N(status_code=429))
                events.append(('file',Path(file).name,Path(file).read_bytes(),file));return N(raw=[N(url='https://example.org/a',title='Example')])
        fake.Network=FakeNetwork;fake.Bing=fake.GoogleLens=fake.Tineye=fake.Yandex=FakeEngine;self_test=self
        with patch.dict(sys.modules,{'PicImageSearch':fake}):d=prov.search_provider('Google Lens',b'synthetic bytes')
        self.assertEqual(d[0]['title'],'Example');self.assertEqual(events[1][1]['search_type'],'exact_matches');self.assertEqual(events[2][1:3],('query.jpg',b'synthetic bytes'));self.assertFalse(Path(events[2][3]).exists());self.assertTrue(events[0][1]['verify_ssl'])

if __name__=='__main__':unittest.main(verbosity=2)
