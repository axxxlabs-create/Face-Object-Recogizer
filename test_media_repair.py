import io, unittest, urllib.error, json, hashlib
from unittest.mock import patch
from PIL import Image
from test_organizer import Tests as Helpers
from media_repair import ffmpeg_image, decoder_info
from scan_failures import signature

class RepairTests(unittest.TestCase):
    setUp=Helpers.setUp; tearDown=Helpers.tearDown; photo=Helpers.photo; start_server=Helpers.start_server; request=Helpers.request; login=Helpers.login
    def act(self,action,**kw): return self.lib.repair_action({'action':action,'confirm':True,**kw})
    def bad(self,name,data=b'not an image'):
        p=self.folder/name;p.write_bytes(data);return p
    def test_inspect_and_rename_indexed(self):
        p=self.folder/'wrong.jpg';Image.new('RGB',(48,48),'red').save(p,'PNG');original=p.read_bytes();self.lib.import_photo(p)
        photo=self.lib.photos(0)[0]; info=self.act('inspect',path=p.name);self.assertEqual(info['mime'],'image/png');self.assertTrue(info['extension_mismatch']);self.assertEqual(info['bytes'],len(original))
        r=self.act('rename',path=p.name);self.assertFalse(p.exists());self.assertEqual((self.folder/r['path']).read_bytes(),original);self.assertEqual(self.lib.photos(0)[0]['id'],photo['id']);self.assertEqual(self.lib.photos(0)[0]['filename'],'wrong.png')
    def test_rename_failure_paths_and_no_overwrite(self):
        p=self.bad('bad.jpg');self.lib.scan();Image.new('RGB',(48,48),'red').save(p,'PNG');self.bad('bad.png')
        with self.assertRaises(ValueError):self.act('rename',path=p.name)
        (self.folder/'bad.png').unlink();self.act('rename',path=p.name);self.assertEqual(self.lib.failure_list()['rows'][0]['path'],'bad.png');self.lib.scan();self.assertEqual(self.lib.failure_list()['total'],0)
    def test_recovery_after_rename(self):
        p=self.folder/'wrong.jpg';Image.new('RGB',(48,48),'red').save(p,'PNG');self.lib.import_photo(p);sha=hashlib.sha256(p.read_bytes()).hexdigest()
        with self.lib.write() as c:c.execute('INSERT INTO repair_journal VALUES(?,?,?)',(p.name,'wrong.png',sha))
        p.rename(self.folder/'wrong.png');self.lib.recover_repairs();self.assertEqual(self.lib.photos(0)[0]['filename'],'wrong.png')
    def test_conversion_preserves_original(self):
        p=self.photo('original.jpg','blue');old=p.read_bytes();r=self.act('convert',path=p.name);self.assertEqual(p.read_bytes(),old)
        with Image.open(self.folder/r['path']) as im:self.assertEqual(im.format,'PNG');self.assertEqual(im.size,(48,48))
    def test_bulk_quarantine_restore_and_missing(self):
        a=self.bad('a.jpg');b=self.bad('b.jpg',b'bad2');self.lib.scan();ids=[r['id'] for r in self.lib.failure_list()['rows']];r=self.act('quarantine',ids=ids);self.assertTrue(all(x['ok'] for x in r['results']));self.assertFalse(a.exists());self.assertFalse(b.exists());self.assertEqual(self.lib.failure_list()['total'],0)
        trash=self.lib.cleanup_list('trash')['rows'];self.assertEqual(len(trash),2);self.assertTrue(all(x['ok'] for x in self.act('restore',ids=[r['id'] for r in trash])['results']));self.assertEqual(a.read_bytes(),b'not an image');self.lib.scan();a.unlink();ids=[r['id'] for r in self.lib.failure_list()['rows']];r=self.act('forget_missing',ids=ids);self.assertEqual(sum(x['ok'] for x in r['results']),1);self.assertTrue(b.exists());self.assertEqual(self.lib.failure_list()['total'],1)
    def test_bulk_retry_and_pending(self):
        a=self.bad('a.jpg');self.bad('.pending-1.jpg');self.lib.scan();self.assertEqual(self.lib.failure_list()['total'],1);Image.new('RGB',(48,48),'red').save(a);self.assertTrue(self.act('retry',ids=[self.lib.failure_list()['rows'][0]['id']])['results'][0]['ok']);self.assertEqual(self.lib.overview()['photos'],1)
    def test_json_and_html(self):
        self.bad('a.jpg',b'{"error":"denied"}');self.bad('b.png',b'<!doctype html>');self.lib.scan();self.assertEqual(self.lib.failure_list()['counts'],{'nonimage':2});self.assertEqual(self.act('inspect',path='a.jpg')['mime'],'application/json')
    def test_guard_and_path(self):
        with self.assertRaises(ValueError):self.act('inspect',path='../outside')
        self.lib.status['running']=True
        with self.assertRaises(ValueError):self.act('convert',path='a.jpg')
    @unittest.skipUnless(decoder_info()['pillow_avif'] and decoder_info()['ffmpeg'],'AVIF encoder and FFmpeg required')
    def test_actual_avif_ffmpeg(self):
        b=io.BytesIO();Image.new('RGB',(48,48),'blue').save(b,'AVIF');self.assertEqual(signature(b.getvalue()),'AVIF');self.assertEqual(ffmpeg_image(b.getvalue()).size,(48,48))
        p=self.bad('actual.avif',b.getvalue());self.assertTrue(self.lib.import_photo(p))
    def test_http_auth(self):
        _,base=self.start_server()
        with self.assertRaises(urllib.error.HTTPError) as e:self.request(base,'/api/media-repair');self.assertEqual(e.exception.code,401)
        cookie=self.login(base)
        with self.request(base,'/api/media-repair',cookie=cookie) as r:self.assertIn('ffmpeg',json.load(r))
        self.bad('a.jpg',b'{"error":"denied"}')
        with self.request(base,'/api/media-repair',{'action':'inspect','path':'a.jpg'},cookie) as r:self.assertEqual(json.load(r)['mime'],'application/json')

del Helpers
