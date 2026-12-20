"""Regression coverage for user-entered provenance metadata and status."""
import unittest, json, urllib.error, io
from PIL import Image
from organizer import Library
import test_sources as ts
from test_organizer import SyntheticEngine

class ResearchTests(unittest.TestCase):
    setUp=ts.SourceTests.setUp; tearDown=ts.SourceTests.tearDown; photo=ts.SourceTests.photo; populate=ts.SourceTests.populate
    setup_photo=ts.SourceTests.setup_photo; start_server=ts.SourceTests.start_server; request=ts.SourceTests.request; login=ts.SourceTests.login
    def save_status(self,pid,status):
        return self.lib.source_action({'action':'status','photo_id':pid,'status':status})
    def test_metadata_and_status_survive_file_actions(self):
        pid=self.setup_photo(); self.assertEqual(self.lib.photo_detail(pid)['research']['status'],'unsearched')
        self.lib.source_action({'action':'add','photo_id':pid,'url':'https://example.org/image','title':'Publication','provider':'TinEye','note':'Possible match'})
        self.save_status(pid,'probable_source')
        self.lib.file_action({'action':'move','ids':[pid],'destination':'sorted'})
        self.lib=Library(self.root/'db.sqlite',self.folder,SyntheticEngine())
        detail=self.lib.photo_detail(pid)
        self.assertEqual(detail['research']['status'],'probable_source');self.assertEqual(detail['sources'][0]['title'],'Publication');self.assertEqual(detail['sources'][0]['provider'],'TinEye')
        self.lib.file_action({'action':'trash','ids':[pid],'confirm':True})
        with self.assertRaises(ValueError): self.save_status(pid,'confirmed_source')
        self.lib.file_action({'action':'restore','ids':[pid]})
        self.assertEqual(self.lib.photo_detail(pid)['research']['status'],'probable_source')
        self.lib.file_action({'action':'trash','ids':[pid],'confirm':True}); self.lib.file_action({'action':'purge','ids':[pid],'confirm':'DELETE'})
        with self.lib.connect() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM photo_research WHERE photo_id=?',(pid,)).fetchone()[0],0)
    def test_existing_source_rows_migrate(self):
        pid=self.setup_photo()
        with self.lib.connect() as c:
            c.execute('DROP TABLE photo_sources'); c.execute('DROP TABLE photo_research')
            c.execute("CREATE TABLE photo_sources(id INTEGER PRIMARY KEY,photo_id INTEGER NOT NULL REFERENCES photos(id) ON DELETE CASCADE,url TEXT NOT NULL,note TEXT NOT NULL DEFAULT '',UNIQUE(photo_id,url))")
            c.execute('INSERT INTO photo_sources VALUES(123,?,?,?)',(pid,'https://example.org','Old note'))
        self.lib=Library(self.root/'db.sqlite',self.folder,SyntheticEngine())
        d=self.lib.photo_detail(pid);self.assertEqual(d['sources'][0],{'id':123,'url':'https://example.org','note':'Old note','title':'','provider':'','credit':'','caption':'','metadata':''});self.assertEqual(d['research']['status'],'unsearched')
    def test_reject_bad_values(self):
        pid=self.setup_photo()
        for status in ('verified',[],None,1):
            with self.subTest(status=status),self.assertRaises(ValueError):self.save_status(pid,status)
        for extra in ({'provider':'unknown'},{'title':'x'*241},{'title':[]},{'provider':[]}):
            with self.subTest(extra=extra),self.assertRaises(ValueError):self.lib.source_action({'action':'add','photo_id':pid,'url':'https://example.org',**extra})
    def test_http_auth_origin_and_preview(self):
        pid=self.setup_photo(); _,base=self.start_server();route='/api/sources';data={'action':'status','photo_id':pid,'status':'searched'}
        with self.assertRaises(urllib.error.HTTPError) as e:self.request(base,route,data)
        self.assertEqual(e.exception.code,401);cookie=self.login(base)
        with self.assertRaises(urllib.error.HTTPError) as e:self.request(base,route,data,cookie,origin='https://evil.example')
        self.assertEqual(e.exception.code,403)
        with self.request(base,route,data,cookie) as r:self.assertTrue(json.load(r)['ok'])
        with self.request(base,'/api/photo?id='+str(pid),cookie=cookie) as r:self.assertEqual(json.load(r)['research']['status'],'searched')
        with self.request(base,'/search-image?id='+str(pid),cookie=cookie) as r:
            im=Image.open(io.BytesIO(r.read()));self.assertEqual(im.format,'JPEG');self.assertLessEqual(max(im.size),800);self.assertFalse(im.getexif())

if __name__=='__main__': unittest.main(verbosity=2)
