"""Library reset tests: generated images and synthetic features only."""
import json, sqlite3, unittest, urllib.error
from pathlib import Path
from unittest.mock import patch
from test_organizer import Tests as Helpers, TEST_PASSWORD
from admin_auth import AdminAuth

CONFIRM={'confirm':'RESET DATABASE'}

class ResetTests(unittest.TestCase):
    setUp=Helpers.setUp; tearDown=Helpers.tearDown; photo=Helpers.photo; populate=Helpers.populate
    start_server=Helpers.start_server; request=Helpers.request; login=Helpers.login

    def test_reset_backup_and_rescan(self):
        self.populate(); a=self.lib.photos(0)[0]['id']; g=self.lib.overview()['groups'][0]['id']
        self.lib.edit({'action':'rename','person':g,'name':'Synthetic group'})
        self.lib.source_action({'action':'add','photo_id':a,'url':'https://example.org/source','note':'Test note'})
        self.lib.source_action({'action':'status','photo_id':a,'status':'searched'})
        self.lib.set_grouping({'threshold':73}); self.lib.set_cleanup({'enabled':True,'confirm':True})
        auth=AdminAuth(self.lib.db); auth.set_password(TEST_PASSWORD)
        with self.lib.write() as c:
            c.execute('INSERT INTO rejected VALUES (1,2)')
            c.execute("INSERT INTO web_source_runs(photo_id,provider,status) VALUES (?,'Bing','results')",(a,))
            c.execute("INSERT INTO web_source_results VALUES (?,'Bing','https://example.org/candidate','','','copy',1)",(a,))
            c.execute("INSERT INTO cleanup_files(path,sha,bytes,kind,reason) VALUES ('sample.png','x',1,'unreadable','test')")
        original={p:p.read_bytes() for p in self.folder.iterdir() if p.is_file()}
        r=self.lib.reset_library(CONFIRM); backup=Path(r['backup'])
        self.assertEqual(r['removed']['photos'],3); self.assertTrue(backup.is_file()); self.assertEqual(backup.stat().st_mode & 0o777,0o600)
        self.assertEqual(self.lib.overview()['photos'],0);self.assertEqual(self.lib.overview()['faces'],0)
        self.assertEqual(self.lib.overview()['groups'],[]);self.assertEqual(self.lib.overview()['grouping']['threshold'],73)
        self.assertFalse(self.lib.cleanup_enabled()); self.assertTrue(auth.configured()); self.assertTrue(auth.login('admin',TEST_PASSWORD)[0])
        with self.lib.connect() as c:
            for t in ('photos','faces','people','rejected','photo_sources','photo_research','web_source_runs','web_source_results','cleanup_files'):
                self.assertEqual(c.execute('SELECT COUNT(*) FROM '+t).fetchone()[0],0,t)
        with sqlite3.connect(backup) as c:
            self.assertEqual(c.execute('PRAGMA quick_check').fetchone()[0],'ok')
            self.assertEqual(c.execute('SELECT COUNT(*) FROM photos').fetchone()[0],3)
            self.assertEqual(c.execute('SELECT COUNT(*) FROM web_source_results').fetchone()[0],1)
            self.assertEqual(c.execute('SELECT name FROM people WHERE id=?',(g,)).fetchone()[0],'Synthetic group')
        self.assertEqual(original,{p:p.read_bytes() for p in original}); self.lib.scan()
        self.assertEqual(self.lib.overview()['photos'],3)

    def test_confirmation_scan_search_and_low_space(self):
        self.populate()
        for bad in ({},{'confirm':True},{'confirm':'RESET'}):
            with self.assertRaises(ValueError):self.lib.reset_library(bad)
        self.lib.status['running']=True
        with self.assertRaisesRegex(ValueError,'Stop the scan'):self.lib.reset_library(CONFIRM)
        self.lib.status['running']=False
        self.lib.provenance_lock.acquire()
        try:
            with self.assertRaisesRegex(ValueError,'search is running'):self.lib.reset_library(CONFIRM)
        finally:self.lib.provenance_lock.release()
        with patch('organizer.shutil.disk_usage') as usage:
            usage.return_value.free=0
            with self.assertRaisesRegex(ValueError,'free space'):self.lib.reset_library(CONFIRM)
        self.assertEqual(self.lib.overview()['photos'],3);self.assertFalse(list(self.root.glob('*.before-reset-*')))

    def test_trash_and_interrupted_file_guard(self):
        self.populate(); a=self.lib.photos(0)[0]['id']
        self.lib.file_action({'action':'trash','ids':[a],'confirm':True})
        with self.assertRaisesRegex(ValueError,'Trash'):self.lib.reset_library(CONFIRM)
        self.assertEqual(self.lib.list_files(trash=True)['total'],1)
        self.lib.file_action({'action':'restore','ids':[a]})
        with self.lib.write() as c:
            c.execute("INSERT INTO cleanup_files(path,sha,bytes,kind,reason,state) VALUES ('x','x',1,'corrupt','test','trash')")
        with self.assertRaisesRegex(ValueError,'Trash'):self.lib.reset_library(CONFIRM)
        with self.lib.write() as c:
            c.execute("UPDATE cleanup_files SET state='moving'")
        with self.assertRaisesRegex(ValueError,'Interrupted'):self.lib.reset_library(CONFIRM)
        self.assertEqual(self.lib.overview()['photos'],3)

    def test_backup_failure_leaves_catalog_unchanged(self):
        self.populate()
        with patch('organizer.os.fsync',side_effect=OSError('simulated disk failure')):
            with self.assertRaises(OSError):self.lib.reset_library(CONFIRM)
        self.assertEqual(self.lib.overview()['photos'],3);self.assertFalse(list(self.root.glob('*.before-reset-*')))

    def test_reset_requires_admin_and_origin_revokes_sessions(self):
        self.populate(); server,base=self.start_server(); route='/api/database/reset'
        with self.assertRaises(urllib.error.HTTPError) as err:self.request(base,route,CONFIRM)
        self.assertEqual(err.exception.code,401)
        cookie=self.login(base); second=self.login(base)
        with self.assertRaises(urllib.error.HTTPError) as err:self.request(base,route,CONFIRM,cookie,origin='http://other.example')
        self.assertEqual(err.exception.code,403)
        with self.request(base,route,CONFIRM,cookie) as r:self.assertTrue(json.load(r)['ok'])
        for token in (cookie,second):
            with self.assertRaises(urllib.error.HTTPError) as err:self.request(base,'/api/overview',cookie=token)
            self.assertEqual(err.exception.code,401)
        new=self.login(base)
        with self.request(base,'/api/overview',cookie=new) as r:self.assertEqual(json.load(r)['photos'],0)

    def test_reset_rejects_other_active_mutations(self):
        self.populate();server,base=self.start_server();cookie=self.login(base)
        with server.mutation_lock:server.active_posts+=1
        try:
            with self.assertRaises(urllib.error.HTTPError) as err:self.request(base,'/api/database/reset',CONFIRM,cookie)
            self.assertEqual(err.exception.code,503)
        finally:
            with server.mutation_lock:server.active_posts-=1
        self.assertEqual(self.lib.overview()['photos'],3)

if __name__=='__main__':unittest.main(verbosity=2)
