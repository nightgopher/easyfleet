import runpy
import secrets
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock

peer=runpy.run_path(str(Path(__file__).resolve().parents[1]/'deploy/inbox_peer.py'))


class TestRelay(unittest.TestCase):
    def setUp(self):
        self.api = Mock()
        self.api.context.return_value='问题'
        self.row=dict(mid='om_demo',chat='oc_demo',name='测试',who='ou_a',sender='测试',kind='p2p')
        self.api.search.return_value=[self.row]
        self.bridge=peer['Relay']({'owner':'owner'},b'x'*64,self.api,secrets.token_bytes(32))
        now=int(time.time())
        self.item=dict(self.bridge.rpc(dict(op='search',start=now-12,end=now))[0],
                       phase='ready',id='draft-a',token='token-a',text='问题',draft='收到')

    def forward(self,req,response):
        self.bridge.alive=time.monotonic()
        answers=[]
        thread=threading.Thread(target=lambda:answers.append(self.bridge.handle('owner',req)))
        thread.start()
        job=self.bridge.rpc(dict(op='poll'))
        self.assertEqual(job['request'],req)
        self.bridge.rpc(dict(op='result',job=job['job'],response=response))
        thread.join(2)
        self.assertEqual(answers,[response])

    def test_pi_owner_online_capability_and_scoped_source(self):
        b=self.bridge
        with self.assertRaises(ConnectionError):
            b.expert('owner','m',{})
        self.assertIn('error',b.handle('owner',dict(action='expert-pi')))
        b.alive=b.pi_seen=time.monotonic()
        with self.assertRaises(ConnectionError):
            b.expert('other','m',{})
        responses=[]
        fetch=Mock(return_value='note')
        t=threading.Thread(target=lambda:responses.append(b.expert('owner','m',{},['meter_rules'],fetch)))
        t.start()
        job=b.rpc(dict(op='poll',expert='alice-pi-v1'))
        self.assertEqual(job['request']['runtime'],'alice-pi')
        def read(name):
            return b.rpc(dict(op='expert-source',job=job['job'],name=name))
        with self.assertRaises(ValueError):
            read('meter_feedback')
        self.assertEqual(read('meter_rules'),'note')
        with self.assertRaises(ValueError):
            read('meter_rules')
        b.rpc(dict(op='result',job=job['job'],response=dict(runtime='alice-pi',model='m',
            used=['meter_rules'],answer='done')))
        t.join(2)
        self.assertEqual(responses,[('done',{'meter_rules':'note'})])
        with self.assertRaises(ValueError):
            read('meter_rules')
        fetch.assert_called_once()
        b.pi_seen-=40
        self.assertFalse(b.pi_online())

    def approve(self):
        self.forward(dict(action='inbox-list'),dict(items=[self.item]))
        self.forward(dict(action='inbox-confirm',id='draft-a',token='token-a',text='收到'),dict(items=[]))

    def test_owner_dm_lease_expires_and_pause_invalidates_inflight_list(self):
        self.assertFalse(self.bridge.dm_enabled())
        self.forward(dict(action='inbox-list'),dict(enabled=True,items=[]))
        self.assertTrue(self.bridge.dm_enabled())
        self.bridge.dm_enabled_until=time.monotonic()-1
        self.assertFalse(self.bridge.dm_enabled())
        reader=threading.Thread(target=self.bridge.handle,args=('owner',dict(action='inbox-list')))
        reader.start()
        job=self.bridge.rpc(dict(op='poll'))
        self.forward(dict(action='inbox-pause'),dict(enabled=False,items=[]))
        self.bridge.rpc(dict(op='result',job=job['job'],response=dict(enabled=True,items=[])))
        reader.join(2)
        self.assertFalse(self.bridge.dm_enabled())

    def test_confirmation_once(self):
        self.approve()
        self.bridge.rpc(dict(op='reply',row=self.item))
        with self.assertRaises(ValueError):
            self.bridge.rpc(dict(op='reply',row=self.item))
        self.api.reply.assert_called_once()

    def test_tamper(self):
        self.approve()
        for item in (dict(self.item,mid='om_x'),dict(self.item,draft='其他文字')):
            with self.assertRaises(ValueError):
                self.bridge.rpc(dict(op='reply',row=item))
        self.api.reply.assert_not_called()

    def test_changed_or_recalled(self):
        self.approve()
        self.api.context.return_value=None
        with self.assertRaises(ValueError):
            self.bridge.rpc(dict(op='reply',row=self.item))
        self.api.reply.assert_not_called()

    def test_signed_card_revision(self):
        row=dict(self.row,revision='v1')
        row['ticket']=self.bridge.ticket(row)
        self.assertEqual(self.bridge.rpc(dict(op='context',row=row)),'问题')
        with self.assertRaises(ValueError):
            self.bridge.rpc(dict(op='context',row=dict(row,revision='v2')))
        row.pop('revision')
        with self.assertRaises(ValueError):
            self.bridge.rpc(dict(op='context',row=row))

    def test_private_review_full_content_and_fallback(self):
        import subprocess
        box=peer['AliceInbox'].__new__(peer['AliceInbox'])
        box.lock=threading.RLock()
        box.state=dict(enabled=True)
        box.complete=Mock(return_value='意见')
        req=dict(question='如何评价',private=dict(name='小王',rows=[
            dict(card=True,time='2026-12-22 12:01',text='请核对范围'+'a'*2200+'折叠结论')]))
        self.assertEqual(box.answer(req),'意见')
        self.assertIn('折叠结论',str(box.complete.call_args))
        box.complete.side_effect=subprocess.TimeoutExpired('model',45)
        self.assertIn('请核对范围',box.answer(req))

    def test_offline_wrong_owner_and_unapproved(self):
        for user in ['owner','not-owner']:
            self.assertIn('error',self.bridge.handle(user,dict(action='inbox-list')))
        with self.assertRaises(ValueError):
            self.bridge.rpc(dict(op='reply',row=self.item))
        self.api.reply.assert_not_called()

    def test_reconnect_and_uncertain(self):
        self.approve()
        self.api.reply.side_effect=TimeoutError
        with self.assertRaises(TimeoutError):
            self.bridge.rpc(dict(op='reply',row=self.item))
        with self.assertRaises(ValueError):
            self.bridge.rpc(dict(op='reply',row=self.item))
        self.api.reply.assert_called_once()

if __name__=='__main__':
    unittest.main()
