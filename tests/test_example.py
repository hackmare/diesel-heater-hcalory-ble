import json
import unittest
from pathlib import Path


class ConnectorExampleTest(unittest.TestCase):
    def test_advertised_range_is_separate_from_active_gear(self):
        path = Path(__file__).resolve().parents[1] / "docs/example.json"
        snapshot = json.loads(path.read_text())
        self.assertEqual(snapshot["apiVersion"], 1)
        self.assertEqual(snapshot["capabilities"]["gearRange"], [1, 10])
        self.assertIsNone(snapshot["gear"])
        self.assertTrue(snapshot["autoStartStop"])
