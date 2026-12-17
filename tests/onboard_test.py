import importlib.util
import json
import plistlib
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT=Path(__file__).resolve().parents[1]


def load(name):
    spec=importlib.util.spec_from_file_location(name,ROOT/'deploy'/(name+'.py'))
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Onboard(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.o=load('onboard')
        self.o.HOME=self.root
        self.o.BIN=self.root/'bin'
        self.o.CFG=self.root/'cfg'
        self.o.VAULT=self.root/'personal-vault'

    def test_kit(self):
        path=self.root/'kit.zip'
        load('build_onboard').build(path)
        with zipfile.ZipFile(path) as kit:
            self.assertEqual(len(kit.namelist()),8)
            self.assertEqual(plistlib.loads(kit.read('EasyFleet/扫码登录.webloc')),{'URL':self.o.PAIR_PAGE})
            for item in kit.infolist():
                self.assertNotIn('key',item.filename)
                if item.filename.endswith('.command'):
                    self.assertTrue((item.external_attr>>16)&0o100)
                    subprocess.run(['zsh','-n'],input=kit.read(item),check=True)

    def test_new_device(self):
        o=self.o
        with self.assertRaises(o.Wait):
            o.magpie(False)
        self.assertFalse(o.CFG.exists())
        for _ in range(2):
            with self.assertRaises(o.Wait):
                o.magpie(True)
            request=(o.CFG/'enrollment').read_text()
            self.assertEqual(request,getattr(self,'previous',request))
            self.previous=request
        self.assertFalse((o.CFG/'gateway.key').exists())
        self.assertEqual((o.CFG/'port').read_text().strip(),'443')
        with self.assertRaises(o.Wait):
            o.approve('untrusted@example.org')
        with patch.object(o,'run',return_value=request),patch.object(o,'ask',return_value=False),patch.object(o.subprocess,'run') as ssh:
            with self.assertRaises(o.Wait):
                o.approve('mac@100.64.0.9')
            ssh.assert_not_called()

    def test_scopes(self):
        issue=load('issue')
        label='EasyFleet-Mac-123456789abc'
        calls=[]
        def run(*args):
            calls.append(args)
            if args==('list',):
                return '' if len(calls)==1 else 'abc '+label
            if args[0]=='add':
                return 'synthetic-test-grant'
            if args[0]=='memory':
                raise ValueError()
        with self.assertRaises(ValueError):
            issue.provision(label,run)
        self.assertEqual(calls[-1],('remove','abc'))
        self.assertIn(('admin','abc','off'),calls)
        self.assertIn(('issuer','abc','off'),calls)
        self.assertIn(('mcp','abc','none'),calls)

    def test_quiet(self):
        o=self.o
        o.BIN.mkdir()
        (o.BIN/'quiet').touch()
        info={'account':{'state':'signed_in'},'folders':[]}
        def run(cli,_,*args,**opts):
            if args[0]=='status':return json.dumps(info)
            if args[0]=='check':return '{"quiet":{"ok":true}}'
            if args[0]=='e2ee':return 'this device has the keys'
            if args[0]=='list-remote':return 'personal-vault\ttest\tend-to-end encrypted'
            if args[0]=='clone':
                self.assertEqual(args[1:],('test',o.VAULT))
                info['folders'].append({'name':'personal-vault','state':{'state':'synced'},'conflicts':0})
                return ''
            self.fail(args)
        with patch.object(o,'run',run),patch.object(o,'ask',return_value=True):
            o.VAULT.mkdir()
            with self.assertRaisesRegex(o.Wait,'同名'):
                o.quiet(True)
            o.VAULT.rmdir()
            self.assertIn('已同步',o.quiet(True))
            info['folders'][0]['conflicts']=1
            with self.assertRaisesRegex(o.Wait,'冲突'):
                o.quiet(True)

    def test_setup(self):
        o=self.o
        calls=[]
        cli=o.HOME/'.local/share/multica/multica'
        cli.parent.mkdir(parents=True)
        cli.touch()
        def run(exe,*args,**opts):
            calls.append(args)
            if args[0]=='setup':
                (o.HOME/'.multica/profiles/easyfleet').mkdir(parents=True)
            if args[0]=='auth':return 'Server:  '+o.MULTICA
            if args[:2]==('daemon','status'):return 'Daemon: running\nWorkspaces: 1'
            return ''
        with patch.object(o,'run',run),patch.object(o,'ask',return_value=True):
            for _ in range(2):
                self.assertIn('工作区',o.multica(True))
            self.assertEqual(sum(c[0]=='setup' for c in calls),1)
            self.assertNotIn('restart',str(calls))
