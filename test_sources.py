import json, unittest, urllib.error
from test_organizer import Tests as BaseTests, SyntheticEngine
from organizer import Library

class SourceTests(unittest.TestCase):
    setUp=BaseTests.setUp;tearDown=BaseTests.tearDown;photo=BaseTests.photo;populate=BaseTests.populate
    start_server=BaseTests.start_server;request=BaseTests.request;login=BaseTests.login
    def setup_photo(self):
        self.populate();return next(x['id'] for x in self.lib.photos(0) if x['filename']=='a.png')
    def add(self,pid,url='https://example.org/photo',note='Original publication'):
        return self.lib.source_action({'action':'add','photo_id':pid,'url':url,'note':note})
    def test_persist_move_restore_purge(self):
        pid=self.setup_photo();before=self.lib.photo_detail(pid)['faces'];self.add(pid);self.add(pid,note='Updated');self.add(pid,'https://example.org/other')
        self.assertEqual(len(self.lib.photo_detail(pid)['sources']),2)
        self.assertEqual(self.lib.file_action({'action':'move','ids':[pid],'destination':'sorted'})['succeeded'],1)
        self.lib=Library(self.root/'db.sqlite',self.folder,SyntheticEngine())
        detail=self.lib.photo_detail(pid);self.assertEqual(detail['faces'],before);self.assertEqual(detail['photo']['filename'],'sorted/a.png');self.assertEqual(len(detail['sources']),2)
        self.lib.file_action({'action':'trash','ids':[pid],'confirm':True});self.assertEqual(len(self.lib.photo_detail(pid)['sources']),2)
        with self.assertRaises(ValueError):self.add(pid)
        self.lib.file_action({'action':'restore','ids':[pid]});self.assertEqual(len(self.lib.photo_detail(pid)['sources']),2)
        self.lib.file_action({'action':'trash','ids':[pid],'confirm':True});self.lib.file_action({'action':'purge','ids':[pid],'confirm':'DELETE'})
        with self.lib.connect() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM photo_sources WHERE photo_id=?',(pid,)).fetchone()[0],0)
    def test_publication_evidence(self):
        pid=self.setup_photo()
        self.lib.source_action(dict(action='add',photo_id=pid,url='https://example.org/photo',credit='Published credit',caption='Original caption'))
        self.lib=Library(self.root/'db.sqlite',self.folder,SyntheticEngine())
        row=self.lib.photo_detail(pid)['sources'][0]
        self.assertEqual(row['credit'],'Published credit')
        self.assertEqual(row['caption'],'Original caption')
        with self.assertRaises(ValueError):
            self.lib.source_action(dict(action='add',photo_id=pid,url='https://example.org/photo',credit='x'*241))
    def test_validate_and_remove(self):
        pid=self.setup_photo()
        for url in ['javascript:alert(1)','data:text/html,hi','file:///etc/passwd','https://user:pass@example.org','https://exa mple.org','https://example.org:bad','https://example.org\\evil','https://example.org/\nx','https://','//example.org','']:
            with self.subTest(url=url), self.assertRaises(ValueError):self.add(pid,url)
        self.add(pid);sid=self.lib.photo_detail(pid)['sources'][0]['id'];other=next(x['id'] for x in self.lib.photos(0) if x['id']!=pid)
        self.lib.source_action({'action':'remove','photo_id':other,'source_id':sid});self.assertEqual(len(self.lib.photo_detail(pid)['sources']),1)
        self.lib.source_action({'action':'remove','photo_id':pid,'source_id':sid});self.assertEqual(self.lib.photo_detail(pid)['sources'],[])
    def test_migrate_old_database(self):
        pid=self.setup_photo();before=self.lib.photo_detail(pid)['faces']
        with self.lib.connect() as c:c.execute('DROP TABLE photo_sources')
        self.lib=Library(self.root/'db.sqlite',self.folder,SyntheticEngine());self.assertEqual(self.lib.photo_detail(pid)['faces'],before);self.add(pid)
    def test_http_auth_download_and_save(self):
        pid=self.setup_photo();s,base=self.start_server();route='/search-image?id='+str(pid);data={'action':'add','photo_id':pid,'url':'https://example.org','note':'A caption'}
        for path,body in [(route,None),('/api/sources',data)]:
            with self.assertRaises(urllib.error.HTTPError) as e:self.request(base,path,body)
            self.assertEqual(e.exception.code,401)
        cookie=self.login(base)
        with self.assertRaises(urllib.error.HTTPError) as e:self.request(base,'/api/sources',data,cookie,origin='https://evil.example')
        self.assertEqual(e.exception.code,403)
        with self.request(base,'/api/sources',data,cookie) as r:self.assertTrue(json.load(r)['ok'])
        with self.request(base,route,cookie=cookie) as r:
            self.assertEqual(r.headers['Content-Type'],'image/jpeg');self.assertIn('attachment',r.headers['Content-Disposition']);self.assertEqual(r.read(),self.lib.thumb('photo',pid))
        self.lib.file_action({'action':'trash','ids':[pid],'confirm':True})
        with self.assertRaises(urllib.error.HTTPError) as e:self.request(base,route,cookie=cookie)
        self.assertEqual(e.exception.code,404)
if __name__=='__main__':unittest.main(verbosity=2)
