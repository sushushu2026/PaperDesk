"""Offline release selection, integrity and cache ownership tests."""
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import updates


class ReleaseTest(unittest.TestCase):
    @patch.object(updates, 'VERSION', '1.9.9')
    def test_selection(self):
        for portable, suffix in [(False, 'Setup.exe'), (True, 'Portable.zip')]:
            asset = 'PaperDesk-v1.10.0-' + suffix
            doc = dict(tag_name='v1.10.0', assets=[dict(name=asset, size=3)])
            line = 'a'*64 + '  ' + asset
            with patch.object(updates, 'read_url', side_effect=[json.dumps(doc), line]):
                self.assertEqual(updates.latest('owner/project', portable)[1], asset)
            with patch.object(updates, 'read_url', side_effect=[json.dumps(doc), line+'\n'+line]):
                with self.assertRaises(ValueError):
                    updates.latest('owner/project', portable)
        for tag in ['v1.9.9', 'v1.8.0', 'v2.0.0-beta']:
            with patch.object(updates, 'read_url', return_value=json.dumps(dict(tag_name=tag))):
                self.assertIsNone(updates.latest('owner/project', True))

    def test_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            asset = 'PaperDesk-v2.0.0-Portable.zip'
            info = ('https://github.com/example', asset, 3, hashlib.sha256(b'abc').hexdigest(), '2.0.0')
            with patch.object(updates, 'urlopen', return_value=io.BytesIO(b'bad')):
                with self.assertRaises(ValueError):
                    updates.download(info, root)
            self.assertFalse(list(root.rglob('*.part')))
            with patch.object(updates, 'urlopen', return_value=io.BytesIO(b'abc')):
                job = updates.download(info, root)[0]
            (job/'success').touch()
            (job/'update.log').touch()
            (job/'keep').touch()
            (root/asset).touch()
            updates.cleanup(root)
            self.assertFalse((job/asset).exists())
            self.assertTrue((job/'update.log').exists())
            old = time.time()-8*86400
            os.utime(job/'update.log', (old,old))
            os.utime(job, (old,old))
            updates.cleanup(root)
            self.assertFalse((job/'update.log').exists())
            self.assertTrue((job/'keep').exists() and (root/asset).exists())


if __name__ == '__main__':
    unittest.main()
