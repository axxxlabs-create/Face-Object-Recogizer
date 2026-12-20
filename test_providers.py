import unittest
from unittest.mock import patch
from test_provenance import ProvenanceTests
from provenance import response_check,ProviderFailure
class ProviderTests(unittest.TestCase):
    setUp=ProvenanceTests.setUp;tearDown=ProvenanceTests.tearDown
    def test_challenge(self):
        with self.assertRaisesRegex(ProviderFailure,'Verification required'):response_check(200,'Please solve the challenge below to continue')
        with self.assertRaisesRegex(ProviderFailure,'429'):response_check(429)
        response_check(200,'captcha script')
    def test_settings(self):
        self.lib.provider_action(dict(action='settings',provider='Bing',enabled=False,timeout=20))
        with self.assertRaisesRegex(ValueError,'disabled'):self.lib.provider_action(dict(action='test',provider='Bing',consent=True))
        self.lib.provider_action(dict(action='settings',provider='Bing',enabled=True,timeout=20))
        with patch('provenance.search_provider',side_effect=ProviderFailure('Verification required')) as p:
            d=self.lib.provider_action(dict(action='test',provider='Bing',consent=True));self.assertEqual(d['history'][0]['status'],'failed');self.assertEqual(p.call_args.args[2],20)
