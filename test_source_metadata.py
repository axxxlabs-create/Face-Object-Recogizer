import unittest
from unittest.mock import patch
from source_metadata import parse_html, fetch, embedded
from test_organizer import Tests as BaseTests
class MetadataTests(unittest.TestCase):
    setUp=BaseTests.setUp; tearDown=BaseTests.tearDown; photo=BaseTests.photo
    def test_parse(self):
        r=parse_html('<title>Publication</title><meta name="keywords" content="one,two"><img alt="sample" title="image title"><figcaption>Caption</figcaption><script type="application/ld+json">{"actor":{"name":"Published credit"}}</script>')
        self.assertEqual(r['title'],'Publication');self.assertEqual(r['images'][0]['alt'],'sample');self.assertEqual(r['structured'][0]['value'],'Published credit');self.assertEqual(r['meta']['keywords'],['one,two'])
    def test_private(self):
        with patch('source_metadata.socket.getaddrinfo',return_value=[(2,1,6,'',('127.0.0.1',443))]):
            with self.assertRaises(ValueError): fetch('https://example.org')
        with self.assertRaises(ValueError): fetch('http://example.org')
    def test_save(self):
        self.lib.import_photo(self.photo('sample.png',(255,0,0))); pid=self.lib.photos(0)[0]['id']; d=dict(action='add',photo_id=pid,url='https://example.org',metadata='sample tags'); self.lib.source_action(d); self.lib.source_action(dict(action='add',photo_id=pid,url=d['url'],note='updated')); self.assertEqual(self.lib.photo_detail(pid)['sources'][0]['metadata'],'sample tags')
