import json
import tempfile
import unittest
from pathlib import Path
from scripts.configure_justoneapi import save_token

class ConfigTests(unittest.TestCase):
    def test_save_and_replace_without_other_credentials(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'research/key.json'
            save_token(' fixture-token ',p)
            self.assertEqual(json.loads(p.read_text()),{'token':'fixture-token'})
            save_token('new-fixture',p)
            self.assertEqual(json.loads(p.read_text()),{'token':'new-fixture'})
    def test_invalid_does_not_overwrite(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'key.json';save_token('fixture',p)
            for invalid in ('', '  ', 'two tokens', 'token\nother'):
                with self.assertRaises(ValueError):save_token(invalid,p)
            self.assertEqual(json.loads(p.read_text()),{'token':'fixture'})
