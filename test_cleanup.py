"""Cleanup regressions using synthetic images and damaged fixture bytes only."""
import json, shutil, unittest, urllib.error
from unittest.mock import patch
from PIL import Image
from organizer import Library
from test_organizer import SyntheticEngine, Tests as Helpers

class CleanupTests(unittest.TestCase):
    setUp=Helpers.setUp; tearDown=Helpers.tearDown; photo=Helpers.photo
    start_server=Helpers.start_server; request=Helpers.request; login=Helpers.login
    def copies(self):
        p=self.photo('original.png',(255,0,0));self.lib.import_photo(p)
        q=self.folder/'original (1).png';shutil.copyfile(p,q)
        self.assertFalse(self.lib.import_photo(q));return p,q,self.lib.cleanup_list('duplicate')['rows'][0]
    def action(self,action,item,**kwargs):
        return self.lib.cleanup_action({'action':action,'ids':[item['id']],**kwargs})
    def damaged(self,name='damaged.jpg'):
        p=self.folder/name;Image.new('RGB',(100,100),'red').save(p,'JPEG');p.write_bytes(p.read_bytes()[:-20]);return p
    def test_duplicate_index_and_repeat_scan(self):
        p,q,r=self.copies();self.lib.import_photo(q);self.lib.import_photo(p)
        self.assertEqual(self.lib.cleanup_list()['total'],1);self.assertEqual(r['keeper_path'],p.name);self.assertEqual(self.lib.overview()['photos'],1)
        self.assertEqual(self.lib.cleanup_list('duplicate')['counts']['duplicate'],1)
    def test_duplicate_trash_restore_and_purge(self):
        p,q,r=self.copies();group=self.lib.overview()['groups'][0];self.lib.edit({'action':'rename','person':group['id'],'name':'Private'})
        self.assertEqual(self.action('trash',r,confirm=True)['succeeded'],1);self.assertFalse(q.exists());self.assertTrue(p.exists())
        item=self.lib.cleanup_list('trash')['rows'][0];self.assertTrue((self.folder/item['trash_path']).exists())
        self.assertEqual(self.action('restore',item)['succeeded'],1);self.assertEqual(p.read_bytes(),q.read_bytes());self.assertEqual(self.lib.cleanup_list('trash')['total'],0)
        self.lib.import_photo(q);r=self.lib.cleanup_list()['rows'][0];self.action('trash',r,confirm=True)
        with self.assertRaises(ValueError):self.action('purge',r,confirm='no')
        self.assertEqual(self.action('purge',r,confirm='DELETE')['succeeded'],1)
        self.assertEqual(self.lib.group_detail(group['id'])['person']['name'],'Private');self.assertEqual(self.lib.overview()['photos'],1)
    def test_missing_or_changed_keeper_protects_copy(self):
        p,q,r=self.copies();p.unlink();self.assertEqual(self.action('trash',r,confirm=True)['failed'],1);self.assertTrue(q.exists())
        p.write_bytes(b'changed');self.assertEqual(self.action('trash',r,confirm=True)['failed'],1);self.assertTrue(q.exists())
    def test_moved_keeper_and_purge_guard(self):
        p,q,r=self.copies();self.lib.file_action({'action':'move','ids':[r['keeper_id']],'destination':'sorted'})
        self.assertEqual(self.lib.cleanup_list()['rows'][0]['keeper_path'],'sorted/original.png')
        self.assertEqual(self.action('trash',r,confirm=True)['succeeded'],1)
        self.lib.file_action({'action':'trash','ids':[r['keeper_id']],'confirm':True})
        self.assertEqual(self.action('purge',r,confirm='DELETE')['failed'],1)
    def test_changed_candidate_and_symlink(self):
        p,q,r=self.copies();q.write_bytes(b'changed');self.assertEqual(self.action('trash',r,confirm=True)['failed'],1);self.assertEqual(q.read_bytes(),b'changed')
        q.unlink();q.symlink_to(p);self.assertEqual(self.action('trash',r,confirm=True)['failed'],1);self.assertTrue(p.exists())
    def test_corrupt_review_default_and_opt_in(self):
        p=self.damaged();self.assertFalse(self.lib.cleanup_enabled());self.lib.scan();self.assertTrue(p.exists());self.assertEqual(self.lib.cleanup_list('corrupt')['total'],1)
        with self.assertRaises(ValueError):self.lib.set_cleanup({'enabled':True})
        self.lib.set_cleanup({'enabled':True,'confirm':True});self.lib=Library(self.lib.db,self.folder,SyntheticEngine());self.assertTrue(self.lib.cleanup_enabled())
        self.lib.scan();self.assertFalse(p.exists());self.assertEqual(self.lib.cleanup_list('trash')['rows'][0]['kind'],'corrupt')
        self.lib.set_cleanup({'enabled':False});self.assertFalse(self.lib.cleanup_enabled())
    def test_unreadable_oversized_and_engine_error_not_auto_removed(self):
        self.lib.set_cleanup({'enabled':True,'confirm':True});bad=self.folder/'not-image.jpg';bad.write_bytes(b'not a supported image');self.lib.scan();self.assertTrue(bad.exists());self.assertEqual(self.lib.cleanup_list('unreadable')['total'],1)
        large=self.photo('large.png',(255,0,0));old=Image.MAX_IMAGE_PIXELS
        try:
            Image.MAX_IMAGE_PIXELS=100;self.lib.scan()
        finally:Image.MAX_IMAGE_PIXELS=old
        self.assertTrue(large.exists());self.assertEqual(self.lib.cleanup_list('trash')['total'],0)
        with patch.object(self.lib.engine,'extract',side_effect=RuntimeError('inference failed')):self.lib.scan()
        self.assertTrue(large.exists());self.assertEqual(self.lib.cleanup_list('trash')['total'],0)
    def test_indexed_path_changed_not_auto_removed(self):
        p=self.photo('original.png',(255,0,0));self.lib.import_photo(p);p.write_bytes(self.damaged().read_bytes());self.lib.set_cleanup({'enabled':True,'confirm':True});self.lib.scan();self.assertTrue(p.exists());self.assertEqual(self.lib.overview()['photos'],1)
    def test_interrupted_cleanup_and_restore_collision(self):
        p,q,r=self.copies()
        with patch.object(self.lib,'cleanup_finish',side_effect=RuntimeError('interruption')):
            self.assertEqual(self.action('trash',r,confirm=True)['failed'],1)
        self.assertFalse(q.exists());self.assertEqual(self.lib.cleanup_pending(),1)
        self.lib=Library(self.lib.db,self.folder,SyntheticEngine());self.assertEqual(self.lib.cleanup_pending(),0);self.assertEqual(self.lib.cleanup_list('trash')['total'],1)
        q.write_bytes(b'new original');self.assertEqual(self.action('restore',r)['failed'],1);self.assertEqual(q.read_bytes(),b'new original')
    def test_cleanup_http_auth_and_scan_guard(self):
        p,q,r=self.copies();server,base=self.start_server();d={'action':'trash','ids':[r['id']],'confirm':True}
        with self.assertRaises(urllib.error.HTTPError) as e:self.request(base,'/api/cleanup',d)
        self.assertEqual(e.exception.code,401);cookie=self.login(base)
        with self.assertRaises(urllib.error.HTTPError) as e:self.request(base,'/api/cleanup',d,cookie,origin='http://evil.example')
        self.assertEqual(e.exception.code,403)
        with self.request(base,'/api/cleanup?kind=duplicate',cookie=cookie) as res:self.assertEqual(json.load(res)['total'],1)
        self.lib.status['running']=True
        with self.assertRaises(ValueError):self.action('trash',r,confirm=True)
        self.lib.status['running']=False
        with self.request(base,'/api/cleanup',d,cookie) as res:self.assertEqual(json.load(res)['succeeded'],1)

del Helpers
if __name__=='__main__':unittest.main(verbosity=2)
