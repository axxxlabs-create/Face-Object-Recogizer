"""Pending review counts using only synthetic vectors and private test databases."""
import json, tempfile, unittest, urllib.error
from pathlib import Path
import numpy as np
import test_organizer as base
from organizer import Library
from admin_auth import AdminAuth

class ReviewCountTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder=Path(self.tmp.name)/'photos'; self.folder.mkdir()
        self.lib=Library(Path(self.tmp.name)/'db.sqlite',self.folder,base.SyntheticEngine())
    start_server=base.Tests.start_server
    request=base.Tests.request
    login=base.Tests.login
    def add_groups(self,n):
        out=[]
        with self.lib.write() as c:
            for i in range(n):
                pid=c.execute("INSERT INTO people(name) VALUES('')").lastrowid
                ph=c.execute('INSERT INTO photos(sha,filename,thumb,state) VALUES(?,?,?,?)',(f'fixture-{pid}',f'{pid}.png',b'x','done')).lastrowid
                c.execute('INSERT INTO faces(photo_id,person_id,thumb,embedding,box) VALUES(?,?,?,?,?)',(ph,pid,b'x',np.array([1.,0.,0.],np.float32).tobytes(),'[]'))
                out.append((pid,ph))
        return out
    def test_empty_and_legacy_response(self):
        self.assertEqual(self.lib.review(),[])
        self.assertEqual(self.lib.review_report(False),{'pending':0,'groups_considered':0,'visible_groups':0,'display_limit':80})
    def test_full_count_above_display_limit(self):
        self.add_groups(14)
        r=self.lib.review_report()
        self.assertEqual(r['pending'],91)
        self.assertEqual(len(r['pairs']),80)
        self.assertEqual(r['pairs'],self.lib.review())
        self.assertEqual(self.lib.review_report(False),{k:v for k,v in r.items() if k!='pairs'})
    def test_scope_limit(self):
        self.add_groups(251)
        r=self.lib.review_report(False)
        self.assertEqual(r['visible_groups'],251)
        self.assertEqual(r['groups_considered'],250)
        self.assertEqual(r['pending'],250*249//2)
    def test_decisions_hide_and_restore(self):
        a,b,c,d=self.add_groups(4)
        self.assertEqual(self.lib.review_report(False)['pending'],6)
        self.lib.edit({'action':'different','source':a[0],'target':b[0]})
        self.assertEqual(self.lib.review_report(False)['pending'],5)
        self.lib.edit({'action':'hide','person':c[0]})
        self.assertEqual(self.lib.review_report(False)['pending'],2)
        self.lib.edit({'action':'hide','person':c[0]})
        self.lib.edit({'action':'merge','source':a[0],'target':d[0]})
        self.assertEqual(self.lib.review_report(False)['pending'],3)
        self.lib.edit({'action':'rename','person':b[0],'name':'Fixture B'})
        self.lib.edit({'action':'rename','person':c[0],'name':'Fixture C'})
        self.assertEqual(self.lib.review_report(False)['pending'],2)
        with self.lib.write() as db: db.execute('UPDATE photos SET trash_from=filename WHERE id=?',(d[1],))
        # The merged group still contains the active photo from A.
        self.assertEqual(self.lib.review_report(False)['pending'],2)
        with self.lib.write() as db: db.execute('UPDATE photos SET trash_from=filename WHERE id=?',(a[1],))
        self.assertEqual(self.lib.review_report(False)['pending'],0)
        with self.lib.write() as db: db.execute('UPDATE photos SET trash_from=NULL')
        self.assertEqual(self.lib.review_report(False)['pending'],2)
    def test_auth_and_response_shapes(self):
        self.add_groups(3)
        _,url=self.start_server()
        for suffix in ('','?count=1','?summary=1'):
            with self.assertRaises(urllib.error.HTTPError) as e:self.request(url,'/api/review'+suffix)
            self.assertEqual(e.exception.code,401)
        cookie=self.login(url)
        with self.request(url,'/api/review?count=1',cookie=cookie) as r:
            d=json.load(r);self.assertEqual(d['pending'],3);self.assertNotIn('pairs',d)
        with self.request(url,'/api/review?summary=1',cookie=cookie) as r:
            d=json.load(r);self.assertEqual(d['pending'],3);self.assertEqual(len(d['pairs']),3)
        with self.request(url,'/api/review',cookie=cookie) as r:self.assertEqual(len(json.load(r)),3)
