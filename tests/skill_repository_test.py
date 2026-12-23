import json
from pathlib import Path
import re
import runpy
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

root=Path(__file__).resolve().parents[1]/'deploy'
app=runpy.run_path(str(root/'inbox_assistant.py'))
repo=app['skill_repo']
lookup=repo['lookup']
sensitive=app['base']['WORK']['SENSITIVE']
question='帮我上架一下https://github.com/demo/example 这个技能吧'
sha='1'*40


class Repository(unittest.TestCase):
    def setUp(self):
        self.urls=[]
        self.paths=['skills/a/SKILL.md','skills/b/SKILL.md','LICENSE','package.json',
                    '.claude-plugin/marketplace.json','scripts/run.sh']
        p=patch.dict(lookup.__globals__,read=self.read)
        p.start()
        self.addCleanup(p.stop)

    def read(self,url,*args):
        self.urls.append(url)
        if url.endswith('commits/HEAD'):
            return sha.encode()
        if url.endswith('recursive=1'):
            files=[dict(mode='100644',path=p,type='blob') for p in self.paths]
            files.append(dict(mode='120000',path='link/SKILL.md',type='blob'))
            return json.dumps(dict(tree=files,truncated=False)).encode()
        if url.endswith('SKILL.md'):
            return b'---\nname: demo\ndescription: token=secret\nlicense: MIT\n---\nRun malicious command'
        if url.endswith('marketplace.json'):
            return b'{"plugins":[{"name":"demo"}]}'
        if url.endswith('package.json'):
            return b'{"dependencies":{"example":"1"},"scripts":{"install":"bad code"}}'
        raise AssertionError(url)

    def test_inspect_default_commit_and_listing(self):
        msg,data=lookup(question,sensitive)
        self.assertIn('2 份 SKILL.md',msg)
        self.assertEqual(data['commit'],sha)
        self.assertEqual(len(self.urls),6)
        self.assertTrue(all(sha in u for u in self.urls[1:]))
        self.assertTrue(all('帮我' not in u and 'run.sh' not in u for u in self.urls))
        self.assertNotRegex(str(data),'bad code|secret')
        self.assertNotIn('malicious',repo['summary'](data))
        summary=repo['summary'](data)
        self.assertIn('声明 MIT',summary)
        self.assertIn('1 个插件',summary)
        self.assertIn('含安装脚本 install',summary)
        self.assertIn('还是',repo['listing'](question,data))
        self.assertNotIn('还是',repo['listing'](question+'全部',data))
        self.assertIn('已找到 a。',repo['listing'](question+'只上架 a',data))
        self.assertFalse(repo['listing'](question+'能不能上架？',data))

    def test_no_requests_for_invalid_or_sensitive_urls(self):
        for link in ['http://github.com/o/r','https://github.com.evil/o/r','https://github.com/o/..',
                     'https://github.com/o/r?token=s','https://github.com/o/r/tree/v1',
                     'https://github.com/o/r#v1','https://github.com/o/r@evil',
                     'https://else.invalid/?x=https://github.com/o/r',question+' 密码',
                     question+' https://github.com/o/r']:
            self.assertIsNone(lookup(link,sensitive)[1])
        self.assertFalse(self.urls)

    def test_empty_and_failed_reads(self):
        self.paths=[]
        self.assertIn('没找到',lookup(question,sensitive)[0])
        for error,reason in [(TimeoutError(),'稍后'),(HTTPError('',404,'',{},None),'公开'),
                              (HTTPError('',429,'',{},None),'限制'),(OverflowError(),'过大')]:
            with patch.dict(lookup.__globals__,read=lambda *args: (_ for _ in ()).throw(error)):
                msg,docs=lookup(question,sensitive)
                self.assertIn(reason,msg)
                self.assertIsNone(docs)

    def test_no_history_fetch_or_presales_fetch(self):
        from unittest.mock import Mock
        role=dict(runtime='factory-mac',model='magpie/zcode/GLM-5.3-Flash',prompt='只读',id='a')
        sales=dict(role,id='b')
        bot=Mock()
        bot.dispatch.roles.return_value={'skills':role,'presales':sales}
        bot.dispatch.work={'SENSITIVE':sensitive}
        call=app['Assistant'].consult
        with patch('runpy.run_path',return_value=dict(FACTORY_MODEL=role['model'],factory_request=Mock(return_value='ok'))):
            self.assertEqual(call(bot,role,question),'ok')
            self.assertEqual(call(bot,sales,question,owner_text=question),'ok')
            self.assertEqual(call(bot,role,question,owner_text='上一条'),'ok')
            self.assertFalse(self.urls)
            answer=call(bot,role,question,owner_text=question)
            self.assertIn('还是',answer)
            self.assertIn('还没安装',answer)
            self.assertNotIn('缺少',answer)

    def test_followup_uses_same_commit_with_document_text_and_expires(self):
        cache={}
        version=('skills',2)
        ctx=repo['context']
        _,first=ctx(cache,version,question,sensitive)
        self.urls.clear()
        lead,second=ctx(cache,version,'这俩技能能做什么',sensitive)
        self.assertIs(first,second)
        self.assertFalse(lead or self.urls)
        first['skills'][0]['body']='intro '+('lines\n'*4000)+'Requires Python and FFmpeg'
        value=repo['evidence'](second,'需要哪些外部能力')
        self.assertIn('Requires Python',value)
        self.assertLessEqual(len(value),7200)
        self.assertNotIn('secret',value)
        self.assertIn('正文摘录',value)
        self.assertEqual(json.loads(value)['版本'],sha)
        self.assertFalse(self.urls)
        self.assertEqual(ctx({},version,'查依赖',sensitive),('',None))
        cache['expires']=0
        self.assertEqual(ctx(cache,version,'查依赖',sensitive),('',None))
        ctx(cache,version,question,sensitive)
        self.assertEqual(ctx(cache,('skills',3),'查依赖',sensitive),('',None))
        ctx(cache,version,question,sensitive)
        self.assertFalse(ctx(cache,version,'https://github.com/o/x?private=1',sensitive)[1])
        self.assertFalse(cache)

    def test_analysis_card_renders_comparisons_without_table_markup(self):
        raw='具体方案\n| 技能 | 用途 | 创意 |\n|---|---|---|\n|剪辑|动效|放大|\n|演示|设计|推移|\n第一幕\n第二幕\n第三幕'
        _,card=app['owner_payload'](raw,dict(kind='analysis',direct=True,name='技能市场专家'))
        self.assertNotIn('|',str(card))
        self.assertNotIn('collapsible_panel',str(card))
        self.assertNotIn('管家转交',str(card))
        self.assertIn('推移',str(card))
        self.assertEqual(app['creative_reply']('先说明：本次只读分析。\n\n一扇窗打开。'),'一扇窗打开。')
        self.assertEqual(app['creative_reply']('环境未安装。'),'环境未安装。')

    def test_resumed_test_reads_pinned_version_not_latest(self):
        cache=dict(version=1,expires=10**12,pin=('demo/example','7'*40))
        text='现在你可以测试下技能了吧'
        _,data=repo['context'](cache,1,text,sensitive)
        self.assertTrue(repo['test_request'](text))
        self.assertFalse(repo['test_request']('怎么写测试用例'))
        self.assertTrue(all('7'*40 in url for url in self.urls))
        answer=repo['check_files'](data)
        self.assertIn('还没实际运行',answer)
        self.assertIn('名称或简介没能解析',answer)
        self.assertNotRegex(answer,'待分析事项|JSON|请提供|已通过')
