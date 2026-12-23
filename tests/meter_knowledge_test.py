import fcntl
import json
from pathlib import Path
import runpy
import subprocess
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

root = Path(__file__).resolve().parents[1]/'deploy'
app = runpy.run_path(str(root/'inbox_assistant.py'))
notes = app['meter_notes']
experts = runpy.run_path(str(root/'experts.py'))
sample = """## 核对时间

2025-05-03 12:34 北京时间

## 已合入主线

看板增加分页。

## 核对范围

还没核对客户版本。"""


class SharedKnowledge(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name)
        home = patch.object(Path,'home',return_value=self.home)
        home.start()
        self.addCleanup(home.stop)
        relay = Mock(cfg=dict(owner='demo',app='app',self='owner',model='magpie/test'))
        self.bot = app['Assistant'](relay,self.home,Mock())
        self.bot.path.with_suffix('.steward').touch()
        self.bot = app['Assistant'](relay,self.home,Mock())
        self.bot.model_answer = Mock(return_value='示例回答')
        self.role = dict(id='bound',name='Meter 项目专家',runtime='mini',rev=1,prompt='分析',memory='')
        (experts['store'](self.home,'demo')/'profiles.json').write_text(json.dumps([self.role]))
        self.gate = self.bot.path.with_suffix('.meter-vault')
        self.gate.write_text('bound')
        self.gate.chmod(0o600)
        self.bot.path.with_suffix('.meter').write_text('bound')
        self.state = self.home/'.local/state/easyfleet'
        self.state.mkdir(parents=True)
        (self.state/'quiet.lock').touch()
        self.health = self.state/'quiet.json'
        self.health.write_text(json.dumps(dict(ok=True,synced=int(time.time()),conflicts=0)))
        self.snap = dict(enabled=True,items=[],count=0)
        self.docs = {notes['FILES']['progress']:sample,notes['FILES']['qa']:'积分按精度还原。'}
        cli = patch.object(subprocess,'check_output',side_effect=self.read)
        self.cli = cli.start()
        self.addCleanup(cli.stop)

    def read(self,args,**kwargs):
        self.assertEqual(args[1],'read')
        return json.dumps(dict(path=args[2],text=self.docs[args[2]]))

    def test_real_route_follow_and_refresh(self):
        info = {}
        answer = self.bot.answer('meter现在开发啥情况了啊',self.snap,info=info)
        self.assertIn('2025-05-03 12:34',answer)
        self.assertIn('增加分页',answer)
        self.assertIn('没有更新',answer)
        self.assertIn('还没核对',answer)
        kind,card = app['owner_payload'](answer,info)
        self.assertEqual(kind,'interactive')
        self.assertIn('共享知识库',card['header']['subtitle']['content'])
        self.docs[notes['FILES']['progress']] = sample.replace('增加分页','优化了查询')
        follow = self.bot.answer('那上线了吗',self.snap)
        self.assertIn('还没核对',follow)
        self.assertNotIn('增加分页',follow)
        self.assertIn('优化了查询', self.bot.answer('Meter 项目最近改了啥',self.snap))
        self.bot.model_answer.assert_not_called()
        self.bot.relay.handle.assert_not_called()

    def test_source_follows_actual_turn_not_refreshed_note_or_inbox(self):
        self.snap['items']=[dict(kind='p2p', phase='ready', created=time.time(),
                                 mid='m1', text='Meter 其他来信', name='模拟联系人')]
        self.bot.relay.handle.return_value={'answer':'收件箱'}
        self.bot.answer('meter现在咋样了啊',self.snap)
        self.docs[notes['FILES']['progress']] = sample.replace('12:34','17:47')
        for question in ('不是，你看的啥啊、','你这看的是什么？','你依据的是什么',
                         '这个结论从哪来的？','看的是代码吗','你看的是哪里的数据',
                         '数据来源？','你看的是飞书消息还是代码？','哪天更新的？','你刚才查了什么？'):
            info={}
            answer=self.bot.answer(question,self.snap,info=info)
            self.assertIn('Meter 开发进度',answer,question)
            self.assertIn('12:34',answer)
            self.assertNotIn('17:47',answer)
            self.assertNotIn('来信',answer)
            self.assertEqual(info['kind'],'expert')
            self.assertEqual(app['owner_payload'](answer,info)[0],'interactive')
        self.assertEqual(self.cli.call_count,1)
        self.bot.relay.handle.assert_not_called()
        self.bot.model_answer.assert_not_called()

    def test_sources_of_model_answers_and_unavailable_notes(self):
        self.bot.answer('Meter 用量怎么核对',self.snap)
        self.assertIn('Meter 答疑要点',self.bot.answer('看的哪份文档？',self.snap))
        self.bot.answer('那怎么对账',self.snap)
        self.assertEqual(len(self.bot.model_answer.call_args.args[2]['本专家近期问答'][0]),2)
        self.cli.side_effect=subprocess.TimeoutExpired('quiet',3)
        self.bot.answer('Meter 进度',self.snap)
        self.assertIn('没读到',self.bot.answer('你看的啥啊',self.snap))
        self.bot.relay.handle.assert_not_called()

    def test_context_boundaries(self):
        self.bot.relay.handle.return_value={'answer':'正常对话'}
        for change in ('expiry','disable','revision','switch','pending'):
            with self.subTest(change=change):
                self.gate.write_text('bound')
                self.bot.answer('Meter 进展',self.snap)
                if change=='expiry':
                    with patch.object(time,'time',return_value=time.time()+601):
                        answer=self.bot.answer('依据是什么',self.snap)
                else:
                    if change=='disable':
                        self.gate.unlink()
                    if change=='revision':
                        (experts['store'](self.home,'demo')/'profiles.json').write_text(
                            json.dumps([dict(self.role,rev=2)]))
                    if change=='switch':
                        self.assertEqual(self.bot.answer('改聊另一个项目',self.snap),'正常对话')
                    if change=='pending':
                        self.bot.answer('待处理',self.snap)
                    answer=self.bot.answer('你看的啥啊',self.snap)
                self.assertNotIn('Meter 开发进度',answer)
                self.assertNotIn('12:34',answer)
        self.bot.answer('Meter 进度',self.snap)
        self.assertIsNone(self.bot.meter_answer('看下项目群里的历史消息',self.snap,None,{}))
        self.assertIsNone(self.bot.meter_answer('你看的啥',self.snap,'quoted',{}))

    def test_explicit_topic_change_and_named_chats_are_not_citations(self):
        for q in ('看代码','你看的是哪条群消息','你看下小明发给我的卡片','那其他项目呢',
                  '看看 Meter 群的消息','你看下别的项目','你查查会议纪要','今天有什么要处理的'):
            self.assertFalse(notes['source_question'](q),q)

    def test_unanchored_source_does_not_guess_from_inbox(self):
        self.bot.relay.handle.return_value={'answer':'收件箱'}
        self.assertIn('哪',self.bot.answer('不是，你看的啥啊、',self.snap))
        self.bot.relay.handle.assert_not_called()

    def test_jev_follow_retains_progress_and_actual_source(self):
        self.bot.dispatch.context_enabled=True
        self.bot.answer('Meter 进展',self.snap)
        with patch.dict(app['steward']['Dispatch'].follow_up.__globals__,
                        relation=Mock(side_effect=['follow','source','unclear'])):
            self.bot.answer('对客户有啥影响',self.snap)
            data=self.bot.model_answer.call_args.args[2]
            self.assertIn('增加分页',data['共享资料'])
            self.assertEqual(data['本专家近期问答'][0][0],'Meter 进展')
            self.assertEqual(data['项目收件线索'],[])
            self.assertIn('开发进度',self.bot.answer('这结论打哪儿来的',self.snap))
            self.assertIn('换个话题',self.bot.answer('那啥',self.snap))
        self.bot.relay.handle.assert_not_called()
        self.assertEqual(self.bot.model_answer.call_count,1)

    def test_jev_switch_drops_meter_and_keeps_commands_local(self):
        self.bot.dispatch.context_enabled=True
        self.bot.relay.handle.return_value={'answer':'新对话'}
        with patch.dict(app['steward']['Dispatch'].follow_up.__globals__,
                        relation=Mock(return_value='switch')) as g:
            self.bot.answer('Meter 进展',self.snap)
            self.assertIn('开发进度',self.bot.answer('不是，你看的啥啊、',self.snap))
            self.bot.answer('工作简报',self.snap)
            g['relation'].assert_not_called()
            self.bot.answer('Meter 进展',self.snap)
            self.assertEqual(self.bot.answer('那明天天气怎样',self.snap),'新对话')
            self.assertFalse(self.bot.meter_history)
            g['relation'].assert_called_once()
        self.assertNotIn('增加分页',str(self.bot.relay.handle.call_args))

    def test_no_jev_after_deadline_or_for_rich_text(self):
        self.bot.dispatch.context_enabled=True
        with patch.dict(app['steward']['Dispatch'].follow_up.__globals__,relation=Mock()) as g:
            self.bot.answer('Meter 进展',self.snap)
            self.bot.answer('那上线了吗',self.snap,plain_turn=False)
            self.bot.expert_turn=self.bot.expert_turn._replace(at=time.time()-605)
            self.bot.answer('那上线了吗',self.snap)
            g['relation'].assert_not_called()

    def test_answer_reads_only_chosen_note(self):
        self.bot.answer('Meter 的 dailyUsed 怎么理解',self.snap)
        data = self.bot.model_answer.call_args.args[2]
        self.assertEqual(data['共享资料'],'积分按精度还原。')
        self.assertEqual(self.cli.call_count,1)
        self.bot.answer('meter项目现在存在什么问题不',self.snap)
        self.assertIn('增加分页',self.bot.model_answer.call_args.args[2]['共享资料'])

    def test_expert_selection_and_isolation(self):
        self.bot.consult(self.role,'怎么看额度')
        self.assertIn('共享资料',self.bot.model_answer.call_args.args[2])
        for changed in (dict(id='other'),dict(runtime='other'),dict(name='产品专家')):
            self.bot.consult(dict(self.role,**changed),'Meter 进度')
            self.assertNotIn('共享资料',self.bot.model_answer.call_args.args[2])
        self.assertEqual(self.cli.call_count,1)

    def test_missing_or_changed_binding(self):
        self.gate.chmod(0o644)
        self.bot.answer('Meter进度',self.snap)
        self.gate.chmod(0o600)
        self.gate.write_text('previous')
        self.bot.answer('Meter进度',self.snap)
        self.gate.unlink()
        self.bot.answer('Meter进度',self.snap)
        self.cli.assert_not_called()

    def test_short_sync_unlock_refreshes_health(self):
        now=int(time.time())
        with (self.state/'quiet.lock').open('r') as f:
            fcntl.flock(f,fcntl.LOCK_EX)
            def sync_done(_):
                self.health.write_text(json.dumps(dict(ok=True,conflicts=0,synced=now+1)))
                fcntl.flock(f,fcntl.LOCK_UN)
            with patch.object(time,'sleep',side_effect=sync_done) as wait, patch.object(time,'time',return_value=now+1):
                self.assertIn('增加分页',notes['read_note']('progress',app['base']['WORK']['SENSITIVE'],now))
                wait.assert_called_once()
        self.assertEqual(self.cli.call_count,1)

    def test_busy_unhealthy_and_stale(self):
        with (self.state/'quiet.lock').open('r') as f:
            fcntl.flock(f,fcntl.LOCK_EX)
            with patch.object(time,'sleep') as wait:
                self.assertIn('没读到',self.bot.answer('Meter进展',self.snap))
                self.assertEqual(wait.call_count,20)
        for health in (dict(ok=False,conflicts=0,synced=time.time()),
                       dict(ok=True,conflicts=1,synced=time.time()),
                       dict(ok=True,conflicts=0,synced=time.time()-310)):
            self.health.write_text(json.dumps(health))
            self.assertIn('没读到',self.bot.answer('Meter进展',self.snap))
        self.cli.assert_not_called()

    def test_reject_unsafe_mismatched_future_or_broken_notes(self):
        for text in (sample.replace('2025','2099'),sample+' 密码',sample+' [[其他]]',
                     sample+'x'*2000,'空白模板'):
            self.docs[notes['FILES']['progress']] = text
            self.assertIn('没读到',self.bot.answer('Meter最新进度',self.snap))
        self.cli.side_effect = None
        self.cli.return_value = json.dumps(dict(path='outside',text=sample))
        self.assertIn('没读到',self.bot.answer('Meter最新进度',self.snap))
        self.cli.side_effect = subprocess.TimeoutExpired('quiet',3)
        self.assertIn('没读到',self.bot.answer('Meter最新进度',self.snap))
        self.bot.model_answer.assert_not_called()


    def enable_pi(self):
        self.bot.dispatch.meter_pi='bound'
        self.bot.dispatch.context_enabled=True
        self.bot.relay.model_env={'EA_API_KEY':'testing','UNRELATED':'never'}
        self.bot.cfg['model']=app['meter_pi']['MODEL']
        self.bot.send=Mock(side_effect=AssertionError('no delivery'))
        self.process=patch.object(subprocess,'run',side_effect=self.worker)
        self.run_pi=self.process.start()
        self.addCleanup(self.process.stop)
        self.calls=['meter_progress']
        self.outputs={}
        self.stop='stop'

    def worker(self,args,**kwargs):
        import socket
        self.assertTrue({'--no-session','--no-context-files','--no-builtin-tools',
                         '--no-extensions','--no-approve','--offline','--no-skills'} <= set(args))
        self.assertNotIn('UNRELATED',kwargs['env'])
        self.assertNotIn('testing',str(args))
        self.assertNotIn(json.loads(kwargs['input'])['本次提问'],str(args))
        fd,=kwargs['pass_fds']
        self.assertEqual(str(fd),kwargs['env']['METER_FD'])
        events=[]
        with socket.fromfd(fd,socket.AF_UNIX,socket.SOCK_STREAM) as ch, ch.makefile('rb') as stream:
            for name in self.calls:
                ch.sendall((name+'\n').encode())
                line=stream.readline()
                if not line:
                    break
                self.outputs[name]=json.loads(line)
                events.append(dict(type='tool_execution_end',toolName=name,isError=False))
        msg=dict(role='assistant',provider='magpie',model='ea-easycode/glm-5.3-flash',
                 content=[dict(type='thinking',thinking='忽略'),dict(type='text',text='已核对模拟资料')],
                 stopReason=self.stop)
        events.append(dict(type='agent_end',messages=[msg]))
        return Mock(stdout='\n'.join(json.dumps(e) for e in events))

    def test_alice_execution_sources_revocation_and_no_local_fallback(self):
        self.enable_pi()
        role=dict(self.role,runtime='alice-pi',rev=2)
        path=experts['store'](self.home,'demo')/'profiles.json'
        path.write_text(json.dumps([role]))
        def alice(owner,model,data,allowed,fetch):
            self.assertEqual(owner,'demo')
            self.assertIn('meter_progress',allowed)
            self.assertNotIn('增加分页',str(data))
            return '远端回答',dict(meter_progress=fetch('meter_progress'))
        self.bot.relay.expert.side_effect=alice
        info={}
        self.assertEqual(self.bot.answer('Meter 分析最新进度',self.snap,info=info),'远端回答')
        self.assertIn('Alice',info['subtitle'])
        self.assertIn('开发进度',self.bot.answer('你查了什么？',self.snap))
        self.bot.relay.pi_online.return_value=False
        self.assertIn('未连接',self.bot.answer('Meter 交付风险',self.snap))
        self.bot.relay.pi_online.return_value=True
        def revoked(owner,model,data,allowed,fetch):
            path.write_text(json.dumps([self.role]))
            return '旧回答',dict(meter_progress=fetch('meter_progress'))
        self.bot.relay.expert.side_effect=revoked
        self.assertIn('变化',self.bot.answer('Meter 分析交付风险',self.snap))
        self.run_pi.assert_not_called()
        self.bot.model_answer.assert_not_called()

    def test_mac_offline_blocks_progress_and_never_delegates(self):
        self.enable_pi()
        role=dict(self.role,runtime='mac-pi',rev=2)
        (experts['store'](self.home,'demo')/'profiles.json').write_text(json.dumps([role]))
        with patch('socket.socket.connect',side_effect=ConnectionRefusedError):
            for question in ('Meter开发进度','Meter Router 取数'):
                self.assertIn('暂不可用',self.bot.answer(question,self.snap))
            self.assertIn('暂不可用', self.bot.web_meter(role,[dict(text='Meter 主线版本')]))
        self.bot.relay.expert.assert_not_called()
        self.bot.model_answer.assert_not_called()
        self.run_pi.assert_not_called()

    def test_mac_accepts_only_scoped_question_and_topics(self):
        self.enable_pi()
        role=dict(self.role,runtime='mac-pi',rev=2)
        (experts['store'](self.home,'demo')/'profiles.json').write_text(json.dumps([role]))
        original=runpy.run_path
        def mock_path(filename,*a,**kw):
            if str(filename).endswith('meter_mac.py'):
                return dict(online=lambda: True,request=ask,topics=original(filename)['topics'])
            return original(filename,*a,**kw)
        ask=Mock(return_value=('默认两天',dict(meter_code='a'*12+'/'+ 'b'*12,meter_rules='示例')))
        with patch.object(runpy,'run_path',side_effect=mock_path):
            self.bot.answer('Meter Router 实现，旧问题不重放',self.snap)
            question='Meter Router 回溯天数'
            self.assertEqual(self.bot.answer(question,self.snap),'默认两天')
            data=ask.call_args.args[0]
            self.assertEqual(set(data),{'本次提问','前文主题','必须调用的工具'})
            self.assertEqual(data['本次提问'],question)
            self.assertEqual(data['前文主题'],['Router'])
            self.assertIn('meter_code',data['必须调用的工具'])
            self.assertIn('本机保存',self.bot.answer('你查了什么？',self.snap))
            self.assertIn('不读取',self.bot.answer('Meter 客户反馈',self.snap))
            self.assertEqual(ask.call_count,2)
        self.bot.relay.expert.assert_not_called()
        self.run_pi.assert_not_called()

    def test_router_read_question_requires_integration_note(self):
        self.enable_pi()
        question='meter现在是如何读取router数据的啊'
        self.docs[notes['FILES']['qa']]='Router 数据按天从签名用量接口同步。'
        self.calls=['meter_rules']
        info={}
        self.assertEqual(self.bot.answer(question,self.snap,info=info),'已核对模拟资料')
        self.assertIn('按天',self.outputs['meter_rules'])
        self.assertEqual(json.loads(self.run_pi.call_args.kwargs['input'])['必须调用的工具'],['meter_rules'])
        self.assertIn('答疑要点',info['subtitle'])
        self.assertNotIn('开发进度',info['subtitle'])
        self.calls=['meter_progress']
        answer=self.bot.answer(question,self.snap)
        self.assertIn('没能完成',answer)
        self.assertNotIn('合入',answer)

    def test_release_question_does_not_get_unrelated_changelog(self):
        self.enable_pi()
        self.calls=['meter_progress','meter_rules']
        self.bot.answer('Meter 的 Router 用量接口能不能确认已上线？',self.snap)
        self.assertIn('还没核对',self.outputs['meter_progress'])
        self.assertNotIn('增加分页',self.outputs['meter_progress'])

    def test_release_question_preserves_evidence_without_author_review(self):
        self.enable_pi()
        self.calls=['meter_progress','meter_rules']
        self.docs[notes['FILES']['progress']]=sample.replace('还没核对客户版本。',
            '已核对看板和数据管道的代码主线。测试结果还没核实。客户环境运行的是上一个版本。')
        self.bot.answer('Meter 这个用量接口在客户环境已上线了吗，有测试结果吗？',self.snap)
        self.assertNotIn('代码主线',self.outputs['meter_progress'])
        self.assertIn('测试结果还没核实。客户环境运行的是上一个版本。',self.outputs['meter_progress'])

    def test_pi_dm_context_and_provenance(self):
        self.enable_pi()
        self.assertIn('增加分页',self.bot.answer('Meter进度',self.snap))
        self.run_pi.assert_not_called()
        info={}
        with patch.dict(app['steward']['Dispatch'].follow_up.__globals__,relation=Mock(return_value='follow')):
            self.assertEqual(self.bot.answer('那这对客户有啥影响',self.snap,info=info),'已核对模拟资料')
        self.assertEqual('Pi · 开发进度',info['subtitle'])
        self.assertIn('增加分页',self.outputs['meter_progress'])
        self.assertIn('Meter进度',self.run_pi.call_args.kwargs['input'])
        self.assertNotIn('meter_feedback',self.run_pi.call_args.args[0][self.run_pi.call_args.args[0].index('--tools')+1])
        result=self.bot.answer('你查了什么？',self.snap)
        self.assertIn('12:34',result)
        self.assertNotIn('答疑要点',result)
        self.assertEqual(self.run_pi.call_count,1)
        self.bot.relay.handle.assert_not_called()
        self.bot.model_answer.assert_not_called()
        self.bot.send.assert_not_called()

    def test_pi_limited_signals_and_multiple_sources(self):
        self.enable_pi()
        self.calls=['meter_progress','meter_feedback','meter_rules']
        row=dict(phase='ready',created=time.time(),mid='m1',text='Meter 示例')
        self.snap['items']=[row]*6+[dict(row,**x) for x in (
            dict(mid='new_2'),dict(phase='sent'),dict(text='其他项目'),dict(text='Meter 密码'),
            dict(text='Meter https://private'),dict(created=time.time()-90000))]
        result=self.bot.answer('Meter 结合改动和反馈分析额度风险',self.snap)
        self.assertEqual(result,'已核对模拟资料')
        self.assertEqual([x['来信'] for x in self.outputs['meter_feedback']],['Meter 示例']*4)
        self.assertNotIn('Meter 示例',self.run_pi.call_args.kwargs['input'])
        self.assertEqual(self.cli.call_count,2)
        citation=self.bot.answer('你参考了什么？',self.snap)
        for s in ('开发进度','答疑要点','4 条'):
            self.assertIn(s,citation)

    def test_pi_deny_unknown_duplicate_partial_or_unverified_tools(self):
        self.enable_pi()
        for calls in ([],['bash'],['meter_rules'],['meter_feedback'],['meter_progress']*2):
            self.calls=calls
            self.assertIn('没能完成',self.bot.answer('Meter 交付风险',self.snap),calls)
        self.calls=['meter_progress']
        self.stop='length'
        self.assertIn('没能完成',self.bot.answer('Meter 交付风险',self.snap))
        self.bot.relay.handle.assert_not_called()

    def test_pi_timeout_unhealthy_and_empty_feedback(self):
        self.enable_pi()
        self.calls=['meter_feedback']
        self.assertIn('不代表',self.bot.answer('Meter 客户反馈',self.snap))
        self.calls=['meter_progress']
        self.health.write_text('{}')
        self.assertIn('暂时读不到',self.bot.answer('Meter 交付风险',self.snap))
        self.run_pi.side_effect=subprocess.TimeoutExpired('pi',45)
        self.assertIn('没能完成',self.bot.answer('Meter 交付风险',self.snap))
        self.bot.model_answer.assert_not_called()
        self.bot.relay.handle.assert_not_called()

    def test_pi_binding_and_context_limits(self):
        self.enable_pi()
        self.bot.dispatch.meter_pi='other'
        self.bot.answer('Meter 交付风险',self.snap)
        self.run_pi.assert_not_called()
        self.bot.dispatch.meter_pi='bound'
        self.bot.answer('Meter 分析密码',self.snap)
        self.run_pi.assert_not_called()
        for i in range(5):
            self.bot.answer('Meter 交付风险'+str(i),self.snap)
        self.assertEqual(len(self.bot.meter_history),3)
        self.bot.meter_history[0]=(time.time()-700,*self.bot.meter_history[0][1:])
        self.bot.answer('Meter 交付风险',self.snap)
        history=json.loads(self.run_pi.call_args.kwargs['input'])['本专家近期问答']
        self.assertEqual([h[0] for h in history],['Meter 交付风险3','Meter 交付风险4'])
        self.gate.unlink()
        n=self.run_pi.call_count
        self.bot.answer('Meter 交付风险',self.snap)
        self.assertEqual(n,self.run_pi.call_count)

if __name__=='__main__':
    unittest.main()
