import unittest, json, urllib.error
from pathlib import Path
from test_organizer import Tests as BaseTests
from organizer import Library, TRASH
from test_organizer import SyntheticEngine
from unittest.mock import patch

# Inherit setup/helpers, not the existing test methods.
class FileTests(unittest.TestCase):
    setUp=BaseTests.setUp; tearDown=BaseTests.tearDown; photo=BaseTests.photo; populate=BaseTests.populate
    start_server=BaseTests.start_server; request=BaseTests.request; login=BaseTests.login
    def setup_photos(self):
        self.populate()
        return {r['filename']:r['id'] for r in self.lib.photos(0)}
    def action(self, action, ids, **kw): return self.lib.file_action({'action':action,'ids':ids,**kw})
    def test_move_preserves_ids_and_assignments(self):
        ids=self.setup_photos(); a=ids['a.png']; before=self.lib.photo_detail(a)['faces']
        r=self.action('move',[a,ids['b.png']],destination='sorted/album')
        self.assertEqual(r['succeeded'],2); self.assertFalse((self.folder/'a.png').exists()); self.assertTrue((self.folder/'sorted/album/a.png').exists())
        self.assertEqual(self.lib.photo_detail(a)['photo']['filename'],'sorted/album/a.png');self.assertEqual(before,self.lib.photo_detail(a)['faces']);self.assertEqual(self.lib.overview()['photos'],3)
        self.assertFalse(self.lib.import_photo(self.folder/'sorted/album/a.png'))
    def test_trash_restore_keeps_names_and_ids(self):
        ids=self.setup_photos(); a=ids['a.png']; before=self.lib.photo_detail(a); g=before['faces'][0]['person_id']; self.lib.edit({'action':'rename','person':g,'name':'Test label'})
        self.assertEqual(self.action('trash',[a],confirm=True)['succeeded'],1)
        self.assertEqual(self.lib.overview()['photos'],2); self.assertEqual(len(self.lib.group_detail(g)['faces']),1)
        row=self.lib.list_files(trash=True)['rows'][0]; self.assertEqual(row['trash_from'],'a.png'); self.assertTrue((self.folder/row['filename']).is_file())
        self.lib.scan();self.assertEqual(self.lib.overview()['photos'],2)
        self.assertEqual(self.action('restore',[a])['succeeded'],1);self.assertTrue((self.folder/'a.png').is_file());self.assertEqual(self.lib.list_files(trash=True)['total'],0)
        self.assertEqual(self.lib.photo_detail(a)['faces'][0]['person_id'],g);self.assertEqual(self.lib.group_detail(g)['person']['name'],'Test label')
    def test_purge_cascades(self):
        ids=self.setup_photos(); a=ids['a.png']; b=ids['b.png']; g=self.lib.photo_detail(a)['faces'][0]['person_id']
        with self.assertRaises(ValueError):self.action('purge',[a],confirm='no')
        self.assertEqual(self.action('purge',[a],confirm='DELETE')['failed'],1)
        self.action('trash',[a,b],confirm=True); rows=self.lib.list_files(trash=True)['rows']; paths=[self.folder/r['filename'] for r in rows]
        self.assertEqual(self.action('purge',[a,b],confirm='DELETE')['succeeded'],2)
        self.assertFalse(any(p.exists() for p in paths));self.assertEqual(self.lib.list_files(trash=True)['total'],0)
        with self.lib.connect() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM faces WHERE photo_id IN (?,?)',(a,b)).fetchone()[0],0)
            self.assertIsNone(c.execute('SELECT 1 FROM people WHERE id=?',(g,)).fetchone())
    def test_collision_and_partial_success(self):
        ids=self.setup_photos(); (self.folder/'dest').mkdir(); p=self.folder/'dest/a.png'; p.write_bytes(b'existing')
        r=self.action('move',[ids['a.png'],ids['b.png']],destination='dest');self.assertEqual((r['succeeded'],r['failed']),(1,1));self.assertEqual(p.read_bytes(),b'existing');self.assertTrue((self.folder/'a.png').exists())
    def test_changed_source_refused(self):
        ids=self.setup_photos(); (self.folder/'a.png').write_bytes(b'changed')
        self.assertEqual(self.action('trash',[ids['a.png']],confirm=True)['failed'],1);self.assertTrue((self.folder/'a.png').exists())
    def test_escape_and_symlinks(self):
        ids=self.setup_photos(); (self.folder/'link').symlink_to(self.root,target_is_directory=True)
        for target in ('../outside','/tmp','link','a/../b',TRASH):
            with self.subTest(target=target),self.assertRaises(ValueError):self.action('move',[ids['a.png']],destination=target)
    def test_scan_blocks_actions(self):
        ids=self.setup_photos();self.lib.status['running']=True
        with self.assertRaises(ValueError):self.action('move',[ids['a.png']],destination='new')
    def test_interrupted_move_recovers(self):
        ids=self.setup_photos();a=ids['a.png']
        with patch.object(self.lib,'finish_file',side_effect=RuntimeError('simulated crash after rename')):
            self.assertEqual(self.action('move',[a],destination='dest')['failed'],1)
        self.assertTrue((self.folder/'dest/a.png').exists());self.assertEqual(self.lib.list_files()['pending'],1)
        self.lib=Library(self.root/'db.sqlite',self.folder,SyntheticEngine());self.assertEqual(self.lib.photo_detail(a)['photo']['filename'],'dest/a.png');self.assertEqual(self.lib.list_files()['pending'],0)
    def test_restore_collision(self):
        ids=self.setup_photos();a=ids['a.png'];self.action('trash',[a],confirm=True);(self.folder/'a.png').write_bytes(b'new file')
        self.assertEqual(self.action('restore',[a])['failed'],1);self.assertEqual((self.folder/'a.png').read_bytes(),b'new file');self.assertEqual(self.lib.list_files(trash=True)['total'],1)
    def test_file_http_auth_and_csrf(self):
        ids=self.setup_photos();s,base=self.start_server(); data={'action':'move','ids':[ids['a.png']],'destination':'new'}
        with self.assertRaises(urllib.error.HTTPError) as e:self.request(base,'/api/files',data)
        self.assertEqual(e.exception.code,401);cookie=self.login(base)
        with self.assertRaises(urllib.error.HTTPError) as e:self.request(base,'/api/files',data,cookie,origin='http://evil.example')
        self.assertEqual(e.exception.code,403)
        with self.request(base,'/api/files',data,cookie) as r:self.assertEqual(json.load(r)['succeeded'],1)
        with self.request(base,'/api/files',cookie=cookie) as r:self.assertEqual(json.load(r)['total'],3)

if __name__=='__main__':unittest.main(verbosity=2)
