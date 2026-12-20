import unittest, tempfile, logging, json, urllib.error
from pathlib import Path
from diagnostics import Diagnostics
import test_organizer

class LogTests(unittest.TestCase):
    setUp=test_organizer.Tests.setUp; tearDown=test_organizer.Tests.tearDown; start_server=test_organizer.Tests.start_server; request=test_organizer.Tests.request; login=test_organizer.Tests.login
    def test_private_feed(self):
        s,base=self.start_server()
        with self.assertRaises(urllib.error.HTTPError): self.request(base,'/api/logs')
        cookie=self.login(base)
        self.lib.diagnostics.event(logging.ERROR,'test','Failure')
        with self.request(base,'/api/logs',cookie=cookie) as r: self.assertIn('Failure',str(json.load(r)))
        with self.request(base,'/api/logs/download',cookie=cookie) as r: self.assertIn(b'Failure',r.read())
        with self.assertRaises(urllib.error.HTTPError): self.request(base,'/api/logs/clear',{'confirm':True},cookie,origin='https://evil.example')
        with self.request(base,'/api/logs/clear',{'confirm':True},cookie) as r: self.assertTrue(json.load(r)['ok'])
        self.assertEqual(self.lib.diagnostics.read(),b'')
    def test_rotation_privacy(self):
        with tempfile.TemporaryDirectory() as td:
            d=Diagnostics(Path(td)/'db');
            try: raise ValueError('SECRET')
            except ValueError as e: d.event(logging.ERROR,'test','Failed',e)
            self.assertNotIn(b'SECRET',d.read()); self.assertIn(b'ValueError',d.read())
            d.handler.maxBytes=200
            for i in range(30): d.event(logging.INFO,'test','x'*80)
            self.assertLessEqual(len(list(Path(td).iterdir())),4)
            d.clear();self.assertEqual(d.read(),b'')
