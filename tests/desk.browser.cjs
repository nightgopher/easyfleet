// No live services. Keep a trace of writes for isolation assertions.
const {chromium}=require('playwright')
const assert=require('node:assert/strict')
const path=require('node:path')
;(async()=>{
 const browser=await chromium.launch({channel:'chrome'})
 try{
  const p=await browser.newPage({viewport:{width:1440,height:900},serviceWorkers:'block'})
  p.setDefaultTimeout(5500)
  const errors=[],sent=[]
  p.on('pageerror',e=>{errors.push(e.message);console.error(e.message)})
  const me={workspace_id:'w',owner_id:'u'}
  const rt={...me,id:'rt',daemon_id:'mac',name:'Codex (Mac)',provider:'codex',status:'online',metadata:{capabilities:['easyfleet-directory-v1']}}
  const agent={...me,id:'ag',name:'Codex',permission_mode:'private',runtime_id:'rt',model:'test'}
  const project={workspace_id:'w',id:'p',title:'EasyFleet',creator_id:'u',visibility:'private'}
  const sessions=[{...me,creator_id:'u',id:'s',title:'会话管理',agent_id:'ag',project_id:'p',status:'active'}]
  const messages={s:['先整理讨论','已完成整理','后续私有内容'].map((content,i)=>({role:i%2?'assistant':'user',content,created_at:'2026-12-01T00:00:0'+i+'Z'}))}
  const links={},bindings={}
  await p.route('**/*',route=>{
   const req=route.request(),url=new URL(req.url()),x=url.pathname
   if(url.host!=='example.test')return route.abort()
   if(!x.startsWith('/api/')&&!x.startsWith('/dispatch/'))return route.fulfill({path:path.join(__dirname,'../web',x==='/'?'index.html':x)})
   let result=({'/api/status':{Devices:[]},'/api/jobs':[], '/dispatch/me':{id:'u'},'/dispatch/workspaces':[{slug:'easyfleet',id:'w'}],
    '/dispatch/runtimes':[rt],'/dispatch/agents':[agent],'/dispatch/chat/sessions':sessions,'/dispatch/projects':{projects:[project]},
    '/dispatch/projects/p/resources':{resources:[{resource_type:'local_directory',resource_ref:{daemon_id:'mac',local_path:'/work/test'}}]},
    '/dispatch/chat/pending-tasks':{tasks:[]},'/dispatch/threads':{},'/dispatch/autopilots':{autopilots:[]}})[x]
   const a=req.postDataJSON()
   if(x==='/dispatch/desk'){
    if(a?.action==='bind')bindings.p={repo:a.repo,folder:a.folder}
    if(a?.action==='link')links[a.session]=a
    if(a?.action==='review')Object.assign(links[a.session],a)
    result=({issues:{items:[{number:42,title:'检查长链接 <script>',owners:['test']}]},changes:{items:[{number:12,title:'fix',owners:[]}]},ci:{status:'检查通过'}})[a?.action]||{links,bindings}
   }
   if(x==='/dispatch/product')result={product:a.action==='preview'?{docs:[{id:'d',title:'提纲',text:'测试材料'}]}:{total:1,rows:a.folder?[{id:'d',name:'提纲'}]:[{id:'f',name:'资料',folder:true}]}}
   if(x==='/dispatch/product'&&a.action==='publish')result={product:a.ticket?{path:'资料/标题.md',revision:'v1',written:true}:{ticket:'test',path:'资料/标题.md',markdown:a.decision}}
   if(x==='/dispatch/product'&&a.action==='wx-groups')result={product:{groups:['测试群']}}
   if(x==='/dispatch/product'&&a.action==='wx-history')result={product:{messages:[{time:'time',text:'synthetic requirement'}]}}
   if(x==='/dispatch/chat/sessions'&&a){
    result={...sessions[0],id:'s'+sessions.length,...a};sessions.push(result)
   }
   if(x.endsWith('/messages')){
    const key=x.split('/').at(-2)
    if(a){sent.push(a);messages[key]=[{...a,role:'user'},{role:'assistant',content:'分支结论'}];result={task_id:'t'}}
    else result=messages[key]||[]
   }
   return route.fulfill({json:result||{}})
  })
  const click=s=>p.locator(s).first().click()
  await p.goto('https://example.test/#agent/s')
  await click('[data-desk=config]')
  await p.fill('[name=repo]','https://github.com/test/example.git')
  await p.fill('[name=folder]','资料')
  await click('.deskForm .primary')
  await p.waitForSelector('[data-desk="delegate:42"]')
  assert.equal(await p.locator('#projectPanel script').count(),0)
  await click('[data-panel=changes]')
  await click('[data-desk="ci:12"]')
  await p.getByText('检查通过').waitFor()
  await click('[data-panel=docs]')
  await p.getByText('提纲',{exact:true}).click()
  await click('.quietDialog .primary')
  assert.match(await p.inputValue('#prompt'),/测试材料/)
  await click('[data-desk=messages]')
  await click('[data-desk=wx]')
  await p.selectOption('[aria-label=选择来源群]','0')
  await click('[data-desk=query]')
  await click('.quietDialog .deskChoices button')
  await click('[data-desk=append]')
  assert.match(await p.inputValue('#prompt'),/synthetic requirement/)
  await click('[data-extract="1"]')
  await click('.deskForm .primary')
  await click('.quietDialog section .primary')
  await p.getByText(/已归档并核对/).waitFor()
  await click('.quietDialog [aria-label=关闭]')
  if(process.env.DESK_SCREEN)await p.screenshot({path:process.env.DESK_SCREEN})
  await click('[data-fork="1"]')
  assert.doesNotMatch(await p.inputValue('[name=background]'),/后续私有内容/)
  await p.fill('[name=task]','只讨论方案')
  await click('.deskForm .primary')
  await p.waitForURL('**/#agent/s1')
  assert.equal(links.s1.parent,'s')
  assert.match(sent[0].content,/已完成整理/)
  assert.doesNotMatch(sent[0].content,/后续私有内容|测试材料/)
  await p.reload()
  await click('[data-desk="open:s"]')
  await click('[data-desk=summary]')
  await p.check('.deskForm input[type=checkbox]')
  await click('.deskForm .primary')
  await p.waitForFunction(()=>document.querySelector('#prompt').value.includes('分支结论'))
  await click('[data-panel=issues]')
  await click('[data-desk="delegate:42"]')
  await click('.deskForm .primary')
  await p.waitForURL('**/#agent/s2')
  assert.equal(links.s2.issue,42)
  assert.match(sent[1].content,/^\/isolated /)
  await click('[data-panel=changes]')
  await click('[data-desk="relate:12"]')
  await click('.deskForm .primary')
  await click('[data-panel=issues]')
  await click('[data-desk="review:s2"]')
  await click('[data-desk=accept]')
  await p.locator('#projectPanel').getByText(/已验收/).waitFor()
  assert.equal(links.s2.change,12)
  assert.equal(links.s2.accepted,true)
  assert.equal(sent.length,2)
  if(process.env.DESK_TASKS)await p.screenshot({path:process.env.DESK_TASKS})
  await p.setViewportSize({width:375,height:800})
  await click('#side')
  await p.waitForSelector('#projectPanel')
  assert.ok(await p.locator('#rail').evaluate(el=>el.scrollWidth<=el.clientWidth+1))
  await p.setViewportSize({width:1440,height:900})
  await click('[data-desk=schedule]')
  await p.waitForSelector('.autoDialog')
  assert.equal(await p.inputValue('.autoDialog [name=project]'),'p')
  assert.match(await p.inputValue('.autoDialog [name=description]'),/github.com\/test\/example/)
  await p.selectOption('[aria-label="任务模板"]',{label:'agent-ready 修复至 PR'})
  assert.match(await p.inputValue('.autoDialog [name=description]'),/agent-ready/)
  assert.deepEqual(errors,[])
  console.log('PASS binding, repository, CI, Quiet, fork cutoff, reload, summary, isolated delegation, mobile')
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
