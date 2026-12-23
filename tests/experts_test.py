import json
import runpy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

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

    def test_alice_pi_binding_and_offline(self):
        self.assertIn('error',self.save(runtime='alice-pi'))
        peer=Mock(cfg=dict(owner='u'))
        peer.pi_online.return_value=True
        with patch.dict(env,inbox=peer):
            self.assertTrue(request('u',dict(action='experts'))['alicePi']['online'])
            self.assertIsNone(request('another',dict(action='experts'))['alicePi'])
            for extra in (dict(model='other'),dict(project='p')):
                self.assertIn('error',self.save(runtime='alice-pi',**extra))
            role=self.save(runtime='alice-pi')['role']
            req=dict(action='expert-chat',id=role['id'],text='测试',rev=role['rev'])
            self.assertIn('error',request('u',dict(req,refs='forbidden')))
            self.assertIn('error',request('u',dict(req,rev=0)))
            self.assertIn('error',request('u',dict(req,action='expert-bind',session='s')))
            peer.pi_online.return_value=False
            self.assertIn('error',request('u',req))
            peer.expert.assert_not_called()
            self.role=role
            self.assertEqual(self.save(runtime='mini')['role']['runtime'],'mini')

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

    def test_business_pairs_are_explicit_project_scoped_and_stable(self):
        ids=set()
        for lane in ('skills','delivery','presales'):
            req=dict(action='expert-factory',project='p1',factory=lane)
            self.assertTrue(request('u',req)['missing'])
            pair=request('u',dict(req,create=True))
            self.assertEqual(pair,request('u',dict(req,create=True)))
            self.assertTrue(request('another',req)['missing'])
            self.assertTrue(request('u',dict(req,project='p2'))['missing'])
            for role in pair.values():
                ids.add(role['id'])
                self.assertEqual(role['runtime'],'mini')
                self.assertEqual(role['project'],'p1')
        self.assertEqual(len(ids),6)
        review=pair['review']
        request('u',dict(action='expert-save',profile=dict(review,memory='独立验收')))
        self.assertEqual(request('u',req)['review']['memory'],'独立验收')
        self.assertIn('error',request('u',dict(req,factory='unknown',create=True)))

    def test_business_context_is_private_and_has_no_chat_or_runtime(self):
        role=dict(self.role,id='skill',name='技能市场专家',rev=2,prompt='test',memory='short')
        peer=Mock()
        bot=peer.assistant
        bot.cfg=dict(owner='u')
        bot.dispatch.business={'skills':'skill'}
        bot.dispatch.roles.return_value={'skills':role}
        import re
        bot.dispatch.work={'SENSITIVE':re.compile('password')}
        req=dict(action='expert-context',id='skill',rev=2)
        with patch.dict(env,inbox=peer):
            self.assertEqual(request('u',req),dict(name='技能市场专家',context='test\n偏好：short'))
            self.assertIn('error',request('another',req))
            self.assertIn('error',request('u',dict(req,rev=1)))
            self.assertEqual(request('u',dict(action='expert-factory',factory='skills',project='x',create=True)),dict(role=role))
            role.update(memory='password')
            self.assertIn('error',request('u',req))
        bot.consult.assert_not_called()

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
