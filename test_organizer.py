import tempfile, unittest, threading, urllib.request, urllib.error, json
from pathlib import Path
from PIL import Image
import numpy as np
from organizer import Library, Server, jpg
from admin_auth import AdminAuth, database_lock

TEST_PASSWORD="synthetic test password only"

class SyntheticEngine:
    # Non-biometric synthetic vectors exercise persistence and grouping logic only.
    def extract(self, im):
        rgb=im.getpixel((0,0)); v=np.array([1.,0.,0.] if rgb[0]>rgb[1] else [0.,1.,0.],dtype=np.float32)
        return [(jpg(im,(48,48)),v,[.1,.1,.8,.8])]

class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name); self.folder=self.root/'photos'; self.folder.mkdir()
        self.lib=Library(self.root/'db.sqlite',self.folder,SyntheticEngine())
    def tearDown(self): self.tmp.cleanup()
    def photo(self,name,color):
        p=self.folder/name; Image.new('RGB',(48,48),color).save(p); return p
    def populate(self):
        a=self.photo('a.png',(255,0,0)); b=self.photo('b.png',(240,10,0)); c=self.photo('c.png',(0,255,0))
        for p in (a,b,c): self.assertTrue(self.lib.import_photo(p))
        self.assertFalse(self.lib.import_photo(a)); return self.lib.overview()['groups']
    def test_group_and_duplicate(self):
        g=self.populate(); self.assertEqual([x['count'] for x in g],[2,1]); self.assertEqual(self.lib.overview()['photos'],3)
        self.assertEqual(self.lib.overview()['faces'],3)
    def test_naming_merge_and_correction(self):
        a,b=self.populate(); aid,bid=a['id'],b['id']; self.lib.edit({'action':'rename','person':aid,'name':'Private label'})
        self.assertTrue(self.lib.import_photo(self.photo('d.png',(220,20,0))))
        self.assertEqual(self.lib.group_detail(aid)['person']['name'],'Private label'); self.assertEqual(len(self.lib.group_detail(aid)['faces']),2)
        self.lib.edit({'action':'merge','source':bid,'target':aid}); self.assertEqual(len(self.lib.group_detail(aid)['faces']),3)
        fid=self.lib.group_detail(aid)['faces'][0]['id']; self.lib.edit({'action':'remove','faces':[fid]}); self.assertEqual(self.lib.overview()['ungrouped'],1)
        self.lib.edit({'action':'split','faces':[fid]}); self.assertEqual(self.lib.overview()['ungrouped'],0)
        self.assertEqual(len(list(self.folder.glob('*.png'))),4)
    def test_move_cover_hide(self):
        a,b=self.populate(); f=self.lib.group_detail(a['id'])['faces'][0]['id']
        self.lib.edit({'action':'cover','person':a['id'],'face':f}); self.assertEqual(self.lib.group_detail(a['id'])['person']['cover'],f)
        self.lib.edit({'action':'move','target':b['id'],'faces':[f]}); self.assertIsNone(self.lib.group_detail(a['id'])['person']['cover'])
        self.lib.edit({'action':'hide','person':b['id']}); self.assertEqual(self.lib.group_detail(b['id'])['person']['hidden'],1)
    def test_bad_selection_atomic(self):
        a,b=self.populate(); f=self.lib.group_detail(a['id'])['faces'][0]['id']
        with self.assertRaises(ValueError): self.lib.edit({'action':'move','target':b['id'],'faces':[f,999999]})
        self.assertEqual(len(self.lib.group_detail(a['id'])['faces']),2)
    def start_server(self):
        auth=AdminAuth(self.lib.db)
        if not auth.configured(): auth.set_password(TEST_PASSWORD)
        s=Server(('127.0.0.1',0),self.lib)
        t=threading.Thread(target=s.serve_forever,daemon=True);t.start()
        self.addCleanup(lambda: (s.shutdown(),s.server_close(),t.join()))
        return s,f'http://127.0.0.1:{s.server_port}'
    def request(self,base,path,data=None,cookie=None,origin=None):
        headers={}
        if cookie: headers['Cookie']=cookie
        if data is not None: headers.update({'Content-Type':'application/json','X-Organizer':'1','Origin':origin or base})
        return urllib.request.urlopen(urllib.request.Request(base+path,headers=headers,data=None if data is None else json.dumps(data).encode()))
    def login(self,base,password=TEST_PASSWORD,username='admin'):
        with self.request(base,'/api/login',{'username':username,'password':password}) as r:
            self.assertEqual(r.status,200)
            header=r.headers['Set-Cookie']
            self.assertIn('HttpOnly',header);self.assertIn('SameSite=Strict',header)
            return header.split(';',1)[0]
    def test_http_auth(self):
        s,base=self.start_server()
        with self.request(base,'/') as r:
            self.assertTrue(r.geturl().endswith('/login'));self.assertIn(b'Admin sign in',r.read())
        for path in ('/api/overview','/api/photos','/api/group?id=1','/api/review','/thumb/photo/1','/thumb/face/1','/app.js'):
            with self.assertRaises(urllib.error.HTTPError) as err: self.request(base,path)
            self.assertEqual(err.exception.code,401)
        # Old token URLs and old session cookies no longer grant access.
        with self.request(base,'/?token=old-token') as r:self.assertTrue(r.geturl().endswith('/login'))
        with self.assertRaises(urllib.error.HTTPError) as err:self.request(base,'/api/overview',cookie='organizer=old-token')
        self.assertEqual(err.exception.code,401)
        cookie=self.login(base)
        with self.request(base,'/api/overview',cookie=cookie) as r:self.assertEqual(json.load(r)['photos'],0)
        req=urllib.request.Request(base+'/api/scan',data=b'{}',headers={'Cookie':cookie})
        with self.assertRaises(urllib.error.HTTPError) as err:urllib.request.urlopen(req)
        self.assertEqual(err.exception.code,403)
        with self.request(base,'/api/logout',{},cookie) as r:self.assertIn('Max-Age=0',r.headers['Set-Cookie'])
        with self.assertRaises(urllib.error.HTTPError) as err:self.request(base,'/api/overview',cookie=cookie)
        self.assertEqual(err.exception.code,401)
    def test_training_guide_auth_and_links(self):
        s,base=self.start_server()
        with self.request(base,'/training-guide.html') as r:self.assertTrue(r.geturl().endswith('/login'))
        for path in ('/training-guide.css','/annotations.js'):
            with self.assertRaises(urllib.error.HTTPError) as e:self.request(base,path)
            self.assertEqual(e.exception.code,401)
        cookie=self.login(base)
        for path,expected in (('/training-guide.html',b'Complete practical guide'),('/training-guide.css',b'.guide-header'),('/annotations.js',b'annotationProjection'),('/training.js',b'/training-guide.html'),('/',b'/annotations.js')):
            with self.request(base,path,cookie=cookie) as r:
                self.assertEqual(r.status,200);self.assertIn(expected,r.read());self.assertIn("default-src 'self'",r.headers['Content-Security-Policy'])
    def test_model_registry_auth_and_inventory(self):
        _,base=self.start_server()
        with self.request(base,'/models.html') as r:self.assertTrue(r.geturl().endswith('/login'))
        with self.assertRaises(urllib.error.HTTPError) as e:self.request(base,'/api/model-registry')
        self.assertEqual(e.exception.code,401)
        cookie=self.login(base)
        with self.request(base,'/api/model-registry',cookie=cookie) as r:
            data=json.load(r);self.assertEqual({x['key'] for x in data['builtins']},{'nanodet','yolox'});self.assertEqual(data['custom'],[])
        with self.request(base,'/models.html',cookie=cookie) as r:self.assertIn(b'/models.js',r.read())

    def test_about_auth_and_links(self):
        s,base=self.start_server()
        for path in ('/about','/about.html'):
            with self.request(base,path) as r:
                self.assertTrue(r.geturl().endswith('/login'))
                self.assertNotIn(b'axxxlabs@gmail.com',r.read())
        cookie=self.login(base)
        for path in ('/about','/about.html'):
            with self.request(base,path,cookie=cookie) as r:
                self.assertTrue(r.geturl().endswith('/about.html'))
                self.assertEqual(r.status,200)
                self.assertIn('text/html',r.headers['Content-Type'])
                self.assertIn("default-src 'self'",r.headers['Content-Security-Policy'])
                self.assertEqual(r.headers['Cache-Control'],'no-store')
                html=r.read()
                for item in (b'Sean Ax',b'mailto:axxxlabs@gmail.com',b'Orange County (OC), California',('Version '+__import__('po_cli').VERSION).encode(),b'/training-guide.html',b'href="/"'):
                    self.assertIn(item,html)
        for path in ('/','/training-guide.html'):
            with self.request(base,path,cookie=cookie) as r:
                self.assertIn(b'href="/about.html"',r.read())
        with self.request(base,'/training-guide.css',cookie=cookie) as r:
            self.assertIn(b'.panel dl',r.read())

    def test_requirements_auth_and_links(self):
        _,base=self.start_server()
        with self.request(base,'/requirements.html') as r:
            self.assertTrue(r.geturl().endswith('/login'))
        cookie=self.login(base)
        with self.request(base,'/requirements.html',cookie=cookie) as r:
            self.assertIn(b'people-organizer check',r.read())
            self.assertEqual(r.headers['Cache-Control'],'no-store')
        for path in ('/','/about.html','/training-guide.html'):
            with self.request(base,path,cookie=cookie) as r:
                self.assertIn(b'href="/requirements.html"',r.read())

    def test_login_throttling_and_csrf(self):
        s,base=self.start_server()
        with self.assertRaises(urllib.error.HTTPError) as err:self.request(base,'/api/login',{'username':'admin','password':TEST_PASSWORD},origin='http://evil.example')
        self.assertEqual(err.exception.code,403)
        for i in range(5):
            with self.assertRaises(urllib.error.HTTPError) as err:self.login(base,'wrong password')
            self.assertEqual(err.exception.code,401)
        with self.assertRaises(urllib.error.HTTPError) as err:self.login(base)
        self.assertEqual(err.exception.code,429);self.assertIn('Retry-After',err.exception.headers)
    def test_credentials_persist_and_reset_preserves_library(self):
        self.populate();self.lib.set_grouping({'threshold':80});before=self.lib.overview()
        auth=AdminAuth(self.lib.db);auth.set_password(TEST_PASSWORD)
        with auth.connect() as c:
            salt,digest,iterations=c.execute('SELECT salt,digest,iterations FROM po_admin_credentials').fetchone()
            self.assertEqual(len(salt),32);self.assertEqual(len(digest),32);self.assertGreaterEqual(iterations,600000)
        token,_=auth.login('admin',TEST_PASSWORD);self.assertTrue(auth.authorized(token))
        fresh=AdminAuth(self.lib.db);self.assertFalse(fresh.authorized(token));self.assertTrue(fresh.login('admin',TEST_PASSWORD)[0])
        auth.set_password('another synthetic password')
        self.assertFalse(auth.authorized(token));self.assertIsNone(auth.login('admin',TEST_PASSWORD)[0]);self.assertTrue(auth.login('admin','another synthetic password')[0])
        self.assertEqual(self.lib.overview(),before)
        with self.assertRaises(ValueError):auth.set_password('short')
    def test_expired_session(self):
        import time
        auth=AdminAuth(self.lib.db);auth.set_password(TEST_PASSWORD)
        token,_=auth.login('admin',TEST_PASSWORD)
        auth.sessions[auth.token_key(token)]=time.monotonic()-1
        self.assertFalse(auth.authorized(token))
    def test_database_instance_lock(self):
        with database_lock(self.lib.db):
            with self.assertRaises(ValueError):
                with database_lock(self.lib.db): pass
        with database_lock(self.lib.db): pass
    def add_vector(self,v):
        with self.lib.connect() as c:
            n=c.execute('SELECT COUNT(*) FROM photos').fetchone()[0]
            pid=c.execute('INSERT INTO photos(sha,filename,thumb,state) VALUES(?,?,?,?)',(f'synthetic-{n}',f'synthetic-{n}.jpg',b'test','done')).lastrowid
            fid=self.lib.add_face(c,pid,b'test',v,[.1,.1,.8,.8])
            return c.execute('SELECT person_id FROM faces WHERE id=?',(fid,)).fetchone()[0]
    def test_threshold_changes_future_grouping_and_persists(self):
        self.assertEqual(self.lib.overview()['grouping']['threshold'],62)
        a=self.add_vector([1,0,0]); before=self.lib.overview()['groups']
        self.lib.set_grouping({'threshold':85})
        self.assertEqual(before,self.lib.overview()['groups'])
        b=self.add_vector([.70,np.sqrt(1-.70**2),0]); self.assertNotEqual(a,b)
        self.lib.set_grouping({'threshold':55})
        self.lib=Library(self.root/'db.sqlite',self.folder,SyntheticEngine())
        self.assertEqual(self.lib.overview()['grouping']['threshold'],55)
        # Similarity .60 to group A and .42 to B: allowed only at the lower setting.
        self.assertEqual(self.add_vector([.60,0,.80]),a)
        self.assertEqual(len(self.lib.overview()['groups']),2)
    def test_invalid_settings_do_not_change_database(self):
        for v in (49,91,True,62.5,'62',None):
            with self.subTest(value=v):
                with self.assertRaises(ValueError):self.lib.set_grouping({'threshold':v})
        with self.assertRaises(ValueError):self.lib.set_grouping([])
        self.assertEqual(self.lib.overview()['grouping']['threshold'],62)
    def test_ambiguity_and_named_groups_remain_protected(self):
        self.lib.set_grouping({'threshold':50})
        a=self.add_vector([1,0,0]); b=self.add_vector([0,1,0])
        c=self.add_vector([1,1,0]); self.assertNotIn(c,(a,b))
        self.lib.edit({'action':'rename','person':a,'name':'Private label'})
        self.lib.edit({'action':'hide','person':c})
        self.assertNotIn(self.add_vector([1,0,0]),(a,c))
        self.assertEqual(len(self.lib.group_detail(a)['faces']),1)
    def test_grouping_http(self):
        s,base=self.start_server();cookie=self.login(base)
        with self.assertRaises(urllib.error.HTTPError) as e:self.request(base,'/api/grouping',{'threshold':70})
        self.assertEqual(e.exception.code,401)
        with self.assertRaises(urllib.error.HTTPError) as e:self.request(base,'/api/grouping',{'threshold':95},cookie)
        self.assertEqual(e.exception.code,400)
        with self.request(base,'/api/grouping',{'threshold':75},cookie) as r:self.assertEqual(json.load(r)['threshold'],75)
        with self.request(base,'/api/overview',cookie=cookie) as r:self.assertEqual(json.load(r)['grouping']['threshold'],75)
    def test_legacy_database_gets_default_setting(self):
        a,b=self.populate();before=self.lib.overview()['groups']
        with self.lib.connect() as c:c.execute('DELETE FROM config WHERE key=?',('group_threshold',))
        self.lib=Library(self.root/'db.sqlite',self.folder,SyntheticEngine())
        self.assertEqual(self.lib.overview()['grouping']['threshold'],62)
        self.assertEqual(self.lib.overview()['groups'],before)
    def test_outside_and_corrupt(self):
        p=self.root/'outside.png'; Image.new('RGB',(10,10)).save(p)
        with self.assertRaises(ValueError):self.lib.import_photo(p)
        bad=self.folder/'bad.png'; bad.write_bytes(b'not an image')
        with self.assertRaises(Exception):self.lib.import_photo(bad)
        self.assertEqual(self.lib.overview()['photos'],0)

if __name__=='__main__': unittest.main(verbosity=2)
