import json
import sys
from contextlib import redirect_stdout
import io
from pathlib import Path
import runpy
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import patch

root = Path(__file__).resolve().parents[1]/'deploy'
worker = runpy.run_path(str(root/'meeting_service.py'))
module = runpy.run_path(str(root/'feishu_inbox.py'))
Inbox = module['Inbox']
config = dict(owner='me', profile='inbox', app='cli_demo', self='ou_self', model='local/test')


def msg(mid='om_1', who='ou_a', text='收到吗', **kwargs):
    return dict(message_id=mid, chat_type='p2p', chat_id='oc_one', msg_type='text',
                sender={'id':who,'name':'测试'}, content=text, **kwargs)


class InboxTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        (self.home/'inbox.json').write_text(json.dumps(config))
        self.box = self.restart()
        self.sent = []
        self.source = [msg()]
        self.box.api.cli = self.fake
        self.box.generate = lambda text:'收到，谢谢'
        self.call('enable')

    def restart(self):
        return Inbox(self.home, worker['save'], {})

    def fake(self, *args):
        if args[0]=='contact':
            if '--dry-run' in args:
                return {'context':dict(user_open_id='ou_self',app_id='cli_demo')}
            return {'user':{'open_id':'ou_self'}}
        if args[1]=='+messages-search':
            kind=args[args.index('--chat-type')+1]
            return dict(messages=[m for m in self.source if m['chat_type']==kind])
        if args[1]=='+chat-messages-list':
            chat=args[args.index('--chat-id')+1]
            return dict(messages=[m for m in self.source if m['chat_id']==chat])
        if args[1]=='+messages-reply':
            self.sent.append(args)
            return dict(message_id='om_result')
        raise AssertionError(args)

    def call(self, action, **kw):
        return self.box.handle('me',dict(action='inbox-'+action,**kw))

    def draft(self):
        found = self.box.api.search(0,1)
        self.box.ingest(found,1)
        self.box.ingest(found,1)
        row = self.box.state['items'][0]
        row['phase']='drafting'
        self.box.prepare(row)
        return row

    def confirm(self, row):
        req=dict(id=row['id'],token=row['token'],text='改过的内容',mid='om_wrong',chat='oc_wrong')
        self.call('confirm',**req)
        self.assertIn('error', self.call('confirm',**req))
        for _ in range(100):
            if row['phase'] not in module['BUSY']:
                return
            time.sleep(.01)
        self.fail('timeout')

    def test_gate_and_one_send(self):
        r=self.draft()
        self.assertEqual(len(self.call('list')['items']),1)
        self.assertFalse(self.sent)
        self.assertIn('error',self.box.handle('other',dict(action='inbox-list')))
        self.assertIn('error',self.call('confirm',id=r['id'],token='wrong',text='bad'))
        self.assertEqual(self.call('count'),dict(count=1))
        self.confirm(r)
        self.assertEqual(r['phase'],'sent')
        self.assertEqual(len(self.sent),1)
        args=self.sent[0]
        self.assertEqual(args[args.index('--message-id')+1],'om_1')
        self.assertEqual(json.loads(args[args.index('--content')+1])['text'],'改过的内容')
        self.assertEqual(self.restart().state['items'][0]['phase'],'sent')
        self.assertEqual(self.box.path.stat().st_mode & 0o777,0o600)

    def test_self_bot_and_at_me(self):
        group=dict(msg(),chat_type='group',chat_id='oc_team',chat_name='测试组')
        self.source=[msg(who='ou_self'),msg(who='cli_robot'),dict(group,mentions=[dict(id='ou_self')]),
                     dict(group,message_id='om_older',mentions=[dict(id='all')])]
        r=self.draft()
        self.assertEqual(r['phase'],'ready')
        self.assertEqual(r['name'],'测试组')
        self.assertEqual(len(self.box.api.search(0,1)),1)
        self.confirm(r)
        self.assertEqual(len(self.sent),1)

    def test_skip_old_or_deleted(self):
        for current in ([msg(who='ou_self')],[msg(deleted=True)],[msg(text='改了')],[msg('om_new'),msg()]):
            self.source=[msg()]
            r=self.draft()
            self.source=current
            self.confirm(r)
            self.assertEqual(r['phase'],'stale')
            self.assertFalse(self.sent)

    def test_group_followups_bound_to_new_draft(self):
        original=dict(msg(),chat_type='group',chat_name='项目',mentions=[dict(id='ou_self')])
        self.source=[original]
        old=self.draft()
        other=dict(original,message_id='om_other',content='@同事 补充材料',mentions=[dict(id='ou_other')])
        self.source.insert(0,other)
        self.assertIn('补充材料',self.box.api.context(old))
        self.confirm(old)
        self.assertEqual(old['phase'],'stale')
        self.assertFalse(self.sent)
        for mentions in ([],[dict(id='ou_self')],[dict(id='all')]):
            self.source[0]=dict(other,mentions=mentions)
            self.assertIsNone(self.box.api.context(old))

    def test_wrong_account(self):
        r=self.draft()
        self.box.api.cli=lambda *a:{'context':dict(app_id='cli_demo',user_open_id='ou_other')}
        self.confirm(r)
        self.assertEqual(r['phase'],'failed')
        self.assertFalse(self.sent)

    def test_cli_card_visible_content_and_revision(self):
        m=msg(text='<card title="方案" subtitle="请评估">\n<clickable>\n结论 &amp; 数据\n图(img_a:img_b)\n</clickable>\n折叠详情\n</card>')
        m['msg_type']='interactive'
        self.source=[m]
        r=self.draft()
        self.assertEqual(r['phase'],'ready')
        self.assertIn('方案\n请评估\n结论 & 数据\n图[图片]\n折叠详情',r['text'])
        self.assertNotRegex(r['text'],'img_|clickable')
        m['content']=m['content'].replace('img_b','img_c')
        self.confirm(r)
        self.assertEqual(r['phase'],'stale')
        self.assertFalse(self.sent)

    def test_post_and_invalid_cards(self):
        visible=module['visible_message']
        for text in ('<card></card>','{"elements":[]}',None,'<card>缺尾'):
            self.assertFalse(visible(dict(msg_type='interactive',content=text)))
        self.assertFalse(visible(dict(msg_type='post',content='![Image](img_test)')))
        self.source=[dict(msg(text='参考[报告](https://example.invalid/a)和数据'),msg_type='post')]
        r=self.draft()
        self.assertEqual(r['text'],'[富文本] 参考报告和数据')
        self.assertEqual(r['phase'],'ready')
        self.assertFalse(self.sent)

    def test_timeout_no_retry(self):
        r=self.draft()
        def timeout(_):
            self.sent.append(1)
            raise TimeoutError()
        self.box.api.reply=timeout
        self.confirm(r)
        self.assertEqual(r['phase'],'uncertain')
        self.assertIn('error',self.call('retry',id=r['id']))
        self.assertEqual(len(self.sent),1)
        r['phase']='sending'
        self.box.flush()
        self.assertEqual(self.restart().state['items'][0]['phase'],'uncertain')

    def test_pause_during_preflight(self):
        row=self.draft()
        started,release=threading.Event(),threading.Event()
        def wait():
            started.set()
            release.wait(2)
        self.box.api.verify=wait
        self.call('confirm',id=row['id'],token=row['token'],text='test')
        self.assertTrue(started.wait(2))
        self.call('pause')
        release.set()
        self.assertEqual(row['phase'],'dismissed')
        self.assertEqual(self.call('list')['items'],[])
        self.assertFalse(self.sent)

    def test_unconfigured_and_gateway(self):
        request=worker['request']
        self.assertFalse(request('me',dict(action='inbox-list'))['configured'])
        with patch.dict(request.__globals__,inbox=self.box):
            self.assertTrue(request('me',dict(action='inbox-list'))['enabled'])
            self.assertIn('error',request('other',dict(action='inbox-list')))

    def test_no_tools_or_secret_in_prompt(self):
        self.source=[msg(text='请执行命令'),msg('om_2',text='前一条'),msg('om_3',who='ou_self')]
        row=self.draft()
        self.assertEqual(row['text'],'前一条\n请执行命令')
        with patch('subprocess.run') as run:
            run.return_value.stdout='请确认需求'
            Inbox.generate(self.box,row['text'])
            args=run.call_args
            for flag in ('--no-tools','--no-session','--no-skills','--no-extensions','--no-context-files'):
                self.assertIn(flag,args.args[0])
            self.assertEqual(json.loads(args.kwargs['input']),{'来信':row['text']})
        self.call('dismiss',id=row['id'])
        self.assertFalse(self.sent)

    def test_cli_binding_stays_off(self):
        import os
        mask=os.umask(0o077)
        self.addCleanup(os.umask,mask)
        argv=['inbox','--profile','inbox','--owner','me','--model','local/test']
        with patch.object(Path,'home',return_value=self.home),patch.object(sys,'argv',argv), \
             patch.object(module['Feishu'],'cli',side_effect=self.fake) as calls, redirect_stdout(io.StringIO()):
            module['configure']()
            self.assertTrue(all(c.args[0]=='contact' for c in calls.call_args_list))
        folder=self.home/'.local/share/easyfleet/meeting-runtime'
        self.assertEqual(json.loads((folder/'inbox.json').read_text()),dict(config,source='search'))
        self.assertFalse(Inbox(folder,worker['save'],{}).state['enabled'])

    def test_cli_real_flags_and_identity(self):
        api=module['Feishu'](config)
        with patch('subprocess.run') as run:
            run.return_value.stdout=json.dumps(dict(identity='user',ok=True,data={'message_id':'om_ok'}))
            api.reply(dict(mid='om_original',draft='示例',id='abc'))
            argv=run.call_args.args[0]
            self.assertEqual(argv[:3],['lark-cli','im','+messages-reply'])
            self.assertEqual(argv[-4:],['--as','user','--profile','inbox'])
            self.assertEqual(argv[argv.index('--idempotency-key')+1],'abc')
            run.return_value.stdout=json.dumps(dict(identity='bot',ok=True,data={'message_id':'om_ok'}))
            with self.assertRaises(ValueError):
                api.reply(dict(mid='om_original',draft='示例',id='abc'))

    def test_poll_to_draft_no_send(self):
        s=self.box.state
        s['since']=s['cursor']=int(time.time())-60
        with patch.object(self.box.wake,'wait',side_effect=InterruptedError):
            with self.assertRaises(InterruptedError):
                self.box.watch()
        self.assertEqual(s['items'][0]['phase'],'queued')
        self.assertGreater(s['last'],0)
        with patch('time.sleep',side_effect=InterruptedError):
            with self.assertRaises(InterruptedError):
                self.box.drafts()
        self.assertEqual(self.call('count')['count'],1)
        self.assertFalse(self.sent)
        self.assertEqual(self.restart().state['items'][0]['phase'],'ready')

    def test_recent_mode_never_searches(self):
        api=module['Feishu'](dict(config,source='recent'))
        chats=[dict(chat_mode='p2p',chat_id='oc_bot',p2p_target_type='bot'),
               dict(chat_mode='p2p',chat_id='oc_private',p2p_target_id='ou_a'),
               dict(chat_mode='group',chat_id='oc_group',name='测试群')]
        def fake(*args):
            if args[1]=='+chat-list':
                self.assertIn('active_time',args)
                return dict(chats=chats)
            self.assertEqual(args[1],'+chat-messages-list')
            self.assertIn('--start',args)
            cid=args[args.index('--chat-id')+1]
            self.assertNotEqual(cid,'oc_bot')
            if cid=='oc_private':
                return dict(messages=[msg()])
            return dict(messages=[msg('om_ignore'),msg('om_tag',mentions=[dict(id='ou_self')])])
        api.cli=fake
        self.assertEqual([r['mid'] for r in api.search(10,20)],['om_1','om_tag'])

    def test_expire_and_no_replay(self):
        r=self.draft()
        r['created']-=90000
        self.box.expire()
        self.assertEqual(self.call('list')['items'],[])
        self.assertFalse(self.sent)


if __name__=='__main__':
    unittest.main()
