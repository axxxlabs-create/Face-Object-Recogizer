import unittest,json,urllib.error
from unittest.mock import patch
from resources import ResourceMonitor
import test_organizer
class Tests(unittest.TestCase):
    setUp=test_organizer.Tests.setUp;tearDown=test_organizer.Tests.tearDown;start_server=test_organizer.Tests.start_server;request=test_organizer.Tests.request;login=test_organizer.Tests.login
    def test_private(self):
        s,base=self.start_server()
        with self.assertRaises(urllib.error.HTTPError): self.request(base,'/api/resources')
        cookie=self.login(base)
        with self.request(base,'/api/resources',cookie=cookie) as r: self.assertIn('disks',json.load(r))
        with self.request(base,'/resources.html',cookie=cookie) as r: self.assertIn(b'System resources',r.read())
    def test_missing_proc(self):
        m=ResourceMonitor(self.lib.db,self.folder)
        with patch.object(m,'read',return_value=''):
            d=m.sample();self.assertIsNone(d['cpu_percent']);self.assertIsNone(d['ram_total']);self.assertIsNone(d['process_rss'])
    def test_cpu_delta(self):
        m=ResourceMonitor(self.lib.db,self.folder)
        with patch.object(m,'read',return_value='cpu 10 0 10 80 0 0 0 0'):
            self.assertIsNone(m.sample()['cpu_percent'])
        m.last=0
        with patch.object(m,'read',return_value='cpu 30 0 10 100 0 0 0 0'):
            self.assertEqual(m.sample()['cpu_percent'],50)
