import json, logging, urllib.error, unittest
from unittest.mock import patch
from PIL import Image
from organizer import Library
from diagnostics import safe_route, validation_reason
from test_organizer import Tests as Helpers, SyntheticEngine

class FailureTests(unittest.TestCase):
    setUp=Helpers.setUp; start_server=Helpers.start_server; request=Helpers.request; login=Helpers.login; photo=Helpers.photo
    def tearDown(self): self.lib.diagnostics.close(); self.tmp.cleanup()
    def test_scan_records_and_retry(self):
        bad=self.folder/'broken.jpg';bad.write_bytes(b'not an image')
        self.lib.scan(); self.lib.scan()
        row=self.lib.failure_list()['rows'][0];self.assertEqual(row['attempts'],1);self.assertTrue(row['cached']);self.assertEqual(self.lib.status['skipped'],1);self.assertEqual(row['kind'],'unreadable');self.assertIn('broken.jpg',row['path']);self.assertTrue(bad.exists())
        self.lib.diagnostics.close();self.lib=Library(self.lib.db,self.folder,SyntheticEngine());self.assertEqual(self.lib.failure_list()['total'],1)
        Image.new('RGB',(48,48),'red').save(bad);self.assertTrue(self.lib.retry_failure({'id':row['id']})['ok']);self.assertEqual(self.lib.failure_list()['total'],0);self.assertEqual(self.lib.overview()['photos'],1)
    def test_cached_failure_persists_and_changed_file_imports(self):
        bad=self.folder/'bad.jpg';bad.write_bytes(b'not an image');self.lib.scan()
        self.lib.diagnostics.close();self.lib=Library(self.lib.db,self.folder,SyntheticEngine())
        with patch.object(self.lib,'import_photo',wraps=self.lib.import_photo) as imp:
            self.lib.scan();imp.assert_not_called()
        self.assertEqual(self.lib.status['skipped'],1)
        Image.new('RGB',(48,48),'blue').save(bad);self.lib.scan()
        self.assertEqual(self.lib.failure_list()['total'],0);self.assertEqual(self.lib.overview()['photos'],1)
    def test_empty_html_and_unsupported_are_not_auto_trashed(self):
        cases={'empty.jpg':(b'','empty'),'html.jpg':(b'<!DOCTYPE html><html>Access denied</html>','nonimage'),'heif.jpg':(b'\x00\x00\x00\x18ftypheic'+b'\x00'*12,'unsupported')}
        self.lib.set_cleanup({'enabled':True,'confirm':True})
        for name,(data,kind) in cases.items(): (self.folder/name).write_bytes(data)
        self.lib.scan();rows={r['path']:r for r in self.lib.failure_list()['rows']}
        for name,(data,kind) in cases.items():
            self.assertEqual(rows[name]['kind'],kind);self.assertEqual((self.folder/name).read_bytes(),data);self.assertTrue(rows[name]['cached'])
    def test_manual_retry_bypasses_cache_and_processing_failure_not_cached(self):
        bad=self.folder/'bad.jpg';bad.write_bytes(b'bad');self.lib.scan();row=self.lib.failure_list()['rows'][0]
        self.assertFalse(self.lib.retry_failure({'id':row['id']})['ok']);self.assertEqual(self.lib.failure_list()['rows'][0]['attempts'],2)
        p=self.photo('valid.png','blue')
        with patch.object(self.lib.engine,'extract',side_effect=RuntimeError('temporary')):self.lib.scan()
        row=self.lib.failure_list('processing')['rows'][0];self.assertFalse(row['cached']);self.lib.scan();self.assertEqual(self.lib.overview()['photos'],1)
    def test_file_changed_during_failed_attempt_not_cached(self):
        from scan_failures import file_fingerprint, ImportFailure
        p=self.folder/'bad.jpg';p.write_bytes(b'bad');before=file_fingerprint(p);p.write_bytes(b'changed bytes')
        self.lib.record_failure(p,ImportFailure('unreadable','bad',cacheable=True),before)
        self.assertFalse(self.lib.failure_list()['rows'][0]['cached'])
    def test_legacy_migration_and_decoder_limit_invalidation(self):
        p=self.folder/'bad.jpg';p.write_bytes(b'bad');self.lib.scan()
        with self.lib.write() as c:c.execute('UPDATE scan_failures SET fingerprint=NULL')
        self.lib.scan();self.assertEqual(self.lib.failure_list()['rows'][0]['attempts'],2)
        with patch.object(Image,'MAX_IMAGE_PIXELS',100):self.lib.scan()
        self.assertEqual(self.lib.failure_list()['rows'][0]['attempts'],3)
    def test_retry_never_auto_trashes(self):
        bad=self.photo('broken.png','red');bad.write_bytes(bad.read_bytes()[:45]);self.lib.scan();row=self.lib.failure_list()['rows'][0]
        self.lib.set_cleanup({'enabled':True,'confirm':True});result=self.lib.retry_failure({'id':row['id']});self.assertFalse(result['ok']);self.assertTrue(bad.exists());self.assertEqual(self.lib.failure_list()['rows'][0]['attempts'],2)
    def test_classification_and_guard(self):
        p=self.photo('large.png','red')
        with patch.object(Image,'MAX_IMAGE_PIXELS',100):self.lib.scan()
        row=self.lib.failure_list('oversized')['rows'][0];self.assertTrue(p.exists());self.lib.status['running']=True
        with self.assertRaises(ValueError):self.lib.retry_failure({'id':row['id']})
        self.lib.status['running']=False;p.unlink();self.assertFalse(self.lib.failure_list()['rows'][0]['available'])
        with self.assertRaises(ValueError):self.lib.retry_failure({'id':row['id']})
    def test_auth_report_and_http_privacy(self):
        bad=self.folder/'broken.jpg';bad.write_bytes(b'not an image');self.lib.scan()
        _,base=self.start_server()
        for route in ('/api/scan-failures','/api/scan-failures/download','/failures.js'):
            with self.assertRaises(urllib.error.HTTPError) as e:self.request(base,route)
            self.assertEqual(e.exception.code,401)
        cookie=self.login(base)
        with self.request(base,'/api/scan-failures/download',cookie=cookie) as r:self.assertEqual(json.load(r)['total'],1)
        for i in range(2):
            with self.assertRaises(urllib.error.HTTPError):self.request(base,'/api/scan-failures/retry?secret=HIDDEN',{'id':'SECRET'},cookie)
        log=self.lib.diagnostics.read().decode();self.assertIn('POST /api/scan-failures/retry HTTP 400 | Invalid failure ID',log);self.assertNotIn('HIDDEN',log);self.assertNotIn('SECRET',log);self.assertEqual(log.count('POST /api/scan-failures/retry HTTP 400'),1)
        with self.request(base,'/failures.html',cookie=cookie) as r:self.assertIn(b'/failures.js',r.read())
    def test_migrate_cleanup(self):
        self.lib.record_cleanup('old.jpg','x',1,'unreadable','old reason');
        with self.lib.write() as c:c.execute("DELETE FROM config WHERE key='scan_failures_migrated'")
        self.lib.init_scan_failures();self.lib.init_scan_failures();self.assertEqual(self.lib.failure_list()['total'],1)
    def test_legacy_failure_table_missing_kind_migrates_without_data_loss(self):
        # Regression: historical failed-import queues can contain a category
        # rather than kind column. Preserve existing IDs and retry counts.
        with self.lib.write() as c:
            c.execute('DROP TABLE scan_failures')
            c.execute('CREATE TABLE scan_failures ('
                      'id INTEGER PRIMARY KEY, path TEXT UNIQUE NOT NULL, '
                      'category TEXT, reason TEXT, attempts INTEGER, updated_at TEXT)')
            c.execute('INSERT INTO scan_failures '
                      '(id,path,category,reason,attempts,updated_at) '
                      'VALUES (7,?,?,?,?,?)',
                      ('old-unreadable.jpg','unreadable','Old decoder failure',10,
                       '2026-12-19 12:56:04'))
        self.lib.init_scan_failures()
        record=next(r for r in self.lib.failure_list()['rows'] if r['id']==7)
        self.assertEqual((record['kind'],record['attempts'],record['reason']),
                         ('unreadable',10,'Old decoder failure'))
        self.assertEqual(record['last_seen'],'2026-12-19 12:56:04')
        self.assertEqual(record['first_seen'],'2026-12-19 12:56:04')
        self.lib.init_scan_failures()
        with self.lib.connect() as c:
            self.assertEqual(c.execute('PRAGMA integrity_check').fetchone()[0],'ok')
            self.assertEqual(c.execute('SELECT COUNT(*) FROM scan_failures').fetchone()[0],1)

    def test_favicon_and_login_diagnostic(self):
        _,base=self.start_server()
        with self.request(base,'/favicon.ico') as r:self.assertEqual(r.status,204)
        with self.assertRaises(urllib.error.HTTPError):self.request(base,'/api/overview')
        with self.assertRaises(urllib.error.HTTPError):self.login(base,'wrong password')
        log=self.lib.diagnostics.read().decode();self.assertIn('Session missing or expired',log);self.assertIn('Invalid username or password',log);self.assertNotIn('wrong password',log)
    def test_safe_diagnostics(self):
        self.assertEqual(safe_route('/api/edit?token=SECRET'),'/api/edit');self.assertEqual(safe_route('/SECRET'),'<unknown>');self.assertNotIn('SECRET',validation_reason(ValueError('SECRET')))

del Helpers
