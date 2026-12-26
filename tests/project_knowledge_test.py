import os
import json
from pathlib import Path
import runpy
import sys
import tempfile
import unittest
import subprocess
from unittest.mock import patch
import xml.etree.ElementTree as ET

DEPLOY = Path(__file__).resolve().parents[1] / 'deploy'
helper = runpy.run_path(str(DEPLOY/'project_knowledge.py'))


class Knowledge(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        with patch.object(sys,'argv',['reader','https://example.test','Projects']):
            self.mod=runpy.run_path(str(DEPLOY/'directories.py'))
        env=patch.dict(os.environ,HOME=root.name)
        env.start()
        self.addCleanup(env.stop)

    def test_map_no_clobber(self):
        repo, folder = self.root/'repo', self.root/'kb'
        folder.mkdir()
        subprocess.run(['git','init','-q',repo],check=True)
        fn = helper['map_folder']
        fn(repo,folder,False)
        self.assertFalse((repo/'knowledge').exists())
        fn(repo,folder,True)
        self.assertTrue((repo/'knowledge').samefile(folder))
        subprocess.run(['git','-C',repo,'check-ignore','-q','knowledge'],check=True)
        with self.assertRaises(ValueError):
            fn(repo,self.root,True)

    def test_private_routes(self):
        ids = ['-'.join([v*7]*8) for v in 'AB']
        xml=helper['configuration'](ids[0],{ids[1]:'192.168.1.4:26000'},self.root,'testing','192.168.1.5:26000')
        tree=ET.fromstring(xml)
        for name in ('relaysEnabled','natEnabled','globalAnnounceEnabled','localAnnounceEnabled'):
            self.assertEqual('false',tree.findtext('options/'+name))
        with self.assertRaises(ValueError):
            helper['address']('203.0.113.1:4430')

    def test_publish_and_conflict(self):
        text='Synthetic test only'
        req=dict(project='p',folder='kb/资料',decision=text,destination='Sample')
        cat={'d':dict(note='kb/资料',folder=True)}
        def quiet(*args,markdown=None):
            path='kb/资料/Sample.md'
            if args[0]=='read':
                return dict(text=text,path=path,rev='v1')
            self.assertEqual(args[0],'new')
            return dict(new=True,path=path,committed='--dry-run' not in args)
        fn=self.mod['publish_document']
        with patch.dict(fn.__globals__,quiet=quiet):
            ticket=fn(req,cat)['ticket']
            self.assertIn('error',fn(dict(req,project='wrong',ticket=ticket),cat))
            self.assertTrue(fn(dict(req,ticket=ticket),cat)['written'])
            self.assertIn('error',fn(dict(req,ticket=ticket),cat))
            cat['existing']=dict(note='kb/资料/Sample.md',folder=False)
            self.assertIn('error',fn(req,cat))

    def test_wechat_read_only(self):
        fn=self.mod['message_source']
        req=dict(project='demo',action='wx-history',destination='测试')
        config=self.root/'.config/easyfleet/product/demo.groups.json'
        with patch('subprocess.check_output') as run:
            self.assertIn('error',fn(req))
            config.parent.mkdir(parents=True,exist_ok=True)
            config.write_text('{"测试":"123@chatroom"}')
            self.assertIn('error',fn(dict(req,destination='其他')))
            run.assert_not_called()
            rows=[dict(chat=c,kind='text',text='synthetic',created_at=2000000000) for c in ('123@chatroom','other')]
            run.return_value=json.dumps(dict(id=2,result=dict(content=[dict(text=json.dumps(dict(messages=rows)))])))
            self.assertEqual(len(fn(req)['messages']),1)
            tools=[json.loads(s) for s in run.call_args.kwargs['input'].splitlines()]
            self.assertEqual([m['params']['name'] for m in tools if m['method']=='tools/call'],['wechat_history'])
