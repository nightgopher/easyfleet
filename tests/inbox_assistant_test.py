import json
import runpy
import subprocess
import tempfile
import time
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock,patch

root=Path(__file__).resolve().parents[1]/'deploy'
bot=runpy.run_path(str(root/'inbox_assistant.py'))
peer=runpy.run_path(str(root/'inbox_peer.py'))


class TestBot(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home=Path(temp.name)
        self.relay=Mock(cfg=dict(owner='u',app='app',self='ou_owner',profile='profile'))
        self.row=dict(id='1',chat='oc_demo',who='ou_demo',sender='a',name='a',mid='om_m',
                      text='hi',draft='收到',token='tok',kind='p2p',phase='ready')
        self.relay.handle.return_value=dict(items=[self.row],enabled=True,count=1)
        self.bot=bot['Assistant'](self.relay,self.home,peer['save'])
        self.bot.send=Mock(return_value='om_card')
        self.bot.patch=Mock()
        self.bot.sync()
        self.action=dict(type='card.action.trigger',message_id='om_card',operator_id='ou_owner',
            action_value=json.dumps(self.bot.send.call_args.args[1]['elements'][-1]['actions'][0]['value']))

    def test_dedup_restart_and_approval(self):
        app=bot['Assistant'](self.relay,self.home,peer['save'])
        app.send=Mock()
        app.sync()
        app.send.assert_not_called()
        self.bot.click(self.action)
        self.bot.click(self.action)
        self.assertEqual(self.relay.handle.call_args.args,
            ('u',dict(action='inbox-confirm',id='1',token='tok',text='收到',format='text',identity='user')))
        self.bot.patch.assert_called_once()
        for status in ['sending','sent']:
            self.row.update(phase=status,token='')
            self.bot.sync()
        self.assertIn('已发送',str(self.bot.patch.call_args))
        self.assertNotIn('确认发送',str(self.bot.patch.call_args))
        self.bot.send.assert_called_once()

    def test_stale_other_user_other_card(self):
        self.relay.handle.reset_mock()
        for extra in [dict(operator_id='ou_b'),dict(message_id='om_fake'),dict(type='unknown')]:
            self.bot.click(dict(self.action,**extra))
        self.relay.handle.assert_not_called()
        self.row['draft']='其他草稿'
        self.bot.click(self.action)
        self.assertEqual(self.relay.handle.call_args.args[1]['action'],'inbox-list')
        self.bot.patch.assert_not_called()

    def test_failure_and_offline(self):
        self.relay.handle.side_effect=ConnectionError()
        self.bot.click(self.action)
        self.assertIn('结果未确认',str(self.bot.patch.call_args))
        self.relay.handle.side_effect=None
        self.row.update(phase='failed',reason='权限不足')
        self.bot.sync()
        self.assertIn('权限不足',str(self.bot.patch.call_args))
        self.assertNotIn('确认发送',str(self.bot.patch.call_args))

    def test_only_owner_new_private_text(self):
        m=dict(chat_id='oc_bot',sender=dict(id='ou_owner',sender_type='user'),
               create_time=str(self.bot.state['cursor']+1),message_id='om_new',
               msg_type='text',body=dict(content='{"text":"在吗"}'))
        self.relay.api.cli.return_value=dict(items=[
            dict(m,create_time='100'),dict(m,chat_id='oc_other'),
            dict(m,sender=dict(id='ou_other',sender_type='user')),dict(m,deleted=True),m])
        self.bot.send.reset_mock()
        self.bot.read('oc_bot')
        self.bot.read('oc_bot')
        self.assertEqual(self.bot.incoming.qsize(),1)
        self.bot.reply_one()
        self.bot.send.assert_called_once()
        self.assertIn('在的',str(self.bot.send.call_args))
        self.assertNotIn('inbox-confirm',str(self.relay.handle.call_args_list))

    def test_rich_greeting_and_unsupported_media(self):
        body=dict(title='',content=[[dict(tag='text',text='在吗？',style=['bold'])]],
                  content_v2='在吗？')
        post=dict(chat_id='oc_bot',sender=dict(id='ou_owner',sender_type='user'),
                  create_time=str(self.bot.state['cursor']+1),message_id='om_post',
                  msg_type='post',body=dict(content=json.dumps(body)))
        media=dict(post,message_id='om_photo',msg_type='image',body={})
        self.relay.api.cli.return_value=dict(items=[post,media])
        self.bot.send.reset_mock()
        for _ in range(2):
            self.bot.read('oc_bot')
        self.assertEqual(self.bot.incoming.qsize(),2)
        self.bot.reply_one()
        self.bot.reply_one()
        self.assertEqual(self.bot.send.call_count,2)
        self.assertIn('在的',str(self.bot.send.call_args_list[0]))
        self.assertIn('暂时无法完整读取',str(self.bot.send.call_args_list[1]))
        self.assertNotIn('owner-chat',str(self.relay.handle.call_args_list))

    def test_notification_only_wakes_for_bound_private_chat(self):
        self.bot.state['chat']='oc_mine'
        event=dict(type='im.message.receive_v1',sender_id='ou_owner',sender_type='user',
                   chat_id='oc_mine',chat_type='p2p',content='确认发送')
        self.bot.send.reset_mock()
        for extra in (dict(chat_id='oc_else'),dict(sender_id='ou_else'),dict(chat_type='group'),
                      dict(sender_type='bot'),dict(type='card.action.trigger')):
            self.bot.received(dict(event,**extra))
            self.assertFalse(self.bot.wake.is_set())
        self.bot.received(event)
        self.assertTrue(self.bot.wake.is_set())
        self.bot.send.assert_not_called()
        self.relay.api.cli.assert_not_called()

    def bind_meter(self):
        experts=runpy.run_path(str(root/'experts.py'))
        path=experts['store'](self.home,'u')/'profiles.json'
        role=dict(id='bound',name='Meter 项目专家',runtime='mini',rev=2,prompt='职责',memory='知识')
        path.write_text(json.dumps([role]))
        self.bot.path.with_suffix('.meter').write_text(role['id'])
        self.bot.meter_complete=Mock(return_value='当前进度待核实。')
        return path

    def test_meter_private_route_and_context_isolation(self):
        self.bind_meter()
        now=time.time()
        row=dict(created=now,phase='ready',text='Meter 看板缺数',draft='不可附带草稿')
        snap=dict(enabled=True,items=[row,dict(row,text='另一个项目'),dict(row,text='Meter 密码'),
            dict(row,created=now-90000,text='Meter 旧问题'),dict(row,phase='sent',text='Meter 已处理')])
        self.bot.history=[(now,'其他会话','私人内容')]
        info={}
        answer=self.bot.answer('meter项目现在存在什么问题不',snap,info=info)
        role,_,history,signals=self.bot.meter_complete.call_args.args
        self.assertEqual(role['memory'],'知识')
        self.assertEqual(history,[])
        self.assertEqual([s['来信'] for s in signals],['Meter 看板缺数'])
        self.assertNotIn('不可附带草稿',str(signals))
        self.assertEqual(self.bot.history,[])
        kind,payload=bot['owner_payload'](answer,info)
        self.assertEqual(kind,'interactive')
        self.assertEqual(payload['header']['title']['content'],'Meter 项目专家')
        self.bot.answer('那怎么对账呢',snap)
        self.assertEqual(len(self.bot.meter_complete.call_args.args[2]),1)
        self.assertIsNone(self.bot.meter_answer('EasyAgent 现在怎么样',snap,None,{}))
        self.assertFalse(self.bot.meter_history)
        self.assertIsNone(self.bot.meter_answer('那怎么对账',snap,None,{}))
        for other in ('parameter怎么填','Meter群的历史消息','看看Meter项目群','kilometer'):
            self.assertIsNone(self.bot.meter_answer(other,snap,None,{}))
        self.assertIsNone(self.bot.meter_answer('Meter怎么了',snap,'quoted',{}))
        self.assertEqual(self.bot.meter_complete.call_count,2)
        self.bot.send.assert_called_once()  # only the initial simulated draft card

    def test_meter_no_silent_fallback_or_cross_owner(self):
        path=self.bind_meter()
        snap=dict(enabled=True,items=[])
        self.bot.meter_complete.side_effect=TimeoutError()
        self.assertIn('暂时无法',self.bot.answer('MevoMeter 怎么对账',snap))
        path.unlink()
        self.assertIn('未找到',self.bot.answer('meter权限',snap))
        self.assertEqual(self.bot.meter_complete.call_count,1)
        self.assertNotIn('owner-chat',str(self.relay.handle.call_args_list))

    def test_dm_paused_during_history_read(self):
        m=dict(chat_id='oc_bot',sender=dict(id='ou_owner',sender_type='user'),
               create_time=str(self.bot.state['cursor']+1),message_id='om_new')
        self.relay.api.cli.return_value=dict(items=[m])
        self.relay.dm_enabled.return_value=False
        self.relay.handle.return_value=dict(enabled=False)
        self.bot.read('oc_bot',leased=True)
        self.assertTrue(self.bot.incoming.empty())
        self.relay.api.cli.assert_called_once()

    def test_typing_while_pending_order_dedup_and_failed_send(self):
        t=self.bot.state['cursor']+1
        m=dict(chat_id='oc_bot',sender=dict(id='ou_owner',sender_type='user'),
               create_time=str(t),message_id='om_a',msg_type='text',body=dict(content='{"text":"你好"}'))
        messages=[m,dict(m,chat_id='oc_group',message_id='om_group'),
                  dict(m,sender=dict(id='ou_other',sender_type='user'),message_id='om_unsafe')]
        added,removed=[],[]
        def cli(*args,**kw):
            if args[0]=='api':
                return dict(items=messages)
            self.assertEqual(kw['role'],'bot')
            if args[2]=='create':
                self.assertEqual(json.loads(kw['stdin'])['reaction_type']['emoji_type'],'Typing')
                added.append(args[4])
                return dict(reaction_id='r'+args[4])
            self.assertEqual(args[2],'delete')
            self.assertEqual(args[6],'r'+args[4])
            removed.append(args[4])
        self.relay.api.cli.side_effect=cli
        self.bot.send.reset_mock()
        self.bot.read('oc_bot')
        messages.append(dict(m,create_time=str(t+1),message_id='om_b',body=dict(content='{"text":"谢谢"}')))
        self.bot.read('oc_bot')
        for _ in range(100):
            if len(self.bot.state.get('typing',{}))==2:break
            time.sleep(.01)
        self.assertCountEqual(added,['om_a','om_b'])
        self.assertFalse(removed)
        self.bot.send.assert_not_called()
        self.bot.send.side_effect=[TimeoutError(),None]
        self.bot.reply_one()
        self.bot.reply_one()
        self.bot.read('oc_bot')
        for _ in range(100):
            if not self.bot.state.get('typing'):break
            time.sleep(.01)
        self.assertCountEqual(removed,added)
        with self.bot.lock:
            self.assertEqual(json.loads(self.bot.path.read_text())['typing'],{})
        self.assertTrue(self.bot.incoming.empty())
        self.assertEqual(self.bot.send.call_count,2)
        self.assertIn('在的',str(self.bot.send.call_args_list[0]))
        self.assertIn('好的',str(self.bot.send.call_args_list[1]))

    def test_permission_error_and_late_reaction(self):
        done=threading.Event()
        self.relay.api.cli.side_effect=PermissionError()
        self.bot.typing('om_demo',done)
        self.assertIn('表情',self.bot.notice())
        def late(*args,**kw):
            done.set()
            return dict(reaction_id='one')
        self.relay.api.cli.side_effect=late
        self.bot.typing('om_demo',done)
        self.assertEqual(self.relay.api.cli.call_args.args[2],'delete')
        self.assertFalse(self.bot.state['typing'])

    def test_old_backfill_and_pause(self):
        self.bot.state.update(cursor=0)
        m=dict(chat_id='oc_bot',sender=dict(id='ou_owner',sender_type='user'),
               create_time=str(int(time.time()*1000)-150000),message_id='om_old',
               msg_type='text',body=dict(content='{"text":"在吗"}'))
        self.relay.api.cli.return_value=dict(items=[m])
        self.bot.send.reset_mock()
        self.bot.read('oc_bot')
        self.bot.epoch+=1
        self.bot.reply_one()
        self.bot.send.assert_not_called()
        self.assertFalse(self.bot.pending)
        self.assertEqual(self.relay.api.cli.call_count,1)

    def test_post_localized_paragraphs_and_malformed(self):
        body=dict(title='标题',content=[[dict(tag='text',text='看'),dict(tag='a',text='这里',href='https://example.com')],
                                   [dict(tag='text',text='第二段')]])
        def parse(raw):
            return bot['question_text'](dict(msg_type='post',body=dict(content=raw)))
        self.assertEqual(parse(json.dumps(dict(zh_cn=body))),'标题\n看这里\n第二段')
        body['content'][0].append(dict(tag='img',image_key='hidden'))
        self.assertEqual(parse(json.dumps(body)),'')
        self.assertEqual(parse('{'),'')
        self.assertEqual(parse('{}'),'')

    def test_error_sanitized(self):
        api=peer['BASE']['Feishu'](self.relay.cfg)
        with patch('subprocess.run') as run:
            run.return_value=subprocess.CompletedProcess([],1,'',json.dumps(dict(
                error=dict(type='api',code=99991672,message='permission denied ou_secret'))))
            with self.assertRaises(peer['Problem']) as err:
                api.cli('im')
            self.assertIn('99991672',str(err.exception))
            self.assertNotIn('secret',str(err.exception))
            self.assertFalse(err.exception.uncertain)

    def test_card_through_alice_and_mini(self):
        cfg=dict(self.relay.cfg,model='test/local')
        (self.home/'inbox.json').write_text(json.dumps(cfg))
        api=Mock()
        api.context.return_value='hi'
        api.reply.return_value='om_receipt'
        relay=peer['Relay'](cfg,b'x',api,b'signing')
        box=peer['AliceInbox'](self.home,peer['save'],{})
        box.api=peer['Remote'].__new__(peer['Remote'])
        box.api.call=lambda op,**kw:relay.rpc(dict(op=op,**kw))
        row=dict(self.row,created=int(time.time()),ticket=relay.ticket(self.row))
        box.state.update(enabled=True,items=[row])
        app=bot['Assistant'](relay,self.home,peer['save'])
        app.patch=Mock()
        app.send=Mock()
        def worker():
            for _ in range(3):
                j=relay.rpc(dict(op='poll'))
                result=box.handle('u',j['request'])
                relay.rpc(dict(op='result',job=j['job'],response=result))
        t=threading.Thread(target=worker,daemon=True)
        relay.alive=time.monotonic()
        t.start()
        app.click(self.action)
        for _ in range(100):
            if row['phase']=='sent':
                break
            time.sleep(.01)
        app.sync()
        t.join(2)
        self.assertFalse(t.is_alive())
        self.assertEqual(row['receipt'],'om_receipt')
        self.assertIn('已发送',str(app.patch.call_args))
        app.click(self.action)
        api.reply.assert_called_once()
        self.assertEqual(api.reply.call_args.args[0]['draft'],'收到')

    def test_time_questions_fast_path_and_date_boundary(self):
        self.bot.zone='America/Los_Angeles'
        self.relay.handle.reset_mock()
        with patch('time.time',return_value=1797873656):
            for text in ['现在什么时候了？','现在几点了？','今天星期几','请问现在几点钟','现在是几月几号']:
                answer=self.bot.answer(text,dict(enabled=True))
                self.assertIn('美国太平洋时间 2026年12月21日 星期一 09:20:56',answer)
                self.assertIn('北京时间 2026年12月22日 星期二 01:20:56',answer)
            self.assertNotIn('太平洋',self.bot.answer('北京现在几点',dict(enabled=True)))
        self.relay.handle.assert_not_called()
        self.assertIn('10:00:00',bot['clock_text'](self.bot.zone,1782925200))

    def test_time_context_for_other_questions(self):
        self.relay.handle.return_value=dict(answer='测试回复')
        self.assertEqual(self.bot.answer('现在什么时候能上线？',dict(enabled=True)),'测试回复')
        req=self.relay.handle.call_args.args[1]
        self.assertEqual(req['action'],'owner-chat')
        self.assertIn('北京时间',req['clock'])
        box=peer['AliceInbox'].__new__(peer['AliceInbox'])
        box.lock=threading.RLock()
        box.state=dict(enabled=True,items=[dict(self.row,created=1797873656)])
        box.complete=Mock(return_value='测试回复')
        box.answer(req)
        messages=box.complete.call_args.args[0]
        self.assertIn(req['clock'],messages[0]['content'])
        self.assertIn('2026-12-22T01:20+08:00',messages[1]['content'])

    def test_dismiss_and_pause_never_confirm(self):
        value=json.loads(self.action['action_value'])
        self.bot.click(dict(self.action,action_value=json.dumps(dict(value,op='dismiss'))))
        self.assertEqual(self.relay.handle.call_args.args[1]['action'],'inbox-dismiss')
        self.bot.click(self.action)
        self.assertNotIn('inbox-confirm',str(self.relay.handle.call_args_list))
        self.assertIn('已暂停', self.bot.answer('现在几点',dict(enabled=False)))

    def test_history_not_pending(self):
        snap=dict(enabled=True,items=[dict(self.row,phase=p) for p in ('sent','stale','uncertain')])
        self.relay.handle.reset_mock()
        reply=self.bot.answer('有哪些消息需要我回复？',snap)
        self.assertIn('0 条草稿待确认',reply)
        self.assertIn('1 条发送结果未确认',reply)
        self.assertNotIn('历史',self.bot.answer('好',snap))
        snap['items'].append(dict(self.row,name='小林'))
        reply=self.bot.answer('待回复',snap)
        self.assertIn('1 条草稿待确认',reply)
        self.assertIn('小林',reply)
        self.relay.handle.assert_not_called()

    def test_send_owner_only(self):
        app=bot['Assistant'](self.relay,self.home,peer['save'])
        self.relay.api.cli.return_value={'message_id':'om_1'}
        app.send('text',dict(text='请发给其他人'),'uuid')
        self.assertEqual(self.relay.api.cli.call_args.args[3],'ou_owner')
        self.assertEqual(self.relay.api.cli.call_args.kwargs['role'],'bot')

    def test_private_card_and_short_reply(self):
        kind,body=bot['owner_payload']('**好的**，我在。',{})
        self.assertEqual((kind,body),('text',dict(text='好的，我在。')))
        raw='现在有 2 条草稿等你确认，都还是 ready 状态：\n1. **项目甲**（甲）：需要确认范围\n2. **项目乙**：收到了数据'
        kind,body=bot['owner_payload'](raw,{})
        self.assertEqual(kind,'interactive')
        self.assertNotIn('ready',str(body))
        self.assertFalse(body['config']['enable_forward'])
        self.assertFalse(any('**' in e.get('text',{}).get('content','') for e in body['body']['elements']))
        self.assertIn('需要确认范围',str(body))
        self.assertNotIn('behaviors',str(body))

    def test_private_summary_does_not_execute_model_markup(self):
        url='https://applink.feishu.cn/client/chat/open?openChatId=oc_team&position=123'
        answer='「测试群」· 参考 8 条\n结论\n关键问题：待确认\n[恶意](https://example.invalid)：<at id=all>\n三\n四\n五\n六\n七\n'+url
        kind,card=bot['owner_payload'](answer,dict(kind='group',name='测试群',source=url))
        self.assertEqual(kind,'interactive')
        elements=card['body']['elements']
        self.assertEqual(elements[-1]['behaviors'],[dict(type='open_url',default_url=url)])
        self.assertFalse(elements[-2]['expanded'])
        self.assertIn('七',str(elements[-2]))
        self.assertEqual([e['content'] for e in elements if e['tag']=='markdown'],['**关键问题**'])
        _,bad=bot['owner_payload'](answer,dict(kind='group',name='测试群',source='javascript:bad'))
        self.assertNotIn('behaviors',str(bad))

    def test_private_question_reloads_old_card_without_drafting(self):
        old=dict(self.row,name='小林',sender='小林',phase='stale',text='')
        snap=dict(enabled=True,items=[old])
        peerrow=dict(kind='p2p',name='小林',who=old['who'],chat=old['chat'])
        card=dict(chat_id=old['chat'],message_id=old['mid'],sender=dict(id=old['who']),
                  create_time='2026-12-22 12:01',msg_type='interactive',
                  content='<card title="请求评估">'+'a'*800+'验收指标</card>')
        later=dict(card,message_id='om_2',msg_type='text',content='补充一下',create_time='2026-12-22 12:22')
        api=self.relay.api
        api.cli.return_value=dict(messages=[later,dict(later,message_id='om_3'),
            dict(card,content='本人已回',sender=dict(id='ou_owner')),
            dict(card,chat_id='oc_else'),dict(card,deleted=True),card])
        self.bot.groups.focus=dict(name='其他群',chat='oc_else')
        self.relay.handle.return_value=dict(answer='已读取')
        self.relay.handle.reset_mock()
        info={}
        with patch.dict(bot['base'],targets=lambda _: [peerrow]):
            answer=self.bot.answer('小林私发给我的消息，你怎么评价？',snap,info=info)
            self.assertEqual(answer,'已读取')
            req=self.relay.handle.call_args.args[1]
            self.assertEqual(req['action'],'owner-chat')
            self.assertNotIn('group',req)
            self.assertNotIn('history',req)
            self.assertEqual(len(req['private']['rows']),3)
            self.assertIn('验收指标',req['private']['rows'][0]['text'])
            self.assertNotIn('本人已回',str(req))
            self.assertEqual(info['kind'],'private')
            self.assertNotIn('behaviors',str(bot['owner_payload'](answer,info)))
            self.assertIsNone(self.bot.groups.focus)
            self.assertEqual(old['phase'],'stale')
            details={}
            viewed=self.bot.answer('请看小林发的卡片原文',snap,info=details)
            body=bot['owner_payload'](viewed,details)[1]
            self.assertIn('展开卡片文字',str(body))
            self.assertIn('验收指标',str(body))
            self.assertNotIn('补充一下',str(body))
            self.assertNotIn('behaviors',str(body))
            self.assertEqual(len(bot['private_query'](api,'看看小林给我发的卡片',[old],None)['rows']),1)
            api.cli.return_value=dict(messages=[dict(card,deleted=True)])
            self.assertIn('没有找到',bot['private_query'](api,'小林私聊说的什么',[old],None))
        with patch.dict(bot['base'],targets=lambda _:[peerrow,dict(peerrow,chat='oc_other')]):
            api.cli.reset_mock()
            self.assertIn('多位联系人',bot['private_query'](api,'小林私聊说的什么',[old],None))
            api.cli.assert_not_called()
        self.relay.handle.assert_called_once()

    def test_pending_preview_readonly(self):
        info={}
        result=self.bot.answer('待回复',dict(enabled=True,items=[self.row]),info=info)
        kind,card=bot['owner_payload'](result,info)
        self.assertEqual(kind,'interactive')
        self.assertIn('1 条草稿待确认',str(card))
        self.assertIn('收到',str(card))
        self.assertNotIn('token',str(card))
        self.assertNotIn('confirm',str(card))
        self.assertIn(bot['URL'],str(card))

    def test_history_followup_and_card_delivery(self):
        api=self.relay.api
        chats=dict(chats=[dict(chat_mode='group',name='项目甲',chat_id='oc_a')])
        messages=dict(messages=[dict(chat_id='oc_a',message_id='om_a',msg_type='text',
                 sender=dict(name='小周'),create_time='2026-12-22 11:00',content='验收范围已确认。\n见附件。')]*7)
        api.cli.side_effect=[chats,messages,messages]
        info={}
        answer=self.bot.answer('群历史 项目甲',dict(enabled=True),info=info)
        kind,card=bot['owner_payload'](answer,info)
        self.assertEqual(kind,'interactive')
        self.assertIn('更早的 3 条摘录',str(card))
        self.assertIn('验收范围已确认。 见附件。',str(card))
        self.relay.handle.return_value=dict(answer='「项目甲」· 参考 7 条\n验收范围已经确定。')
        info={}
        reply=self.bot.answer('那你觉得现在怎么样了啊',dict(enabled=True),info=info)
        req=self.relay.handle.call_args.args[1]
        self.assertEqual(req['group']['name'],'项目甲')
        self.assertNotIn('history',req)
        self.assertEqual(info['kind'],'group')
        self.assertEqual(bot['owner_payload'](reply,info)[0],'interactive')
        self.bot.groups.until=0
        self.assertEqual(self.bot.groups.select('那你觉得现在怎么样了啊',[],None),(None,None))

    def test_group_question_after_pick_is_not_an_inbox_summary(self):
        chats=dict(chats=[dict(chat_mode='group',name='项目'+k,chat_id='oc_'+k) for k in ('A','B')])
        messages=dict(messages=[dict(chat_id='oc_B',message_id='om_a',msg_type='text',
                 sender=dict(name='小周'),create_time='2026-12-22 11:00',content='小杨负责验收')])
        self.relay.api.cli.side_effect=[chats,messages]
        self.relay.handle.reset_mock()
        q='项目群里谁负责验收'
        self.assertIn('选1',self.bot.answer(q,dict(enabled=True)))
        self.relay.handle.assert_not_called()
        self.relay.handle.return_value=dict(answer='「项目B」· 检索 1 条 · 参考 1 条\n小杨负责验收')
        info={}
        reply=self.bot.answer('选2',dict(enabled=True),info=info)
        req=self.relay.handle.call_args.args[1]
        self.assertEqual(req['question'],q)
        self.assertNotIn('history',req)
        self.assertEqual(req['group']['name'],'项目B')
        self.assertEqual(req['group']['topic'],'roles')
        self.assertIn('检索 1 条',str(bot['owner_payload'](reply,info)))


if __name__=='__main__':
    unittest.main()
