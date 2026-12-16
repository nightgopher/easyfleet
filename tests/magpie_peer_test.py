import io
import os
import runpy
import sys
import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch

CLIENT = str(Path(__file__).resolve().parents[1] / 'deploy/fleet-magpie')


class PeerTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)

    def invoke(self, action, env):
        env = dict(env, HOME=str(self.home))
        stream = io.TextIOWrapper(io.BytesIO(b'{}'))
        with patch.dict(os.environ, env, clear=True), patch.object(sys, 'argv', [CLIENT, action]), \
                patch.object(sys, 'stdin', stream), patch('http.client.HTTPSConnection.request') as request, \
                patch('http.client.HTTPSConnection.getresponse') as response, patch('sys.stdout', new_callable=io.StringIO) as out:
            response.return_value.status = 200
            response.return_value.read.return_value = b'{"data":[{"id":"fixture"}]}'
            runpy.run_path(CLIENT)
            self.assertNotIn('fixture-key', out.getvalue())
            return request.call_args.args

    def test_contract(self):
        for action in ('models', 'embeddings', 'chat/completions', 'audio/transcriptions'):
            method, endpoint, body, headers = self.invoke(action, {'MAGPIE_API_KEY':'fixture-key', 'MAGPIE_ASR':'test'})
            self.assertEqual(method, 'GET' if action == 'models' else 'POST')
            self.assertEqual(endpoint, '/v1/' + action)
            self.assertEqual(headers['Authorization'], 'Bearer fixture-key')
            if action == 'audio/transcriptions':
                self.assertIn(b'audio.wav', body)

    def test_personal_key(self):
        root = self.home / '.config/easyfleet/personal'
        root.mkdir(parents=True)
        key = root / 'gateway.key'
        key.write_text('fixture-key')
        key.chmod(0o600)
        for port in (443, 17443):
            (root / 'port').write_text(str(port))
            self.assertEqual(self.invoke('embeddings', {})[3]['Authorization'], 'Bearer fixture-key')
        self.assertEqual(self.invoke('models', {'MAGPIE_API_KEY':'override'})[3]['Authorization'], 'Bearer override')
        key.chmod(0o644)
        with self.assertRaises(SystemExit):
            self.invoke('models', {})
        key.chmod(0o600)
        (root / 'port').write_text('8080')
        with self.assertRaises(SystemExit):
            self.invoke('models', {})

    def test_no_implicit_credentials(self):
        for action in ('admin', 'embeddings', 'chat/completions'):
            with self.assertRaises(SystemExit):
                self.invoke(action, {})
