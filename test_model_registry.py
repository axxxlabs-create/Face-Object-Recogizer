import unittest
from unittest.mock import patch
from model_registry import benchmark

class RegistryTests(unittest.TestCase):
    @patch('model_registry.Detector')
    def test_benchmark(self, detector):
        result=benchmark('nanodet',3)
        self.assertEqual(detector.return_value.detect.call_count,4)
        self.assertEqual(result['runs'],3)
        self.assertLessEqual(result['min_ms'],result['median_ms'])
        self.assertLessEqual(result['median_ms'],result['max_ms'])
    def test_invalid(self):
        for args in [('bad',3),('nanodet',0),('yolox',11)]:
            with self.assertRaises(ValueError):benchmark(*args)
