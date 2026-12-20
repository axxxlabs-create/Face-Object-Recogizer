import json, tempfile, unittest, urllib.error
from pathlib import Path
from organizer import Library
from test_organizer import SyntheticEngine, Tests as BaseTests

class ObjectReviewTests(unittest.TestCase):
    start_server=BaseTests.start_server
    request=BaseTests.request
    login=BaseTests.login
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        root=Path(tmp.name);folder=root/'photos';folder.mkdir()
        self.lib=Library(root/'db.sqlite',folder,SyntheticEngine())
        with self.lib.write() as c:
            c.execute("INSERT INTO photos(id,sha,filename,thumb,state) VALUES(1,'fixture','fixture.jpg',X'00','done')")
            for model in ('nanodet','yolox'):
                c.execute('INSERT INTO object_runs(photo_id,model,threshold) VALUES(1,?,35)',(model,))
                c.execute('INSERT INTO object_detections(photo_id,model,label,score,box) VALUES(1,?,\'cat\',.8,\'[0.1,0.2,0.3,0.4]\')',(model,))
    def row(self,model='nanodet'):
        return self.lib.object_review_list(model,'all')['rows'][0]
    def action(self,action,label=None,row=None):
        row=row or self.row()
        return self.lib.object_review_action(dict(id=row['id'],token=row['review_token'],action=action,label=label))
    def test_accept_and_reopen(self):
        self.assertEqual(self.lib.object_review_list('nanodet')['counts']['pending'],1)
        self.action('accept');self.assertEqual(self.row()['review_status'],'accepted');self.assertIsNotNone(self.row()['reviewed_at'])
        self.assertEqual(self.lib.object_review_list('nanodet','reviewed')['total'],1)
        self.assertEqual(self.lib.object_review_list('yolox')['total'],1)
        self.action('reopen');self.assertEqual(self.row()['review_status'],'pending');self.assertIsNone(self.row()['reviewed_at'])
    def test_correction_catalog_and_reject(self):
        self.action('correct','dog');r=self.row();self.assertEqual(r['label'],'dog');self.assertEqual(r['original_label'],'cat');self.assertEqual(r['score'],.8)
        self.assertEqual(self.lib.object_catalog('nanodet','cat')['count'],0)
        self.assertEqual(self.lib.object_catalog('nanodet','dog')['count'],1)
        self.assertEqual(self.lib.object_catalog('nanodet')['tags'],[{'label':'dog','photos':1}])
        self.action('accept');self.assertEqual(self.row()['review_status'],'corrected')
        self.action('reject');self.assertEqual(self.lib.object_catalog('nanodet','dog')['count'],0)
        self.assertEqual(self.lib.object_catalog('nanodet','__none__')['count'],1)
        self.assertEqual(self.lib.object_catalog('nanodet')['rows'][0]['detections'],[])
        self.assertEqual(self.lib.object_detail(1)['runs'][0]['detections'][0]['review_status'],'rejected')
        self.action('reopen');self.assertEqual(self.lib.object_catalog('nanodet','cat')['count'],1)
    def test_restart_move_trash_purge(self):
        self.action('correct','dog');self.lib=Library(self.lib.db,self.lib.folder,self.lib.engine)
        self.assertEqual(self.row()['label'],'dog')
        with self.lib.write() as c:c.execute("UPDATE photos SET filename='moved.jpg',trash_from='fixture.jpg' WHERE id=1")
        self.assertEqual(self.lib.object_review_list('nanodet','all')['total'],0)
        with self.lib.write() as c:c.execute('UPDATE photos SET trash_from=NULL WHERE id=1')
        self.assertEqual(self.row()['filename'],'moved.jpg');self.assertEqual(self.row()['review_status'],'corrected')
        with self.lib.write() as c:c.execute('DELETE FROM photos WHERE id=1')
        self.assertEqual(self.lib.object_review_list('nanodet','all')['total'],0)
    def test_stale_token_and_rescan_reused_id(self):
        r=self.row();self.action('accept',row=r)
        with self.assertRaisesRegex(ValueError,'changed'):self.action('reject',row=r)
        r=self.row()
        with self.lib.write() as c:
            c.execute("DELETE FROM object_runs WHERE photo_id=1 AND model='nanodet'")
            c.execute("INSERT INTO object_runs(photo_id,model,threshold) VALUES(1,'nanodet',35)")
            c.execute("INSERT INTO object_detections(id,photo_id,model,label,score,box) VALUES(?,1,'nanodet','dog',.9,'[0,0,1,1]')",(r['id'],))
        self.assertEqual(self.row()['review_status'],'pending')
        with self.assertRaisesRegex(ValueError,'changed'):self.action('reject',row=r)
    def test_validation_and_scan_guard(self):
        with self.assertRaises(ValueError):self.action('correct','unknown class')
        with self.assertRaises(ValueError):self.lib.object_review_list('bad')
        self.lib.object_status['running']=True
        with self.assertRaisesRegex(ValueError,'Stop'):self.action('accept')
    def test_legacy_schema_migration(self):
        with self.lib.write() as c:
            c.execute('DROP TRIGGER object_review_token');c.execute('DROP INDEX object_review_queue');c.execute('DROP INDEX object_effective_lookup')
            for col in ('review_token','reviewed_at','review_label','review_status'):c.execute('ALTER TABLE object_detections DROP COLUMN '+col)
        self.lib=Library(self.lib.db,self.lib.folder,self.lib.engine)
        self.assertEqual(self.row()['review_status'],'pending');self.assertEqual(len(self.row()['review_token']),32)
        self.action('accept');self.assertEqual(self.row()['review_status'],'accepted')
    def test_pagination_and_counts(self):
        with self.lib.write() as c:
            c.executemany("INSERT INTO object_detections(photo_id,model,label,score,box) VALUES(1,'nanodet','dog',.7,'[0,0,1,1]')",[()]*55)
        d=self.lib.object_review_list('nanodet');self.assertEqual(d['total'],56);self.assertEqual(len(d['rows']),50)
        self.assertEqual(len(self.lib.object_review_list('nanodet','pending',50)['rows']),6)
    def test_http_auth_and_action(self):
        _,base=self.start_server();path='/api/object-reviews';r=self.row();data=dict(id=r['id'],token=r['review_token'],action='accept')
        for payload in (None,data):
            with self.assertRaises(urllib.error.HTTPError) as e:self.request(base,path,payload)
            self.assertEqual(e.exception.code,401)
        cookie=self.login(base)
        with self.request(base,path,cookie=cookie) as res:self.assertEqual(json.load(res)['total'],1)
        with self.request(base,path,data,cookie=cookie) as res:self.assertEqual(json.load(res)['detection']['review_status'],'accepted')
        with self.assertRaises(urllib.error.HTTPError) as e:self.request(base,path,data,cookie=cookie)
        self.assertEqual(e.exception.code,400)
