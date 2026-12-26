import json
from datetime import datetime
from pathlib import Path
import re
import runpy
import subprocess
import tempfile
import time
import unittest
from unittest.mock import Mock,patch

root=Path(__file__).resolve().parents[1]/'deploy'
app=runpy.run_path(str(root/'inbox_assistant.py'))
peer=runpy.run_path(str(root/'inbox_peer.py'))
mod=app['steward']
clock=int(datetime(2026,12,24,9,0,tzinfo=mod['ZONE']).timestamp())


class Steward(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.home=Path(d.name)
        self.relay=Mock(cfg=dict(owner='only',app='a',self='me',model='magpie/test'),router=None)
        self.snap=dict(enabled=True,items=[],count=0)
        self.relay.handle.return_value=self.snap
        b=app['Assistant'](self.relay,self.home,peer['save'])
        self.assertIsNone(b.board)
        b.path.with_suffix('.steward').touch()
        self.boot()
        self.row=dict(id='r',chat='c',mid='om_demo',name='示例联系人',sender='同事',phase='ready',
                      text='麻烦帮我检查一下',draft='我明天给你确认',created=clock-30)
        self.snap['items']=[self.row]

    def test_project_review(self):
        owner='00000000-0000-0000-0000-000000000001'
        self.bot.cfg['owner']=owner
        with patch.dict('os.environ',XDG_CONFIG_HOME=str(self.home)):
            info={}
            goal='调研各个产品，给出新思路'
            answer=self.bot.answer('项目管家 '+goal,self.snap,info=info)
            kind,body=app['owner_payload'](answer,info)
            self.assertEqual(kind,'interactive')
            url=body['elements'][-1]['actions'][0]['url']
            self.assertTrue(url.endswith('#steward/draft-'+info['ticket']))
            self.assertNotIn(goal,json.dumps(body,ensure_ascii=False))
            file=self.home/'easyfleet/steward/drafts'/mod['digest'](owner+'.'+info['ticket'])
            self.assertEqual(file.read_text(),goal)
            self.assertEqual(file.stat().st_mode & 0o777,0o600)
            self.bot.consult.assert_not_called()
            self.assertIsNone(mod['project_draft'](self.bot,'调研某个项目',{},re.compile('secret')))
            self.assertIn('敏感',mod['project_draft'](self.bot,'所有项目 secret',{},re.compile('secret')))
            with patch.dict(mod,project_draft=Mock(side_effect=AssertionError('not a direct message'))):
                self.bot.answer('好的',self.snap,plain_turn=False)

    def boot(self):
        self.bot=app['Assistant'](self.relay,self.home,peer['save'])
        self.bot.send=Mock(return_value='om_card')
        self.bot.patch=Mock()
        self.bot.summarize=Mock(return_value='共同建议')
        self.bot.consult=Mock(side_effect=lambda role,q:role['name']+'建议')
        self.board=self.bot.board

    def cmd(self,text,now=clock):
        return self.board.command(text,self.snap,now,{})

    def test_confirmed_only_and_private_persistence(self):
        self.assertIn('待确认草稿',self.cmd('工作简报'))
        self.assertNotIn('我的承诺',self.cmd('工作简报'))
        self.assertFalse(self.board.path.exists())
        for phase in ['failed','sending','uncertain','dismissed','sent']:
            self.row['phase']=phase
            self.assertNotIn('我的承诺',self.cmd('工作简报'))
        self.row['receipt']='om_sent'
        self.assertIn('我的承诺',self.cmd('工作简报'))
        self.assertIn('12-25',self.cmd('我的承诺'))
        self.assertEqual(1,len(self.board.data['tasks']))
        self.assertNotIn(self.row['text'],self.board.path.read_text())
        self.assertEqual(self.board.path.stat().st_mode & 0o777,0o600)
        self.boot()
        self.snap['items']=[]
        self.assertIn('我的承诺',self.cmd('工作简报',clock+2*86400))
        self.assertFalse('我的承诺' in self.cmd('工作简报',clock+31*86400))

    def test_waiting_activity_only_same_chat(self):
        self.row.update(phase='sent',receipt='om_sent',draft='麻烦你提供报价')
        self.assertIn('等对方回复',self.cmd('工作简报'))
        self.snap['items'].append(dict(self.row,id='r2',mid='om_new',chat='other',created=clock,phase='ready'))
        self.assertNotIn('有新消息',self.cmd('等谁回复'))
        self.snap['items'][1]['chat']='c'
        self.assertIn('有新消息',self.cmd('等谁回复'))

    def test_manual_completion_is_separate(self):
        key=re.search(r'#[0-9a-f]+',self.cmd('工作简报'))[0]
        self.assertIn('已完成',self.cmd('完成 '+key))
        self.assertEqual('ready',self.row['phase'])
        self.assertNotIn(self.row['text'],self.board.path.read_text())
        self.assertNotIn('待确认草稿',self.cmd('工作简报'))
        self.assertIn('我来处理',self.cmd('恢复 '+key))
        self.bot.send.assert_not_called()
        self.relay.handle.assert_not_called()

    def test_notes_and_paging(self):
        self.assertIn('去掉',self.cmd('记待办 token=hidden'))
        for i in range(8):
            self.cmd('记待办 看计划'+str(i))
        self.assertIn('工作简报 2',self.cmd('工作简报'))
        self.assertIn('看计划',self.cmd('工作简报 2'))
        self.assertIn('没有这一页',self.cmd('工作简报 0'))
        self.assertIn('我的承诺',self.cmd('记承诺 明天交报告'))
        self.assertIn('等对方回复',self.cmd('记跟进 等对方确认'))
        self.assertIn('未找到',self.cmd('完成 #12345678'))
        self.boot()
        self.assertIn('明天交报告',self.cmd('我的承诺'))
        self.assertIn('等对方确认',self.cmd('等谁回复'))

    def test_daily_window_restart_and_empty(self):
        brief=lambda t:self.board.observe(self.snap,t,{})
        self.assertIsNone(brief(clock-1))
        self.snap['enabled']=False
        self.assertIsNone(brief(clock))
        self.snap['enabled']=True
        self.snap['items']=[]
        self.assertIsNone(brief(clock))
        self.assertEqual(self.board.data['sent'],str(mod['day'](clock)))
        self.board.data.pop('sent')
        self.cmd('记待办 开会')
        self.assertIsNotNone(brief(clock))
        self.boot()
        self.assertIsNone(brief(clock+55))
        self.assertIsNone(brief(clock+86400+3600))
        self.cmd('关闭晨报')
        self.assertIsNone(brief(clock+86400))
        self.cmd('开启晨报')
        self.assertIsNotNone(brief(clock+86400))

    def test_morning_only_owner_dedup_on_timeout(self):
        self.bot.send.side_effect=TimeoutError()
        with patch('time.time',return_value=clock):
            self.bot.update_board(self.snap)
            self.bot.update_board(self.snap)
        self.bot.send.assert_called_once()
        kind,body,key=self.bot.send.call_args.args
        self.assertTrue(key.startswith('ef-brief-'))
        self.assertIn('工作简报',str(body))
        self.assertNotIn('确认发送',str(body))
        self.assertIn('晨报',self.bot.notice())

    def test_urgent_first_and_sensitive(self):
        self.snap['items'].extend([dict(self.row,id='s',text='token=secret'),dict(self.row,id='urgent',text='紧急 停机')])
        text=self.cmd('工作简报')
        self.assertLess(text.index('紧急'),text.index(self.row['text']))
        self.assertNotIn('secret',text)

    def test_opt_in_scoped_to_owner(self):
        self.cmd('记待办 不能跨账号')
        for key in ('owner','self','app'):
            old=self.relay.cfg[key]
            self.relay.cfg[key]='another'
            self.boot()
            self.assertIsNone(self.bot.board)
            self.relay.cfg[key]=old

    def ask(self,q):
        info={}
        return self.bot.answer(q,self.snap,info=info),info

    def test_expert_rules_and_unrelated(self):
        for q,role in [('帮我写测试用例','QA 专家'),('产品设计怎么做','产品专家'),('整理会议纪要','会议专家'),
                       ('请做交互设计','UI/UX 专家'),('分析技能包安全','技能评测专家'),('拆技术要求书','售前方案专家')]:
            _,info=self.ask(q)
            self.assertEqual(info['name'],role)
        self.assertFalse(self.bot.dispatch.recommend('产品专家群里的消息'))
        self.assertFalse(self.bot.dispatch.recommend('meter项目现在存在什么问题不'))
        self.assertFalse(self.bot.dispatch.recommend('今天天气如何'))
        self.bot.send.assert_not_called()

    def business_roles(self):
        roles=list(self.bot.dispatch.profiles(self.home,'only'))
        for key,name in mod['BUSINESS'].items():
            self.bot.dispatch.business[key]=key+'_one'
            roles.append(dict(id=key+'_one',name=name,model='magpie/zcode/GLM-5.3-Flash',
                              runtime='mac-pi' if key=='delivery' else 'factory-mac',
                              project='',sources=[],meeting=False,rev=1))
        self.bot.path.with_suffix('.meter').write_text('delivery_one')
        self.bot.dispatch.meter_pi='delivery_one'
        self.bot.dispatch.profiles=lambda *_:roles
        self.bot.dispatch.context_enabled=True
        return roles

    def test_native_owner_questions_and_follow_up_use_session(self):
        roles=self.business_roles()
        for role in roles:
            if role['id'].endswith('_one'):
                role['runtime']='00000000-0000-4000-8000-000000000001'
        ask=self.bot.dispatch.sessions.ask=Mock(return_value='native')
        for q in ('Meter 怎么读取数据','技能市场看这个链接','售前方案'):
            self.assertEqual(self.ask(q)[0],'native')
            self.assertEqual(ask.call_args.args[1:],(q,'steward'))
        with patch.dict(self.bot.dispatch.follow_up.__globals__,relation=lambda *_:'source'):
            self.assertEqual(self.ask('你看的啥')[0],'native')
            self.assertEqual(ask.call_args.args[1:],('你看的啥','steward'))
        self.bot.consult.assert_not_called()

    def test_business_single_context(self):
        self.business_roles()
        for query,name in [('技能市场执行并验收这个包','技能市场专家'),('蓝电 SOR 复核','售前专家')]:
            self.bot.consult.reset_mock()
            _,info=self.ask(query)
            self.assertEqual(info['name'],name)
            self.bot.consult.assert_called_once()
            self.assertNotIn(self.row['text'],self.bot.consult.call_args.args[1])
        with patch.object(self.bot,'meter_answer',return_value='meter') as meter:
            self.assertEqual(self.ask('赛豆交付执行并验收')[0],'meter')
            meter.assert_called_once()
        self.bot.send.assert_not_called()

    def test_business_binding_and_no_substitution(self):
        roles=self.business_roles()
        self.assertEqual(self.bot.dispatch.recommend('蓝电售前方案'),['presales'])
        self.assertEqual(self.bot.dispatch.recommend('技能上架工厂是否能上架'),['skills'])
        self.assertEqual(self.bot.dispatch.recommend('技能市场群历史消息'),[])
        self.assertEqual(self.bot.dispatch.recommend('Meter 现在如何读取 Router'),[])
        next(r for r in roles if r['id']=='skills_one')['model']='magpie/other'
        self.assertIn('未绑定',self.ask('技能市场执行并验收')[0])
        self.bot.consult.assert_not_called()

    def test_skills_link_owner_only(self):
        self.business_roles()
        q='帮我上架一下https://github.com/demo/example 这个技能吧'
        self.bot.consult.side_effect=None
        self.bot.consult.return_value='已查'
        answer,info=self.ask(q)
        self.assertEqual(info['name'],'技能市场专家')
        self.assertEqual(self.bot.consult.call_args.kwargs,dict(owner_text=q,repository={}))
        role=self.bot.dispatch.roles()['skills']
        self.bot.dispatch.consult(role,q)
        self.assertEqual(self.bot.consult.call_args.kwargs,{})

    def test_business_offline(self):
        self.business_roles()
        self.bot.consult.side_effect=FileNotFoundError()
        self.assertIn('MacBook Pro 未连接',self.ask('技能市场复核')[0])
        self.bot.consult.assert_called_once()
        self.bot.send.assert_not_called()

    def test_jev_tags_only(self):
        work=self.bot.dispatch.work
        with patch.dict(work,{'classify':Mock(return_value=('presales','Jev'))}):
            self.assertEqual(self.ask('张三的需求方案报价')[1]['name'],'售前方案专家')
            tags=work['classify'].call_args.args[0]
            self.assertTrue(all(type(t)==int for t in tags))

    def test_jev_context_minimization_and_untrusted_choices(self):
        work=self.bot.dispatch.work
        key=self.home/'router.key'
        key.write_text('fixture-key')
        route=('https://example.invalid/test',key)
        turn=mod['ExpertTurn']('qa',('internal-id',1),'analysis',time.time(),0,
                               '模拟前文不应外发','模拟答复不应外发')
        with patch('urllib.request.build_opener') as opener:
            request=opener.return_value.open
            read=request.return_value.__enter__.return_value.read
            for choice,score,want in [('follow',.86,'follow'),('source',.97,'source'),
                                      ('switch',1,'switch'),('follow',.84,'unclear'),
                                      ('follow',True,'unclear'),('send',1,'unclear')]:
                read.return_value=json.dumps(dict(answers=dict(relation=dict(
                    type='choice',choice=choice,confidence=score)))).encode()
                self.assertEqual(mod['relation'](work,route,turn,'再展开第三点呢'),want)
            payload=json.loads(request.call_args.args[0].data)
            self.assertIn('QA 专家',payload['state'])
            self.assertIn('再展开第三点呢',payload['state'])
            for private in ('模拟前文','模拟答复','internal-id','fixture-key','模拟联系人'):
                self.assertNotIn(private,str(payload))
            self.assertEqual(request.call_args.kwargs['timeout'],1.2)
            request.side_effect=TimeoutError
            self.assertEqual(mod['relation'](work,route,turn,'这个呢'),'unclear')
            request.reset_mock()
            for q in ('密码是什么','验证码1234','看看群里的','看下聊天记录','把附件看一下',
                      'https://example.invalid', '123456789','原文如下','@测试','长'*81):
                self.assertEqual(mod['relation'](work,route,turn,q),'skip')
            request.assert_not_called()

    def test_context_same_specialist_and_explicit_switch(self):
        self.bot.dispatch.context_enabled=True
        with patch.dict(mod['Dispatch'].follow_up.__globals__,
                        relation=Mock(side_effect=['follow','source'])) as g:
            self.ask('帮我写测试用例')
            _,info=self.ask('哪些边界容易漏掉')
            self.assertEqual(info['name'],'QA 专家')
            self.assertIn('帮我写测试用例',self.bot.consult.call_args.args[1])
            self.assertIn('QA 专家',self.ask('你是怎么得到这些的')[0])
            _,info=self.ask('产品设计怎么做')
            self.assertEqual(info['name'],'产品专家')
            self.assertNotIn('测试用例',self.bot.consult.call_args.args[1])
            self.assertEqual(g['relation'].call_count,2)
        self.bot.relay.handle.assert_not_called()

    def test_jev_opt_in_and_task_boundaries(self):
        self.assertFalse(self.bot.dispatch.context_enabled)
        self.ask('设计测试用例')
        self.assertIsNone(self.bot.expert_turn)
        self.bot.dispatch.context_enabled=True
        with patch.dict(mod['Dispatch'].follow_up.__globals__,relation=Mock()) as g:
            self.ask('设计测试用例')
            self.ask('记待办 明天确认一下')
            self.assertIsNone(self.bot.expert_turn)
            self.ask('设计测试用例')
            self.ask('工作简报')
            self.assertIsNone(self.bot.expert_turn)
            self.ask('设计测试用例')
            self.ask('你知道密码吗')
            self.assertIsNone(self.bot.expert_turn)
            g['relation'].assert_not_called()

    def offer(self):
        text,info=self.ask('产品专家和QA专家一起看看需求')
        kind,payload=app['owner_payload'](text,info)
        self.assertEqual(kind,'interactive')
        self.bot.dispatch.register('om_card',info)
        value=payload['elements'][-1]['actions'][0]['value']
        return dict(type='card.action.trigger',message_id='om_card',operator_id='me',action_value=json.dumps(value))

    def test_verified_click_once_and_partial_failure(self):
        event=self.offer()
        self.bot.click(dict(event,operator_id='other'))
        self.bot.click(dict(event,message_id='other'))
        self.bot.consult.assert_not_called()
        self.bot.consult.side_effect=lambda r,q: '产品建议' if r['id']=='product' else 1/0
        self.bot.click(event)
        self.assertTrue(self.bot.dispatch.busy.acquire(timeout=2))
        self.bot.dispatch.busy.release()
        self.bot.click(event)
        self.assertEqual(self.bot.consult.call_count,2)
        self.assertIn('产品建议',str(self.bot.patch.call_args))
        self.assertIn('没有返回结果',str(self.bot.patch.call_args))
        self.bot.send.assert_not_called()
        self.assertNotIn('inbox-confirm',str(self.relay.handle.call_args_list))

    def test_pause_and_expired(self):
        event=self.offer()
        self.snap['enabled']=False
        self.bot.click(event)
        self.assertTrue(self.bot.dispatch.busy.acquire(timeout=2))
        self.bot.dispatch.busy.release()
        self.bot.consult.assert_not_called()
        self.snap['enabled']=True
        event=self.offer()
        with patch('time.monotonic',return_value=time.monotonic()+601):
            self.bot.click(event)
        self.assertIn('过期',str(self.bot.patch.call_args))
        self.bot.consult.assert_not_called()

    def test_progress_and_synthesis(self):
        self.bot.click(self.offer())
        self.assertTrue(self.bot.dispatch.busy.acquire(timeout=2))
        self.bot.dispatch.busy.release()
        titles=[call.args[1]['header']['title']['content'] for call in self.bot.patch.call_args_list]
        self.assertEqual(titles,['专家分析中','专家分析 · 1/2','管家正在汇总','管家汇总 · 已返回 2/2'])
        self.assertIn('共同建议',str(self.bot.patch.call_args))
        self.bot.summarize.assert_called_once()
        self.bot.send.assert_not_called()

    def test_timeout_excluded_from_combined_result(self):
        def answer(role,question):
            if role['id']=='meeting':
                raise subprocess.TimeoutExpired('model',50)
            return role['name']+'建议'
        self.bot.consult.side_effect=answer
        _,info=self.ask('请会议专家、产品专家、QA专家联合分析')
        self.bot.dispatch.busy.acquire()
        self.bot.dispatch.run('om_card',info,0,self.bot.epoch)
        self.assertIn('响应超时',str(self.bot.patch.call_args))
        self.assertIn('已返回 2/3',str(self.bot.patch.call_args))
        self.assertEqual(2,len(self.bot.summarize.call_args.args[1]))
        self.assertNotIn('超时',str(self.bot.summarize.call_args))

    def test_choice_and_background_scope(self):
        self.bot.dispatch.background='项目背景样例'
        role=self.bot.dispatch.roles
        self.bot.dispatch.roles=lambda:dict(role(),meter=dict(name='Meter 项目专家',id='x',rev=1))
        self.bot.dispatch.aliases=('示例客户',)
        text,info=self.ask('示例客户这个项目怎么推进')
        _,payload=app['owner_payload'](text,info)
        self.bot.dispatch.register('om_card',info)
        value=payload['elements'][-1]['actions'][2]['value']
        self.bot.click(dict(type='card.action.trigger',message_id='om_card',operator_id='me',action_value=json.dumps(value)))
        self.assertTrue(self.bot.dispatch.busy.acquire(timeout=2))
        self.bot.dispatch.busy.release()
        self.bot.consult.assert_called_once()
        self.assertEqual(self.bot.consult.call_args.args[0]['id'],'product')
        self.assertIn('项目背景样例',self.bot.consult.call_args.args[1])
        self.ask('帮我写一份测试用例')
        self.assertNotIn('项目背景样例',self.bot.consult.call_args.args[1])

    def test_pause_and_missing_receipt_do_not_produce_commitments(self):
        self.row.update(phase='sent',identity='bot',receipt='om_receipt')
        self.assertNotIn('我的承诺',self.cmd('工作简报'))
        self.row.update(identity='user',draft='我暂时无法确认')
        self.assertNotIn('我的承诺',self.cmd('工作简报'))
        self.row.update(phase='uncertain')
        key=re.search(r'#[0-9a-f]+',self.cmd('工作简报'))[0]
        self.assertIn('待核对',self.cmd('完成 '+key))
        self.snap['enabled']=False
        self.assertIsNone(self.board.observe(self.snap,clock,{}))

    def test_expert_does_not_touch_draft(self):
        self.row.update(text='检查测试用例',created=int(time.time())-1)
        key=re.search(r'#[0-9a-f]+',self.ask('工作简报')[0])[0]
        self.assertEqual(self.ask('分析 '+key)[1]['name'],'QA 专家')
        self.assertNotIn(self.row['draft'],str(self.bot.consult.call_args))
        self.assertEqual(self.row['phase'],'ready')
        self.bot.send.assert_not_called()


if __name__=='__main__':
    unittest.main()
