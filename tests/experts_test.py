import json
import runpy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

worker = runpy.run_path(str(Path(__file__).resolve().parents[1]/'deploy/meeting_service.py'))
request = worker['request']
env = request.__globals__


class Experts(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home=Path(home.name)
        cfg=patch.dict(env, HOME=self.home, jobs={},ready=lambda:True,launch=lambda fn,j:None)
        cfg.start()
        self.addCleanup(cfg.stop)
        self.role=request('u',dict(action='experts'))['roles'][0]

    def save(self, **fields):
        return request('u', dict(action='expert-save',profile=dict(self.role,**fields)))

    def test_owner_and_revision(self):
        result=self.save(name='产品搭档')
        self.assertEqual(result['role']['rev'],1)
        self.assertIn('error',self.save(name='旧版本'))
        self.assertEqual(request('u',dict(action='experts'))['roles'][0]['name'],'产品搭档')
        self.assertEqual(request('another',dict(action='experts'))['roles'][0],self.role)

    def test_scoped_sources(self):
        config=dict(project='p',daemon='mac',sources=['q-a','q-a'])
        r=self.save(**config,selective=True)['role']
        self.assertEqual(r['sources'],['q-a'])
        self.assertTrue(r['selective'])
        self.assertFalse(request('another',dict(action='experts'))['roles'][0]['sources'])
        self.role=r
        self.assertFalse(self.save(selective=False)['role']['selective'])

    def test_limits(self):
        for props in [dict(name=' '),dict(prompt=''),dict(model='unknown'),dict(minutes=241),
                      dict(sources=['q-a']),dict(name='会议专家'),dict(id='../etc')]:
            self.assertIn('error',self.save(**props))

    def test_meeting_opt_in(self):
        req=dict(action='join',expert='product',invite='123 456 789',minutes=60,auto=True)
        self.assertIn('error',request('u',req))
        self.save(meeting=True)
        j=request('u',req)
        self.assertEqual(j['expertName'],self.role['name'])
        self.assertNotIn('rolePrompt',j)
        self.assertEqual(env['jobs'][j['id']]['rolePrompt'],self.role['prompt'])

    def test_config_pinned(self):
        r=self.save(runtime='multica-pi',memory='独立偏好')['role']
        bind=dict(action='expert-bind',session='s',id=r['id'],rev=r['rev'])
        self.assertIn('role',request('u',bind))
        self.assertIn('error',request('u',bind))
        self.role=r
        self.save(prompt='新的职责')
        fetch=dict(action='expert-get',session='s')
        self.assertEqual(request('u',fetch)['role'],r)
        self.assertIsNone(request('another',fetch)['role'])
