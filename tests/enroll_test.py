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

    def test_pair_opens_before_registration(self):
        from pathlib import Path
        import tempfile
        o=load('onboard')
        with tempfile.TemporaryDirectory() as d,patch.object(o.socket,'gethostbyname',return_value='100.64.0.1'):
            o.HOME=Path(d)
            events=[]
            def run(exe,*args,**kwargs):
                if exe=='/usr/bin/curl':
                    return json.dumps(dict(state=state,kind=kind,ip='100.64.0.4'))
                events.append((exe,*args))
            with patch.object(o,'run',run):
                for state,kind in [('legacy','mac'),('active','phone'),('active','linux')]:
                    o.network(True,start_pair=True)
                state,kind='active','mac'
                o.network(False,start_pair=True)
                self.assertFalse(events)
                o.network(True,start_pair=True)
                self.assertEqual(events,[('/usr/bin/open',o.PAIR_PAGE)])
                (o.HOME/'.multica/profiles/easyfleet').mkdir(parents=True)
                o.network(True,start_pair=True)
                self.assertEqual(len(events),1)
