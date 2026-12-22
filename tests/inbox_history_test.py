import json
import runpy
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock,patch

root=Path(__file__).resolve().parents[1]/'deploy'
peer=runpy.run_path(str(root/'inbox_peer.py'))
history=peer['HISTORY']


class GroupHistoryTest(unittest.TestCase):
    def setUp(self):
        self.api=Mock()
        self.groups=history['Groups'](self.api)
        self.r=dict(name='项目甲',kind='group',chat='oc_a',mid='om_a',id='a',phase='ready',text='参考上面@小林 的两页')
        self.m=dict(chat_id='oc_a',message_position=45,message_id='om_a',msg_type='text',
                    sender=dict(name='小王'),content=self.r['text'],create_time='2026-12-22 10:00')
        self.post=dict(self.m,message_id='om_b',sender=dict(name='小林'),msg_type='post',
                       content='![Image](img_spoof)\n![Image](img_spoof)')
        self.messages=[dict(self.m,deleted=True,content='撤回'),dict(self.m,chat_id='oc_b',content='其他群'),
                       dict(self.m,message_id='om_x',content='之后'),self.m,self.post]
        self.chats=[dict(chat_id='oc_a',name='项目甲',chat_mode='group')]
        self.api.cli.side_effect=self.cli

    def cli(self,*args):
        if args[1]=='+chat-list':
            return dict(chats=self.chats)
        if args[1]=='+chat-messages-list':
            self.assertIn('oc_a',args)
            if '--page-token=next' in args:
                return dict(messages=[dict(self.m,content='昨天')])
            return dict(messages=self.messages,has_more=True,page_token='next')
        if args[0]=='api':
            raw=dict(content=[[dict(tag='img',image_key='img_real'),dict(tag='img',image_key='img_other')]])
            return dict(items=[dict(self.post,body=dict(content=json.dumps(raw)))])
        if args[1]=='+messages-resources-download':
            self.assertNotIn('img_spoof',args)
            Path(args[-1]).write_bytes(b'synthetic')
            return {}
        raise AssertionError(args)

    def test_page_and_older(self):
        raw,g=self.groups.select('群历史 项目甲',[],None)
        self.assertIsNone(g)
        self.assertIn('小林',raw)
        self.assertNotIn('撤回',raw)
        self.assertNotIn('其他群',raw)
        self.assertNotIn('img_',raw)
        self.assertIn('昨天',self.groups.select('更早',[],None)[0])
        self.assertIn('昨天',str(self.groups.select('总结一下',[],None)[1]))
        self.assertIn('没有可继续',self.groups.select('更早',[],None)[0])
        self.groups.clear()
        self.assertEqual(self.groups.select('总结一下',[],None),(None,None))
        self.assertFalse(any('download' in str(c) for c in self.api.cli.call_args_list))

    def test_quoted_and_implicit(self):
        for quoted in (None,'a'):
            self.groups.clear()
            raw,g=self.groups.select('别光收到哈，你看看说需要参考的那两页啊',
                [self.r,dict(self.r,chat='oc_b',text='别的问题',id='b')],quoted)
            self.assertIsNone(raw)
            self.assertNotIn('之后',str(g))
            self.assertIn('position=45',g['source'])
            self.assertEqual(len(g['rows'][0]['pictures']),2)
            alice=peer['AliceInbox'].__new__(peer['AliceInbox'])
            alice.lock=threading.RLock()
            alice.state=dict(enabled=True)
            alice.complete=Mock(return_value='结论')
            with patch('subprocess.run',return_value=Mock(stdout='图片正文'.encode())):
                answer=alice.answer(dict(question='参考哪两页',group=g))
            self.assertIn('已识别 2 张图',answer)
            self.assertIn('图片正文',str(alice.complete.call_args))
            self.assertNotIn('pictures',str(alice.complete.call_args))
            self.assertNotIn('c3ludGhldGlj',str(alice.complete.call_args))
            self.api.reply.assert_not_called()

    def test_ambiguous_no_lookup(self):
        self.chats.append(dict(self.chats[0],chat_id='oc_b',name='项目乙'))
        self.assertIn('选1',self.groups.select('群历史 项目',[],None)[0])
        self.assertEqual(self.api.cli.call_count,1)
        self.assertIn('小林',self.groups.select('选1',[],None)[0])
        self.assertIn('没有匹配',self.groups.select('群历史 不存在',[],None)[0])
        self.assertIsNone(self.groups.focus)
        self.api.reset_mock()
        self.assertIn('选1',self.groups.select('看看上面那两页',[self.r,dict(self.r,chat='oc_b')],None)[0])
        self.api.cli.assert_not_called()
        self.assertIn('没有可查看',self.groups.select('上面的内容',[self.r],'gone')[0])

    def test_signed_draft_only(self):
        relay=peer['Relay'](dict(owner='me'),b'k',self.api,b'key')
        self.api.context.return_value=self.r['text']
        row=dict(self.r,sender='小王',who='ou_user')
        row['ticket']=relay.ticket(row)
        with self.assertRaises(ValueError):
            relay.rpc(dict(op='background',row=dict(row,chat='oc_b')))
        self.api.cli.assert_not_called()
        g=relay.rpc(dict(op='background',row=row))
        self.assertIn('pictures',g['rows'][0])
        self.api.context.return_value=None
        self.assertIsNone(relay.rpc(dict(op='background',row=row)))
        self.assertIn('error',relay.handle('unknown',dict(action='inbox-history')))
        self.assertIn('error',relay.handle('me',dict(action='inbox-history',chat='oc_a')))
        self.api.reply.assert_not_called()

    def test_natural_size_and_old_assignments(self):
        self.chats[0]['name']='星河示例项目'
        self.chats.append(dict(self.chats[0],chat_id='oc_b',name='星河技术讨论'))
        def read(*args):
            if args[0]=='api':
                i=int(args[-1].endswith('oc_b'))
                return dict(name=self.chats[i]['name'],user_count=['11','4'][i])
            if '--page-token=next' in args:
                self.assertIn('--page-all',args)
                self.assertIn('oc_a',args)
                return dict(messages=[dict(self.m,message_id='om_early',content='小杨将作为项目经理，负责三个项目。'),
                                      dict(self.m,message_id='om_secret',content='负责人密码 abc'),
                                      dict(self.m,message_id='om_foreign',chat_id='oc_b',content='别群的任命'),
                                      dict(self.m,message_id='om_deleted',deleted=True,content='已撤回的任命')])
            return self.cli(*args)
        self.api.cli.side_effect=read
        self.messages=[dict(self.m,message_id='om_'+str(i),content='最新的方案汇报') for i in range(20)]
        self.groups.focus=dict(chat='oc_b',name=self.chats[1]['name'])
        self.groups.until=1e20
        q='星河那个大群，现在每个人的分工怎么样了'
        reply,g=self.groups.select(q,[],None)
        self.assertIsNone(reply)
        self.assertEqual(g['name'],'星河示例项目')
        self.assertEqual(g['topic'],'roles')
        self.assertEqual(g['scanned'],21)
        self.assertIn('小杨',str(g))
        self.assertNotRegex(str(g),'别群|已撤回|密码')
        self.assertIn('position=',g['source'])
        self.assertEqual(self.groups.cursor,'next')
        self.api.reply.assert_not_called()

    def test_ambiguous_question_pending_and_no_stale_focus(self):
        self.chats.append(dict(self.chats[0],name='项目乙',chat_id='oc_b'))
        q='项目那个大群里谁负责验收'
        self.assertIn('选1',self.groups.select(q,[],None)[0])
        self.assertNotIn('+chat-messages-list',str(self.api.cli.call_args_list))
        self.assertIn('请选择',self.groups.select('选9',[],None)[0])
        response,g=self.groups.select('选1',[],None)
        self.assertIsNone(response)
        self.assertEqual(g['question'],q)
        self.assertEqual(g['name'],'项目甲')
        self.assertIn('没有匹配',self.groups.select('其他项目群分工呢',[],None)[0])
        self.assertIsNone(self.groups.focus)
        self.assertEqual(self.groups.select('你负责什么',[],None),(None,None))

    def test_followup_from_older_page_starts_from_latest(self):
        self.groups.select('群历史 项目甲',[],None)
        self.groups.select('更早',[],None)
        for text in ['所以每个人怎么分工','那个群现在有什么进展','项目甲群最近聊了什么','项目甲群是谁牵头']:
            reply,g=self.groups.select(text,[],None)
            self.assertIsNone(reply,text)
            self.assertEqual(g['name'],'项目甲')
            self.assertIn('之后',str(g))
        self.groups.until=0
        self.assertEqual(self.groups.select('每个人怎么分工',[],None),(None,None))

    def test_metadata_must_disambiguate_before_reading(self):
        choices=[dict(chat='oc_a',name='项目甲'),dict(chat='oc_b',name='项目乙')]
        for counts in [(9,10),(0,11),(11,None)]:
            self.api.cli.side_effect=[dict(name=c['name'],user_count=n) for c,n in zip(choices,counts)]
            self.assertEqual(history['by_size'](self.api,choices,'大群'),choices)
        self.api.cli.side_effect=[dict(name=c['name'],user_count=n) for c,n in zip(choices,[4,11])]
        self.assertEqual(history['by_size'](self.api,choices,'小群'),choices[:1])

    def test_refuse_foreign_or_deleted_image(self):
        for extra in [dict(chat_id='oc_b'),dict(deleted=True),dict(message_id='om_other')]:
            api=Mock()
            api.cli.return_value=dict(items=[dict(self.post,**extra)])
            self.assertEqual(history['pictures'](api,'oc_a','om_b'),[])
            self.assertEqual(api.cli.call_count,1)

    def test_handoff_preserves_actor_and_original(self):
        box=peer['AliceInbox'].__new__(peer['AliceInbox'])
        box.lock=threading.RLock()
        box.state=dict(enabled=True)
        box.complete=Mock(return_value='小王合入材料')
        text='@小王 会把你们的材料一起合入'
        g=dict(name='项目甲',topic='roles',scanned=97,source='原消息链接',
               rows=[dict(time='2026-12-22 11:19',sender='小周',text=text)])
        result=box.answer(dict(group=g,question='谁负责合入？'))
        self.assertIn('小周说：任务执行人 小王',str(box.complete.call_args))
        self.assertEqual(g['rows'][0]['text'],text)
        self.assertIn('检索 97 条 · 参考 1 条',result)

    def test_broad_roles_fast_path_uses_only_clear_quotes(self):
        box=peer['AliceInbox'].__new__(peer['AliceInbox'])
        box.lock=threading.RLock()
        box.state=dict(enabled=True)
        box.complete=Mock(return_value='模型回答')
        rows=[dict(time='2026-12-21 09:00',sender=n,text=t) for n,t in [
            ('小周','小秦将作为项目经理，负责协调。'),('小陈','小顾跟我一起负责测试。'),
            ('小王','@小白 会把你们的材料合入'),('小齐','@小余 负责报价吗？'),
            ('小乔','@小余 建议你负责外联。')]]
        g=dict(name='项目甲',topic='roles',scanned=97,rows=rows)
        result=box.answer(dict(group=g,question='群里每个人的分工是什么'))
        self.assertIn('小秦将作为项目经理',result)
        self.assertIn('@小白 会把',result)
        self.assertNotIn('小余',result)
        box.complete.assert_not_called()
        self.assertEqual(peer['explicit_roles']('本周每个人的分工',rows),'')
        self.assertEqual(peer['explicit_roles']('小白负责什么',rows),'')
        self.assertEqual(peer['explicit_roles']('每个人的分工',rows[:2]),'')

    def test_summary_timeout_returns_evidence(self):
        import subprocess
        box=peer['AliceInbox'].__new__(peer['AliceInbox'])
        box.lock=threading.RLock()
        box.state=dict(enabled=True)
        box.complete=Mock(side_effect=subprocess.TimeoutExpired('model',45))
        group=dict(name='项目甲',rows=[dict(sender='小赵',text='请核对范围')],source='原消息链接')
        result=box.answer(dict(group=group,question='总结一下'))
        self.assertIn('暂时没能生成摘要',result)
        self.assertIn('请核对范围',result)
        self.assertIn('原消息链接',result)
        group.update(highlights=[0],topic='roles',scanned=30,
                     rows=[dict(sender='小赵',text='小杨任项目经理',time='2026-11-25 10:00')]+
                          [dict(sender='小林',text='刚才的闲聊',time='2026-12-20 10:00')]*6)
        result=box.answer(dict(group=group,question='谁负责'))
        self.assertIn('小杨任项目经理',result)
        self.assertNotIn('刚才的闲聊',result)


if __name__=='__main__':
    unittest.main()
