import json
from pathlib import Path
import runpy
import tempfile
import time
import unittest
from unittest.mock import Mock

root=Path(__file__).resolve().parents[1]/'deploy'
peer=runpy.run_path(str(root/'inbox_peer.py'))
base=peer['BASE']
bot=runpy.run_path(str(root/'inbox_assistant.py'))
cfg=dict(app='cli_test',self='ou_me',owner='me',profile='test',model='local/mock')
target=dict(who='ou_person',chat='oc_person',kind='p2p',name='小林',sender='小林')


class Delivery(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.home=Path(d.name)
        (self.home/'inbox.json').write_text(json.dumps(cfg))
        self.api=base['Feishu'](cfg)
        self.api.verify=Mock()
        self.api.cli=Mock(return_value=dict(chats=[
            dict(chat_mode='p2p',chat_id='oc_person',name='小林',p2p_target_id='ou_person',p2p_target_type='user'),
            dict(chat_mode='p2p',chat_id='oc_bot',name='小林',p2p_target_id='ou_bot',p2p_target_type='bot')]))
        self.relay=peer['Relay'](cfg,b'x',self.api,b'k')
        self.box=peer['AliceInbox'](self.home,peer['save'],{})
        self.box.api=peer['Remote'].__new__(peer['Remote'])
        self.box.api.call=lambda op,**kw:self.relay.rpc(dict(op=op,**kw))
        self.box.handle('me',dict(action='inbox-enable'))

    def test_priority_and_isolation(self):
        rules={'global':dict(note='简短',format='auto',identity='user'),
               'oc_group':dict(note='项目 A',format='post',identity='bot'),
               'ou_person':dict(note='结论优先',format='interactive',identity='')}
        pref=base['preference'](rules,dict(target,kind='group',chat='oc_group',once='仅一句'))
        self.assertEqual(pref,dict(instructions=['简短','项目 A','结论优先','仅一句'],format='interactive',identity='bot'))
        self.assertEqual(base['preference'](rules,dict(target,who='ou_b'))['instructions'],['简短'])
        self.assertEqual(base['preference'](rules,target)['identity'],'user')

    def test_payloads(self):
        for kind in ['text','post','interactive']:
            for role in ['user','bot']:
                self.api.cli=Mock(return_value=dict(message_id='om_ok'))
                r=dict(target,mid='om_a',id='id',format=kind,identity=role,draft='标题\n<at id=all>\n后文')
                self.api.reply(r)
                args=self.api.cli.call_args
                self.assertEqual(args.kwargs.get('role','user'),role)
                self.assertEqual(args.args[1],'+messages-send' if role=='bot' else '+messages-reply')
                self.assertEqual(args.args[args.args.index('--msg-type')+1],kind)
                payload=json.loads(args.args[args.args.index('--content')+1])
                self.assertIn('<at id=all>',str(payload))
                self.assertNotIn('lark_md',str(payload))
                if kind=='interactive':
                    self.assertEqual(payload['header']['title']['content'],'标题')
                self.api.reply(dict(r,kind='group',mid='new_a'))
                self.assertEqual(self.api.cli.call_args.args[2:4],('--chat-id','oc_person'))
        self.assertEqual([base['actual_format']('auto',v) for v in ['短','第一行\n第二行','长'*220]],['text','post','interactive'])

    def test_new_and_revision(self):
        import threading
        def dispatch(action,**kw):
            self.relay.alive=time.monotonic()
            out=[]
            t=threading.Thread(target=lambda:out.append(self.relay.handle('me',dict(action='inbox-'+action,**kw))))
            t.start()
            j=self.relay.rpc(dict(op='poll'))
            result=self.box.handle('me',j['request'])
            self.relay.rpc(dict(op='result',job=j['job'],response=result))
            t.join(2)
            return out[0]
        self.assertIn('error',self.relay.handle('other',dict(action='inbox-targets')))
        self.assertEqual(self.relay.handle('me',dict(action='inbox-targets'))['targets'],[target])
        self.assertIn('error',self.relay.handle('me',dict(action='inbox-compose',chat='oc_bot',name='小林')))
        dispatch('rule',scope='ou_person',note='结论优先',format='interactive',identity='user',name='小林')
        self.assertEqual(peer['AliceInbox'](self.home,peer['save'],{}).rules['ou_person']['note'],'结论优先')
        self.api.reply=Mock(return_value='om_result')
        r=dispatch('compose',chat='oc_person',name='小林',text='问题',target=dict(chat='oc_bad'),verbatim=False)['items'][0]
        self.assertEqual(r['chat'],target['chat'])
        self.assertEqual(r['phase'],'queued')
        self.box.generate=Mock(return_value='已核实')
        row=self.box.state['items'][0]
        row['phase']='drafting'
        self.box.prepare(row)
        self.assertIn('结论优先',self.box.generate.call_args.args[0]['本人的写作偏好（后面的优先）'])
        r=dispatch('list')['items'][0]
        self.assertEqual(r['format'],'interactive')
        msg=dict(id=r['id'],token=r['token'],format='post',identity='user',text='核对中')
        newer=dispatch('style',**msg)['items'][0]
        self.assertNotEqual(newer['token'],r['token'])
        self.assertIn('error',self.relay.handle('me',dict(action='inbox-confirm',**msg)))
        self.api.reply.assert_not_called()
        dispatch('confirm',**dict(msg,token=newer['token']))
        for _ in range(100):
            if row['phase']=='sent':break
            time.sleep(.01)
        self.api.reply.assert_called_once()
        self.assertEqual(row['phase'],'sent')
        self.assertEqual(row['format'],'post')
        self.assertEqual(row['draft'],'核对中')

    def test_approval_bound_to_format_and_identity(self):
        r=dict(target,mid='om_msg',id='a',draft='hi',text='原文')
        r['ticket']=self.relay.ticket(r)
        self.api.reply=Mock()
        for changes in [dict(identity='bot'),dict(format='interactive'),dict(chat='oc_other')]:
            self.relay.approvals['a']=(time.monotonic()+10,'om_msg','hi','text','user')
            with self.assertRaises(ValueError):
                self.relay.rpc(dict(op='reply',row=dict(r,**changes)))
        self.api.reply.assert_not_called()

    def test_card_buttons_change_format_only(self):
        r=dict(target,mid='om_msg',id='a',phase='ready',token='x',draft='hi',text='原文')
        b=bot['Assistant'](self.relay,self.home,peer['save'])
        b.snapshot=Mock(return_value=dict(enabled=True,items=[r]))
        b.sync_row=Mock()
        b.state['cards']['a']=dict(phase='ready',mid='om_card',revision=bot['signature'](r))
        action=next(a for a in bot['card'](r)['elements'][-2]['actions'] if a['value']['format']=='interactive')
        b.click(dict(type='card.action.trigger',operator_id='ou_me',message_id='om_card',action_value=json.dumps(action['value'])))
        self.assertEqual(b.snapshot.call_args.args,('inbox-style',))
        self.assertEqual(b.snapshot.call_args.kwargs['format'],'interactive')
        self.assertNotEqual(bot['signature'](r),bot['signature'](dict(r,identity='bot')))

if __name__=='__main__':
    unittest.main()
