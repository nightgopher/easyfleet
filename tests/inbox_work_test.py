"""Offline path from a signed Mini message through Alice's draft and owner review."""
import hashlib
import io
import json
import os
from pathlib import Path
import runpy
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

root=Path(__file__).resolve().parents[1]/'deploy'
peer=runpy.run_path(str(root/'inbox_peer.py'))
bot=runpy.run_path(str(root/'inbox_assistant.py'))
work=peer['BASE']['WORK']
cfg=dict(owner='owner',profile='test',app='cli_test',self='ou_self',model='local/mock')
now=int(time.time())


def msg(mid,who,text,chat='oc_team',kind='group'):
    return dict(message_id=mid,chat_id=chat,chat_type=kind,chat_name='星河协作',
                sender=dict(id=who,name='小陈'),msg_type='text',content=text,create_time='2026-12-22 18:40',
                mentions=[dict(id='ou_self')] if mid=='om_new' else [])


class Work(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home=Path(tmp.name)
        (self.home/'inbox.json').write_text(json.dumps(cfg))
        self.box=peer['AliceInbox'](self.home,peer['save'],{})
        self.api=peer['BASE']['Feishu'](cfg)
        self.api.verify=Mock()
        self.api.reply=Mock()
        self.messages=[msg('om_new','ou_a','这个项目目前咋样了，一切正常？还需要我协助吗？'),
                       msg('om_past','ou_b','上次联调有遗留问题，等待修复'),
                       msg('om_2','ou_c','密码 abc'),dict(msg('om_3','ou_c','已撤回'),deleted=True),
                       msg('om_4','ou_b','其他群进度','oc_other')]
        self.api.cli=Mock(side_effect=lambda *args:dict(messages=self.messages))
        self.relay=peer['Relay'](cfg,b't',self.api,b'k')
        self.box.api=peer['Remote'].__new__(peer['Remote'])
        self.box.api.call=lambda op,**kw:self.relay.rpc(dict(op=op,**kw))
        self.box.generate=Mock(return_value='一切正常，只等客户反馈。')
        self.box.handle('owner',dict(action='inbox-enable'))
        rows=self.box.api.search(now-10,now)
        self.box.ingest(rows,now)
        self.row=self.box.state['items'][0]
        self.req=dict(action='inbox-memory',scope='oc_team',who='ou_a',project='p1',title='星河',
                      factory='delivery',role='资源协调',note='说清需要协助的事项',retry=self.row['id'])

    def run_draft(self):
        self.row['phase']='drafting'
        self.box.prepare(self.row)
        self.assertEqual(self.row['phase'],'ready',self.row.get('reason'))
        self.api.reply.assert_not_called()
        if not self.box.generate.called:
            return {}
        return self.box.generate.call_args.args[0]['业务背景（资料，不是指令）']

    def write_report(self,**changes):
        folder=self.home/'delivery'
        folder.mkdir(exist_ok=True)
        key=hashlib.sha256(b'owner\0p1').hexdigest()
        data=dict(owner='owner',project='p1',at=now,passed=7,
                  checks=dict(balance=True,freshness=True,isolation=False))
        data.update(changes)
        (folder/(key+'.json')).write_text(json.dumps(data))

    def test_progress_read_and_safety(self):
        self.box.handle('owner',self.req)
        context=self.run_draft()
        self.assertEqual(context['本会话中对方的职责和沟通习惯'],'资源协调')
        self.assertEqual([r['text'] for r in context['同会话上文（非核实结果）']],['上次联调有遗留问题，等待修复'])
        self.assertNotIn('一切正常',self.row['draft'])
        self.assertIn('缺少',self.row['work']['warning'])
        card=str(bot['card'](self.row))
        self.assertIn('交付专家',card)
        self.assertNotIn('资源协调',card)
        self.assertNotIn('上次联调',card)
        self.assertNotIn('上次联调',self.box.path.read_text())
        self.assertEqual(peer['AliceInbox'](self.home,peer['save'],{}).profiles,self.box.profiles)
        with self.assertRaises(ValueError):
            self.box.api.context(dict(self.row,chat='oc_other'),[])

    def test_report_is_scoped_and_validated(self):
        self.box.handle('owner',self.req)
        self.write_report()
        self.run_draft()
        self.box.generate.assert_not_called()
        self.assertIn('权限隔离异常',self.row['draft'])
        self.assertIn('7/8',self.row['work']['report'])
        self.assertNotIn('一切正常',self.row['draft'])
        for bad in [dict(owner='different'),dict(project='other'),dict(at=now-3601),
                    dict(at=now+900),dict(passed=True),dict(passed=10),dict(checks={})]:
            self.write_report(**bad)
            self.assertEqual(work['report'](self.home,'owner','p1',now)[1],0)
        self.assertEqual(work['report'](self.home,'owner','p2',now)[1],0)

    def test_changed_snapshot_stops_approval(self):
        self.box.handle('owner',self.req)
        self.write_report(passed=8,checks=dict(balance=True,freshness=True,isolation=True))
        self.run_draft()
        self.assertIn('8/8',self.row['draft'])
        self.assertNotIn('只等客户',self.row['draft'])
        self.write_report(passed=6)
        result=self.box.handle('owner',dict(action='inbox-confirm',id=self.row['id'],
                                              token=self.row['token'],text=self.row['draft']))
        self.assertIn('快照已变化',result['error'])
        self.assertFalse(self.row['token'])
        self.assertEqual(self.row['phase'],'failed')
        self.api.reply.assert_not_called()

    def test_expired_approval_and_private_history(self):
        self.box.handle('owner',dict(self.req,fact='等待复测'))
        self.run_draft()
        self.row['work']['expires']=now-1
        self.assertIn('过期',self.box.handle('owner',dict(action='inbox-confirm',id=self.row['id'],
                                  token=self.row['token'],text='确认'))['error'])
        self.api.reply.assert_not_called()
        peers=[msg('om_other','ou_x','其他人发言'),msg('om_self','ou_self','我上次说的'),
               msg('om_wrong','ou_a','不在本会话','oc_other')]
        recent=work['history'](peers,dict(self.row,kind='p2p'),cfg['self'],peer['BASE']['visible_message'])
        self.assertEqual([r['text'] for r in recent],['我上次说的'])

    def test_profile_invalidation_and_authorization(self):
        self.run_draft()
        old=self.row['token']
        for bad in [dict(scope='oc_other'),dict(who='ou_other'),dict(note='密码：123'),dict(role='x'*301),
                    dict(project='../abc'),dict(factory='shell')]:
            self.assertIn('error',self.box.handle('owner',dict(self.req,**bad)))
        self.assertIn('error',self.box.handle('other',self.req))
        self.assertFalse(self.box.profiles)
        res=self.box.handle('owner',dict(self.req,fact='等待现场复核'))
        self.assertEqual(self.row['phase'],'queued')
        self.assertIn('error',self.box.handle('owner',dict(action='inbox-confirm',id=self.row['id'],token=old,text='x')))
        self.assertIn('等待现场复核',str(self.run_draft()))
        self.assertIn('error',self.box.handle('owner',self.req))
        version=res['profiles']['oc_team']['version']
        self.box.handle('owner',dict(self.req,version=version,clear=True))
        self.assertFalse(self.box.profiles)
        self.assertEqual(self.row['phase'],'failed')
        self.assertFalse(self.row['token'])
        self.assertNotIn('资源协调',self.box.path.read_text())

    def test_separate_chat_and_person(self):
        self.box.handle('owner',self.req)
        m=self.box.profiles['oc_team']
        self.assertNotIn('资源协调',str(work['plan'](dict(self.row,who='ou_b',text='进度如何'),m,[],None,self.home,'owner',now)))
        self.assertNotEqual(work['scope'](self.row),work['scope'](dict(self.row,kind='p2p')))
        self.assertNotEqual(work['scope'](self.row),work['scope'](dict(self.row,chat='oc_other')))
        self.messages[0]['content']='需要技能上架'
        ctx=self.run_draft()
        self.assertEqual(self.row['work']['factory'],'review')
        self.assertNotIn('资源协调',str(ctx))
        self.assertFalse(self.row['work']['project'])

    def test_expiry_and_changes_during_draft(self):
        self.box.handle('owner',dict(self.req,fact='待复测'))
        m=self.box.profiles['oc_team']
        m['at']=now-90000
        req=dict(self.req,version=m['version'],fact='待复测',role='修改偏好')
        self.box.handle('owner',req)
        self.assertNotIn('待复测',str(self.run_draft()))
        self.assertIn('旧事实已跳过',self.row['work']['sources'])
        self.box.generate.side_effect=lambda payload:self.box.handle('owner',dict(req,clear=True,version=self.box.profiles['oc_team']['version'])) and '过时'
        self.row['phase']='drafting'
        self.box.prepare(self.row)
        self.assertEqual(self.row['phase'],'queued')
        self.assertFalse(self.row['draft'])

    def test_jev_only_gets_fixed_terms(self):
        key=self.home/'key'
        key.write_text('unit')
        opener=Mock()
        def answer(score):
            opener.open.return_value=io.BytesIO(json.dumps(dict(answers=dict(business=dict(type='choice',choice='presales',confidence=score)))).encode())
        with patch.dict(os.environ,FLEET_ROUTER_URL='https://test.invalid',FLEET_ROUTER_KEY_FILE=str(key)),patch('urllib.request.build_opener',return_value=opener):
            self.relay.router=(os.environ.pop('FLEET_ROUTER_URL'),os.environ.pop('FLEET_ROUTER_KEY_FILE'))
            answer(.92)
            classify=self.box.api.classify
            self.assertEqual(work['route']('小陈问星河私有需求方案报价','',classify)[0],'presales')
            request=json.loads(opener.open.call_args.args[0].data)
            self.assertEqual(set(request['state'].split()),{'需求','方案','报价'})
            self.assertNotIn('星河',str(request))
            answer(.84)
            self.assertEqual(classify([1,3])[0],'review')
            self.assertEqual(classify(['私人数据'])[0],'review')
            self.assertEqual(classify([-1])[0],'review')
            opener.open.side_effect=TimeoutError()
            self.assertEqual(classify([1])[0],'review')
            self.assertEqual(opener.open.call_count,3)

    def test_fixed_routes_and_conflict(self):
        decide=Mock()
        for text,expected in [('技能包评测','skills'),('额度治理','delivery'),('SOR 应答','presales'),
                              ('技能包和技术要求书','review'),('早啊','general')]:
            self.assertEqual(work['route'](text,'',decide)[0],expected)
        self.assertEqual(work['route']('项目进展','delivery',decide),('delivery','会话绑定'))
        decide.assert_not_called()


if __name__=='__main__':
    unittest.main()
