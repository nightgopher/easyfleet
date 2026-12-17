import json
from unittest.mock import patch
from onboard_test import load
import unittest

class TestEntry(unittest.TestCase):
    def test_offline_not_implicit(self):
        o=load('onboard')
        with patch.object(o,'restricted',return_value=False),patch.object(o.socket,'gethostbyname',return_value='0.0.0.0'),patch.object(o,'run') as run:
            with self.assertRaises(o.Wait):o.network(False)
            run.assert_not_called()
    def test_active(self):
        o=load('onboard')
        with patch.object(o,'restricted',return_value=False),patch.object(o.socket,'gethostbyname',return_value='100.64.0.1'),patch.object(o,'run',return_value=json.dumps(dict(state='active',ip='100.64.0.4'))) as run:
            self.assertIn('100.64.0.4',o.network(False))
            self.assertIn('/_entry/status',run.call_args.args[-1])
            run.return_value='{"state":"pending"}'
            with self.assertRaises(o.Wait):o.network(False)
    def test_embedded_client_verification(self):
        o=load('onboard')
        from pathlib import Path
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            o.HERE=Path(d)
            (o.HERE/'multica-arm64.tar.gz').write_bytes(b'corrupt')
            with patch.object(o.platform,'machine',return_value='arm64'),patch.object(o,'download') as download:
                with self.assertRaises(o.Wait):o.install_multica(o.HERE/'target')
                self.assertFalse((o.HERE/'target').exists())
                download.assert_not_called()
