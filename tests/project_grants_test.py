import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'deploy'))
import project_grants as grants


class Projects(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        store = patch.object(grants, 'STORE', self.home / 'grants')
        store.start()
        self.addCleanup(store.stop)
        self.label = ''
        self.calls = []
        self.req = dict(project='project', owner='owner', model=grants.MODELS[0],
                        daily=20000000, revision=0, action='enable')

    def run_cli(self, *args):
        self.calls.append(args)
        if args[0] == 'list':
            return 'ID NAME STATE\n' + ('id '+self.label+' enabled' if self.label else '')
        if args[0] == 'add':
            self.label = args[1]
            return 'synthetic-key-for-test'
        if args[0] == 'remove':
            self.label = ''
        if args == ('limit','id','list'):
            return 'Window  this day, today\nTokens  236 used of 20000000, 19999764 left (input, output and cache writes, and cache reads)'
        if args == ('models','id'):
            return self.label + ': only ' + grants.MODELS[0]

    def test_lifecycle(self):
        result = grants.manage(self.req, self.run_cli)
        self.assertTrue(result['enabled'])
        self.assertIn(('limit','id','add','day','--tokens','20000000','--cache-reads'), self.calls)
        self.assertIn(('admin','id','off'), self.calls)
        self.assertTrue(grants.manage(self.req, self.run_cli)['conflict'])
        self.assertEqual(len([c for c in self.calls if c[0]=='add']),1)
        status = grants.manage(dict(self.req, action='status'), self.run_cli)
        self.assertEqual(status['used'],236)
        self.assertNotIn('secret',status)
        self.assertEqual(next(grants.STORE.glob('*.json')).stat().st_mode & 0o777, 0o600)
        revoked = grants.manage(dict(self.req, action='revoke', revision=1), self.run_cli)
        self.assertFalse(revoked['enabled'])
        self.assertFalse(self.label)
        self.assertNotIn('secret', next(grants.STORE.glob('*.json')).read_text())

    def test_rollback(self):
        def fail(*args):
            if args[0]=='limit':
                raise ValueError()
            return self.run_cli(*args)
        with self.assertRaises(ValueError):
            grants.manage(self.req,fail)
        self.assertFalse(self.label)
        for changed in [dict(model='*'),dict(daily=0),dict(daily=20000001),dict(project='../x')]:
            with self.assertRaises(ValueError):
                grants.manage(dict(self.req,**changed),self.run_cli)

    def test_device(self):
        def send(**kw):
            req=dict(grant=dict(dict(project='p',revision=1,enabled=True,bound=True,
                                     model=grants.MODELS[0],secret="test-key-with-'quotes"),**kw),parts=[])
            return subprocess.check_output([sys.executable,'-IB',str(Path(grants.__file__).with_name('directories.py')),'--once','Projects'],
                input=json.dumps(req),text=True,env=dict(os.environ,HOME=str(self.home)),stderr=subprocess.DEVNULL)
        self.assertIn('pending',send(check=True))
        ack=send()
        self.assertNotIn('test-key',ack)
        env=self.home/'.config/easyfleet/project-models/p.env'
        self.assertEqual(env.stat().st_mode & 0o777,0o600)
        self.assertIn(':17443/v1',env.read_text())
        self.assertIn('configured',send(check=True))
        self.assertIn('cleared',send(revision=2,enabled=False))
        self.assertNotIn('test-key',env.read_text())
        with self.assertRaises(subprocess.CalledProcessError):
            send()
        with self.assertRaises(subprocess.CalledProcessError):
            send(project='../x')


if __name__=='__main__':
    unittest.main()
