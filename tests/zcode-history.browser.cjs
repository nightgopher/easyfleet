// Isolated multi-agent history fixtures. No calls to a real workspace.
const {chromium}=require('playwright')
const assert=require('node:assert/strict')
const path=require('node:path')
;(async()=>{
 const browser=await chromium.launch({channel:'chrome'})
 try{
  const p=await browser.newPage({serviceWorkers:'block',viewport:{width:1360,height:810}})
  p.setDefaultTimeout(15000)
  const owner={workspace_id:'w',owner_id:'u'}
  const runtime={...owner,id:'r',provider:'zcode',name:'ZCode (Mac)',daemon_id:'mac',status:'online',metadata:{capabilities:['easyfleet-chat-effort-v1']}}
  const agent={...owner,id:'ag',permission_mode:'private',runtime_id:'r',model:'glm',thinking_level:'low'}
  const chat={id:'original',workspace_id:'w',creator_id:'u',status:'active',title:'空白会话',agent_id:'ag'}
  const errors=[],requests=[]
  const messages=[
    {role:'user',content:'查一下空间占用',task_id:'scan'},
    {role:'assistant',content:'上面就是完整的扫描报告。你可以按分组查看。',task_id:'scan'},
    {role:'assistant',content:'检查完成',task_id:'plain'}
  ]
  const report='## 可清理项清单\n\n| 项目 | 说明 |\n|---|---|\n| 开发缓存 | 需要时重新生成 |\n| 应用缓存 | 先退出对应应用 |'
  const events=[
    {seq:1,type:'text',content:'正在检查磁盘。'},
    {seq:2,type:'tool_use',tool:'Bash',content:'SECRET'},
    {seq:3,type:'tool_result',content:'SECRET'},
    {seq:4,type:'thinking',content:'SECRET'},
    {seq:5,type:'text',details_hidden:true,content:'SECRET'},
    {seq:6,type:'text',content:report.slice(0,9)},
    {seq:7,type:'text',content:report.slice(9)},
    {seq:8,type:'tool_use',tool:'AskUserQuestion'},
    {seq:9,type:'tool_result',content:'SECRET'},
    {seq:10,type:'text',content:messages[1].content}
  ]
  p.on('pageerror',e=>errors.push(e.message))
  await p.route('**/*',async route=>{
   const req=route.request(),url=new URL(req.url()),x=url.pathname
   if(url.host!=='example.test')return route.abort()
   if(!x.startsWith('/api/')&&!x.startsWith('/dispatch/'))return route.fulfill({path:path.join(__dirname,'../web',x==='/'?'index.html':x)})
   let value=({'/api/status':{Devices:[]},'/api/jobs':[], '/dispatch/me':{id:'u'},
    '/dispatch/workspaces':[{slug:'easyfleet',id:'w'}],'/dispatch/runtimes':[runtime],'/dispatch/agents':[agent],
    '/dispatch/chat/sessions':[chat],'/dispatch/projects':{projects:[]},'/dispatch/threads':{},
    '/dispatch/routing':{hosts:{mac:{bound:false}},serverContext:true,turnEffort:true,terms:[]},
    '/dispatch/chat/pending-tasks':{tasks:[]}
   })[x]||{}
   if(x.endsWith('/models'))value={status:'completed',models:[{id:'glm',thinking:{supported_levels:[{value:'low'},{value:'high'}]}}]}
   if(x==='/dispatch/chat/sessions/original/messages')value=messages
   if(x.startsWith('/dispatch/tasks/')){
     requests.push(x)
     if(x.includes('/plain/')&&requests.length===2)return route.fulfill({status:502,json:{}})
     value={events:x.includes('/scan/')?events:[{seq:1,type:'text',content:messages[2].content}]}
   }
   await route.fulfill({json:value})
  })
  await p.addInitScript(()=>Object.defineProperty(navigator,'clipboard',{value:{writeText:async text=>{window.copied=text}}}))
  await p.goto('http://example.test/#agent/original')
  const box=p.locator('.turnHistory').first()
  await box.locator('table').waitFor()
  assert.deepEqual(requests,['/dispatch/tasks/scan/messages'])
  assert.equal(await box.evaluate(el=>el.open),true)
  assert.equal(await box.locator('tbody tr').count(),2)
  assert.equal(await p.getByText(messages[1].content,{exact:true}).count(),1)
  assert.ok(!(await p.textContent('#messages')).includes('SECRET'))
  await p.locator('.reply [data-copy]').first().click()
  assert.equal(await p.evaluate(()=>window.copied),report+'\n\n'+messages[1].content)
  await box.locator('summary').first().click()
  await p.locator('.reply [data-copy]').first().click()
  assert.equal(await p.evaluate(()=>window.copied),messages[1].content)
  await box.locator('summary').first().click()
  for(const width of [1360,390]){
    await p.setViewportSize({width,height:800})
    await box.scrollIntoViewIfNeeded()
    assert.ok(await p.$eval('#messages',el=>el.scrollWidth<=el.clientWidth+1))
  }
  const plain=p.locator('.turnHistory').last()
  await plain.locator('summary').click()
  await plain.getByText(/读取失败/).waitFor()
  await plain.locator('summary').click()
  await plain.locator('summary').click()
  await plain.getByText(/没有其他/).waitFor()
  await p.reload()
  await box.locator('table').waitFor()
  // Reopen the same fixture with different protocol shapes. None should
  // require an AskUserQuestion event to make pre-tool text retrievable.
  const text=(seq,content)=>({type:'text',seq,content})
  const tool=(seq,tool)=>({type:'tool_use',seq,tool})
  const close='已检查完毕。'
  for(const [name,provider,final,steps,expanded] of [
    ['Codex','codex','检查结果见上文。',[text(1,report),tool(2,'request_user_input')],true],
    ['Claude Code','claude','上面是检查清单。',[text(1,report),tool(2,'Read')],true],
    ['Pi','pi',close,[text(1,report),tool(2,'bash')],false],
    ['产品 Agent','pi',close,[text(1,report),tool(2,'read')],false],
    ['Antigravity','antigravity',close,[text(1,report+'\n\n')],false],
    ['EasyAgent','pi',close,[],false],
    ['Codex','codex','如上所述，测试已通过。',[text(1,'正在核对。'),tool(2,'exec_command')],false]
  ]){
    runtime.provider=provider
    runtime.name=(name==='产品 Agent'?'Fleet Product':name)+' (Mac)'
    runtime.profile_id=['产品 Agent','EasyAgent'].includes(name)?'profile':null
    messages[1].content=final
    requests.length=0
    events.splice(0,events.length,...steps,text(3,final))
    await p.reload()
    await box.waitFor()
    if(expanded)await box.locator('table').waitFor()
    else{
      if(final===close)assert.equal(requests.length,0)
      assert.equal(await box.evaluate(el=>el.open),false)
      await box.locator('summary').first().click()
    }
    if(!steps.length)await box.getByText(/没有其他/).waitFor()
    else if(final.startsWith('如上'))await box.getByText('正在核对。').waitFor()
    else await box.locator('table').waitFor()
    assert.equal(await box.evaluate((el,final)=>el.textContent.includes(final),final),false)
    assert.deepEqual(requests,['/dispatch/tasks/scan/messages'])
  }
  assert.deepEqual(errors,[])
  console.log('PASS ZCode, Codex, Claude Code, Pi, product, Antigravity and EasyAgent history, retry, copy, reload and mobile')
 }finally{await browser.close()}
})()
