"""SQLite concurrency regressions using generated fixtures only."""
import sqlite3, threading, unittest, json, urllib.error
from PIL import Image
from organizer import Library, DatabaseBusy
from test_organizer import SyntheticEngine, Tests as Helpers

class ConcurrencyTests(unittest.TestCase):
    setUp=Helpers.setUp; tearDown=Helpers.tearDown; photo=Helpers.photo; populate=Helpers.populate
    start_server=Helpers.start_server; request=Helpers.request; login=Helpers.login
    def test_wal_migration_and_reader(self):
        a,b=self.populate(); self.lib.edit({'action':'rename','person':a['id'],'name':'Test group'})
        before=self.lib.overview()
        with self.lib.connect() as c:
            self.assertEqual(c.execute('PRAGMA journal_mode=DELETE').fetchone()[0],'delete')
        self.lib=Library(self.lib.db,self.folder,SyntheticEngine()); self.assertEqual(self.lib.overview(),before)
        with self.lib.connect() as c:
            self.assertEqual(c.execute('PRAGMA journal_mode').fetchone()[0],'wal')
            c.execute('BEGIN'); c.execute('SELECT * FROM people').fetchall()
            self.lib.edit({'action':'rename','person':a['id'],'name':'Changed'})
            self.assertEqual(c.execute('SELECT name FROM people WHERE id=?',(a['id'],)).fetchone()[0],'Test group')
        self.assertEqual(self.lib.group_detail(a['id'])['person']['name'],'Changed')
    def test_import_and_edit_serialize(self):
        a,b=self.populate(); entered=threading.Event(); release=threading.Event(); done=threading.Event(); errors=[]
        original=self.lib.add_face
        def blocked(*args,**kwargs):
            entered.set()
            if not release.wait(5): raise RuntimeError('test timeout')
            return original(*args,**kwargs)
        self.lib.add_face=blocked; p=self.photo('new.png',(222,3,0))
        def importing():
            try: self.lib.import_photo(p)
            except Exception as e: errors.append(e)
        def editing():
            try: self.lib.edit({'action':'rename','person':a['id'],'name':'Edited'})
            except Exception as e: errors.append(e)
            finally: done.set()
        t1=threading.Thread(target=importing); t2=threading.Thread(target=editing); t1.start()
        try:
            self.assertTrue(entered.wait(3)); t2.start(); self.assertFalse(done.wait(.1)); self.assertEqual(self.lib.overview()['photos'],3)
        finally:
            release.set(); t1.join(5)
            if t2.ident: t2.join(5)
        self.assertFalse(t1.is_alive() or t2.is_alive()); self.assertEqual(errors,[])
        self.assertEqual(self.lib.overview()['photos'],4); self.assertEqual(self.lib.group_detail(a['id'])['person']['name'],'Edited')
    def test_external_writer_http_503(self):
        a,b=self.populate(); server,base=self.start_server(); cookie=self.login(base); self.lib.busy_timeout_ms=60
        other=sqlite3.connect(self.lib.db)
        try:
            with other:
                other.execute('BEGIN IMMEDIATE')
                with self.assertRaises(urllib.error.HTTPError) as err: self.request(base,'/api/edit',{'action':'rename','person':a['id'],'name':'Changed'},cookie)
                self.assertEqual(err.exception.code,503); self.assertIn('busy',json.load(err.exception)['error'].lower())
                self.assertEqual(self.lib.group_detail(a['id'])['person']['name'],'')
        finally: other.close()
        with self.request(base,'/api/edit',{'action':'rename','person':a['id'],'name':'Changed'},cookie) as r: self.assertEqual(r.status,200)
        self.assertEqual(self.lib.group_detail(a['id'])['person']['name'],'Changed')
    def test_rollback_and_lock_release(self):
        with self.assertRaises(RuntimeError):
            with self.lib.write() as c:
                c.execute('UPDATE config SET value="80" WHERE key="group_threshold"'); raise RuntimeError('test failure')
        self.assertEqual(self.lib.overview()['grouping']['threshold'],62); self.lib.set_grouping({'threshold':70})
        self.assertEqual(self.lib.overview()['grouping']['threshold'],70)
    def test_writer_wait_timeout(self):
        self.lib.writer_wait_seconds=.02
        with self.lib.write():
            with self.assertRaises(DatabaseBusy): self.lib.set_grouping({'threshold':80})
        self.lib.set_grouping({'threshold':75}); self.assertEqual(self.lib.overview()['grouping']['threshold'],75)
    def test_stop_scan_and_resume(self):
        for i in range(4): self.photo(f'{i}.png',(i+100,0,0))
        entered=threading.Event(); release=threading.Event(); finished=threading.Event(); orig=self.lib.import_photo; real_scan=self.lib.scan
        def delayed(p):
            entered.set()
            if not release.wait(5): raise RuntimeError('test timeout')
            return orig(p)
        def tracked():
            try: real_scan()
            finally: finished.set()
        self.lib.import_photo=delayed; self.lib.scan=tracked; self.lib.start_scan()
        try:
            self.assertTrue(entered.wait(3)); self.lib.stop_scan()
        finally:
            release.set(); self.assertTrue(finished.wait(5))
        self.assertFalse(self.lib.status['running']); self.assertEqual(self.lib.overview()['photos'],1); self.assertIn('stopped',self.lib.status['message'])
        self.lib.import_photo=orig; finished.clear(); self.lib.start_scan(); self.assertTrue(finished.wait(5)); self.assertEqual(self.lib.overview()['photos'],4)
    def test_scan_busy_stops_not_corrupt(self):
        self.photo('test.png',(255,0,0)); self.lib.busy_timeout_ms=50; other=sqlite3.connect(self.lib.db)
        try:
            with other:
                other.execute('BEGIN IMMEDIATE'); self.lib.scan()
        finally: other.close()
        self.assertEqual(self.lib.status['errors'],0); self.assertIn('Scan stopped',self.lib.status['message']); self.assertEqual(self.lib.overview()['photos'],0)
    def test_oversized_image_guard(self):
        old=Image.MAX_IMAGE_PIXELS
        try:
            self.photo('large.png',(255,0,0)); Image.MAX_IMAGE_PIXELS=100; self.lib.scan()
            self.assertEqual(self.lib.status['errors'],1); self.assertEqual(self.lib.overview()['photos'],0); self.assertTrue((self.folder/'large.png').exists())
        finally: Image.MAX_IMAGE_PIXELS=old

del Helpers
