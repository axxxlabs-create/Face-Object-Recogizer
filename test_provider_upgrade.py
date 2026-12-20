import unittest
from unittest.mock import patch
from organizer import Library
from test_provenance import ProvenanceTests
from provenance import ProviderFailure

class ProviderUpgradeTests(unittest.TestCase):
    setUp=ProvenanceTests.setUp;tearDown=ProvenanceTests.tearDown
    photo=ProvenanceTests.photo;nonperson=ProvenanceTests.nonperson;data=ProvenanceTests.data;result=ProvenanceTests.result
    def test_priority_persists_and_disabled_default(self):
        self.assertEqual(self.lib.provider_overview()['default_provider'],'Yandex')
        self.lib.provider_action(dict(action='order',order=['TinEye','Bing','Yandex','Google Lens']))
        self.lib.provider_action(dict(action='settings',provider='TinEye',enabled=False,timeout=40))
        self.lib=Library(self.lib.db,self.lib.folder,self.lib.engine)
        d=self.lib.provider_overview();self.assertEqual(d['default_provider'],'Bing');self.assertEqual(d['providers'][0]['timeout'],40)
        for order in (['Bing']*4,['Bing'],[{},'Bing','Yandex','TinEye']):
            with self.assertRaises(ValueError):self.lib.provider_action(dict(action='order',order=order))
    def test_empty_and_403(self):
        with patch('provenance.search_provider',return_value=[]):
            d=self.lib.provider_action(dict(action='test',provider='Bing',consent=True))
        self.assertEqual(d['stats']['Bing']['empty'],1);self.assertEqual(d['stats']['Bing']['results'],0)
        with patch('provenance.search_provider',side_effect=ProviderFailure('Provider HTTP error 403')) as p:
            for i in range(2):
                self.lib.provenance_last=0;d=self.lib.provider_action(dict(action='test',provider='TinEye',consent=True))
            self.assertEqual(d['stats']['TinEye']['failed'],2);self.assertFalse(next(x for x in d['providers'] if x['provider']=='TinEye')['enabled'])
            self.lib.provenance_last=0
            with self.assertRaisesRegex(ValueError,'disabled'):self.lib.provider_action(dict(action='test',provider='TinEye',consent=True))
            self.assertEqual(p.call_count,2)
    def test_cache_no_upload_and_expiry(self):
        pid=self.nonperson()
        with patch('provenance.installed',return_value=True),patch('provenance.search_provider',return_value=self.result()) as search:
            self.lib.provenance_search(self.data(pid))
            d=self.lib.provenance_search(self.data(pid,use_cache=True));self.assertTrue(d['cache_hit']);self.assertEqual(search.call_count,1)
            self.assertEqual(self.lib.provider_overview()['stats']['Bing']['attempts'],1)
            with self.lib.write() as c:c.execute("UPDATE web_source_runs SET results_at='2000-01-01 00:00:00'")
            self.lib.provenance_last=0;self.lib.provenance_search(self.data(pid,use_cache=True));self.assertEqual(search.call_count,2)
            self.lib.provenance_last=0;self.lib.provenance_search(self.data(pid,use_cache=False));self.assertEqual(search.call_count,3)
    def test_legacy_migration(self):
        pid=self.nonperson()
        with patch('provenance.installed',return_value=True),patch('provenance.search_provider',return_value=self.result()):self.lib.provenance_search(self.data(pid))
        with self.lib.write() as c:
            c.execute("INSERT INTO provider_history(provider,status,duration,message) VALUES('Yandex','completed',3.7,'40 candidate pages parsed')")
            c.execute("INSERT INTO provider_history(provider,status,duration,message) VALUES('Bing','completed',2.5,'0 candidate pages parsed')")
            for table,col in [('provider_history','kind'),('provider_history','candidate_count'),('provider_settings','priority'),('web_source_runs','results_at')]:c.execute(f'ALTER TABLE {table} DROP COLUMN {col}')
        self.lib=Library(self.lib.db,self.lib.folder,self.lib.engine)
        d=self.lib.provider_overview();self.assertEqual(d['stats']['Yandex']['candidates'],40);self.assertEqual(d['stats']['Bing']['empty'],1)
        self.assertIsNotNone(self.lib.provenance_detail(pid)['runs'][0]['results_at'])
    def test_old_candidates_timestamp_retained(self):
        pid=self.nonperson()
        with patch('provenance.installed',return_value=True),patch('provenance.search_provider',return_value=self.result()):self.lib.provenance_search(self.data(pid))
        with self.lib.write() as c:c.execute("UPDATE web_source_runs SET results_at='2000-01-01 00:00:00'")
        self.lib.provenance_last=0
        with patch('provenance.installed',return_value=True),patch('provenance.search_provider',return_value=[]):d=self.lib.provenance_search(self.data(pid))
        self.assertEqual(d['runs'][0]['results_at'],'2000-01-01 00:00:00');self.assertEqual(d['runs'][0]['status'],'empty');self.assertEqual(len(d['runs'][0]['results']),1)
        self.assertEqual(self.lib.provider_overview()['stats']['Bing']['empty'],1)
