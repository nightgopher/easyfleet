const {test}=require('node:test')
const assert=require('node:assert/strict')
const fs=require('node:fs')
const vm=require('node:vm')
const src=fs.readFileSync(__dirname+'/../web/dispatch.js','utf8')
const {expertRefs,relevantExcerpts}=vm.runInNewContext(
  src.slice(src.indexOf('  function relevantExcerpts('),src.indexOf('  const expertMark='))+
  '\n;({expertRefs,relevantExcerpts})')
const doc={id:'a',title:'上线记录',text:'部署前检查回调',revision:'v1'}
test('manual references take precedence without another fetch',async()=>{
  for(const selection of [{ids:['a']},{quiet:[{id:'a'}]}]){
    assert.equal(await expertRefs({sources:['a','a']},'部署',selection),'')
  }
  assert.equal(await expertRefs({sources:[]},'部署'),'')
})
test('skip preference duplicates, greetings and unrelated context',()=>{
  for(const q of ['你好','帮我看看','修改按钮颜色','']){
    assert.equal(relevantExcerpts([doc],q,'').length,0)
  }
  assert.equal(relevantExcerpts([doc],'部署',doc.text).length,0)
})
test('matches later text, bounds Unicode excerpts, normalizes case',()=>{
  const text='图'.repeat(440)+'EasyFleet'+'图'.repeat(450)
  const [hit]=relevantExcerpts([{...doc,text}],'easyfleet','')
  assert(hit.text.includes('EasyFleet'))
  assert(Array.from(hit.text).length<=300)
})
