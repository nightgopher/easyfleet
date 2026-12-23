import json
from pathlib import Path
import runpy
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

mod = runpy.run_path(str(Path(__file__).resolve().parents[1]/'deploy/native_experts.py'))
Sessions = mod['Sessions']
Client = mod['Client']


class NativeExperts(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.bot = Mock(path=Path(tmp.name)/'bot.json',cfg=dict(owner='owner'))
        self.bot.save = lambda p, s: p.write_text(s)
        self.role = dict(id='skills',name='测试',runtime=str(uuid4()),model='chosen',rev=1,
                         prompt='测试角色',memory='偏好',project='')
        self.client = Client.__new__(Client)
        self.client.owner='owner'
        self.client.workspace='workspace'
        self.client.call=Mock(side_effect=self.api)
        self.runtime=dict(id=self.role['runtime'],owner_id='owner',workspace_id='workspace',
                          status='online',name='Pi',provider='pi',daemon_id='mac')
        self.agent=dict(id=str(uuid4()),owner_id='owner',workspace_id='workspace',permission_mode='private',
                        runtime_id=self.role['runtime'],model='chosen')
        self.messages=[]
        self.sessions={}
        self.busy=False
        self.task=str(uuid4())
        setup=patch.dict(Sessions.ask.__globals__,Client=lambda _:self.client)
        setup.start()
        self.addCleanup(setup.stop)
        pause=patch('time.sleep')
        pause.start()
        self.addCleanup(pause.stop)

    def api(self,path,body=None):
        if path.startswith('runtimes?'):
            return [self.runtime]
        if path.startswith('agents?'):
            return [self.agent]
        if path.startswith('projects/'):
            return dict(visibility='workspace',creator_id='owner',workspace_id='workspace')
        if path=='chat/sessions':
            sid=str(uuid4())
            self.sessions[sid]=dict(body,id=sid,creator_id='owner',workspace_id='workspace',status='active')
            return self.sessions[sid]
        if path.endswith('/pending-task'):
            return dict(task_id='pending') if self.busy else {}
        if path.endswith('/messages'):
            if body:
                self.messages.append((path,body['content']))
                return dict(task_id=self.task)
            return [dict(role='assistant',task_id=self.task,content='原生回答'),
                    dict(role='assistant',task_id='other',content='别的任务')]
        return self.sessions[path.split('/')[-1]]

    def ask(self,text='继续',channel='dm'):
        return Sessions(self.bot).ask(self.role,text,channel)

    def test_restart_original_turns_rev_and_clear(self):
        self.assertEqual(self.ask('读仓库'),'原生回答')
        path,first=self.messages[0]
        self.assertIn('测试角色',first)
        self.assertIn('偏好',first)
        self.assertNotIn('待分析事项',first)
        self.ask('接着做')
        self.assertEqual(self.messages[-1],(path,'接着做'))
        self.ask(channel='steward')
        self.assertNotEqual(self.messages[-1][0],path)
        self.ask('/clear')
        self.assertEqual(len(self.messages),3)
        self.ask()
        self.assertNotEqual(self.messages[-1][0],path)
        self.role['rev']+=1
        self.ask()
        self.assertEqual(len(self.sessions),4)
        for file in self.bot.path.parent.glob('bot.native-*'):
            self.assertNotIn('测试角色',file.read_text())
            self.assertNotIn('读仓库',file.read_text())

    def test_scope_busy_and_rebinding(self):
        self.runtime['owner_id']='different'
        self.assertIn('离线',self.ask())
        self.runtime.update(owner_id='owner',status='offline')
        self.assertIn('离线',self.ask())
        self.runtime.update(status='online')
        self.role['project']=str(uuid4())
        self.assertIn('私有项目',self.ask())
        self.role['project']=''
        self.ask()
        self.busy=True
        self.assertIn('还在执行',self.ask())
        self.busy=False
        self.agent['model']='unexpected'
        self.assertIn('执行配置',self.ask())
        self.agent['model']='chosen'
        next(iter(self.sessions.values()))['creator_id']='different'
        self.assertIn('/clear',self.ask())
        self.assertEqual(len(self.messages),1)

    def test_providers_and_wrong_profile(self):
        for provider in ('pi','codex','zcode','antigravity','claude'):
            self.runtime.update(provider=provider)
            self.assertEqual(self.ask(),'原生回答')
        self.runtime.update(provider='pi',profile_id='x',name='Fleet Product (Mac)')
        self.assertIn('不可用',self.ask())
        self.runtime.update(name='EasyAgent (Mac)')
        self.assertEqual(self.ask(),'原生回答')
