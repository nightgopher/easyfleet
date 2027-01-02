// No live services. Keep a trace of writes for isolation assertions.
const {chromium}=require('playwright')
const assert=require('node:assert/strict')
const path=require('node:path')
;(async()=>{
 const browser=await chromium.launch({channel:'chrome'})
 try{
  const p=await browser.newPage({viewport:{width:1440,height:900},serviceWorkers:'block'})
  p.setDefaultTimeout(Number(process.env.DESK_TIMEOUT)||12000)
  const errors=[],sent=[]
  p.on('pageerror',e=>{errors.push(e.message);console.error(e.message)})
  const me={workspace_id:'w',owner_id:'u'}
  const provider=process.env.DESK_PROVIDER||'codex'
  assert.ok(['codex','pi','antigravity'].includes(provider))
  const rt={...me,id:'rt',daemon_id:'mac',name:'Codex (Mac)',provider,status:'online',metadata:{capabilities:['easyfleet-directory-v1','easyfleet-layerfs-v1','easyfleet-layerfs-scoped-v1','ef-lfs-148de9c5a7a44d19e56cd9ae']}}
  if(provider!=='codex'){
    rt.name=provider+' (Mac)'
    rt.metadata.capabilities.push('ef-lfs-148de9c5a7a44d19e56cd9ae-'+provider)
  }
  const agent={...me,id:'ag',name:provider==='codex'?'Codex':provider,permission_mode:'private',runtime_id:'rt',model:'test'}
  const project={workspace_id:'w',id:'p',title:'EasyFleet',creator_id:'u',visibility:'private'}
  const sessions=[{...me,creator_id:'u',id:'s',title:'会话管理',agent_id:'ag',project_id:'p',status:'active'}]
  const messages={s:['先整理讨论','已完成整理','后续私有内容'].map((content,i)=>({role:i%2?'assistant':'user',content,created_at:'2026-12-01T00:00:0'+i+'Z'}))}
  const links={},bindings={}
 let offline=false
 const kb={id:'kb',name:'知识库',folder:true},folder={id:'f',name:'项目资料',folder:true}
 const folders=Array.from({length:30},(_,i)=>({id:'other'+i,name:'其他'+i,folder:true}))
 const file={id:'d',name:'提纲'}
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
   if(x==='/dispatch/folders'){
    assert.equal(a.daemon,'mac')
    result=a.op==='origin'?{url:'https://github.com/test/example.git'}:
      a.inspect?{git:{repo:'a'.repeat(64)},path:'/work/test'}:{names:['work']}
   }
   if(x==='/dispatch/product'&&a.action==='preview')result={product:{docs:[{id:'d',title:'提纲',text:'测试材料'}]}}
   if(x==='/dispatch/product'&&a.action==='browse'){
    if(offline)return route.fulfill({json:{product:{error:'设备离线'}}})
    const rows=a.query==='项目'?[{...folder,name:'知识库/项目资料'},file]:
      a.query?[]:a.folder==='f'?[file]:a.folder==='kb'?[...folders,folder,file]:[kb]
    result={product:{total:rows.length,rows:rows.slice(a.offset,a.offset+30)}}
   }
   if(x==='/dispatch/product'&&a.action==='publish')result={product:a.ticket?{path:'资料/标题.md',revision:'v1',written:true}:{ticket:'test',path:'资料/标题.md',markdown:a.decision}}
   if(x==='/dispatch/product'&&a.action==='wx-groups')result={product:{groups:['测试群']}}
   if(x==='/dispatch/product'&&a.action==='wx-history')result={product:{messages:[{time:'time',text:'synthetic requirement'}]}}
   if(x==='/dispatch/chat/sessions'&&a){
    result={...sessions[0],id:'s'+sessions.length,...a};sessions.push(result)
   }
   if(x.endsWith('/messages')){
    const key=x.split('/').at(-2)
    if(a){sent.push(a);messages[key]=[{...a,role:'user'},{role:'assistant',content:'分支结论\n\nLayerFS 分支 ef-'+(key==='s1'?'a':'b').repeat(32)+' · 检查点 '+ 'f'.repeat(66)+'（未发布） · 原生挂载'+(key==='s1'?' · 本轮变更 3 项':'')}];result={task_id:'t'}}
    else result=messages[key]||[]
   }
   return route.fulfill({json:result||{}})
  })
  const click=s=>p.locator(s).first().click()
  if(provider!=='codex'){
    bindings.p={repo:'https://github.com/test/example',folder:'知识库/项目资料'}
    const grant=rt.metadata.capabilities.pop()
    await p.goto('https://example.test/#agent/s')
    await p.waitForSelector('#directoryMode',{state:'attached'})
    assert.equal(await p.locator('#directoryMode option[value=layerfs], #directoryMode option[value=ask]').count(),0)
    rt.metadata.capabilities.push(grant)
    await p.goto('about:blank')
  }
  await p.goto('https://example.test/#agent/s')
  if(provider==='codex'){
    await click('[data-desk=config]')
    const choose=s=>p.locator('.deskPicker').getByText(s,{exact:true}).click()
    await p.getByText('github.com/test/example',{exact:true}).waitFor()
    assert.equal(await p.locator('[name=folder]').count(),0)
    offline=true
    await click('[data-picker]')
    await p.getByText('设备离线',{exact:true}).first().waitFor()
    offline=false
    await choose('重试')
    await choose('知识库')
    await choose('下一页')
    await choose('项目资料')
    await choose('选用当前文件夹')
    assert.equal(bindings.p,undefined)
    await click('.deskBinding .primary')
    await p.waitForSelector('[data-desk="delegate:42"]')
    assert.equal(await p.locator('#projectPanel script').count(),0)
    assert.deepEqual(bindings.p,{repo:'https://github.com/test/example',folder:'知识库/项目资料'})
    await click('[data-desk=config]')
    await click('[data-clear]')
    await click('[data-picker]')
    await p.setViewportSize({width:375,height:760})
    await p.fill('.deskPicker input','不存在')
    await p.getByText('没找到匹配的文件夹',{exact:true}).waitFor()
    await p.fill('.deskPicker input','项目')
    await p.getByText('知识库/项目资料',{exact:true}).waitFor()
    assert.equal(await p.locator('.deskPicker').getByText('提纲').count(),0)
    assert.ok(await p.locator('.quietDialog').evaluate(el=>el.scrollWidth<=el.clientWidth+1))
    if(process.env.PICKER_SCREEN)await p.locator('.quietDialog').screenshot({path:process.env.PICKER_SCREEN})
    await click('.chooseFolder')
    await click('[data-picker]')
    await choose('‹ 返回设置')
    assert.equal(await p.locator('[data-picker] span').textContent(),'知识库 / 项目资料')
    await click('[data-clear]')
    await click('.quietDialog [aria-label=关闭]')
    assert.equal(bindings.p.folder,'知识库/项目资料')
    await p.setViewportSize({width:1440,height:900})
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
    await click('[data-desk=config]')
    await click('[data-clear]')
    await click('.deskBinding .primary')
    await p.waitForSelector('[data-desk=config]:has-text("关联 Quiet 目录")')
    assert.equal(bindings.p.folder,'')
    await click('[data-extract="1"]')
    await p.fill('.deskForm [name=title]','保留标题')
    await click('[data-pick]')
    await p.fill('.deskPicker input','项目')
    await click('.chooseFolder')
    assert.equal(await p.inputValue('.deskForm [name=title]'),'保留标题')
    assert.equal(await p.inputValue('.deskForm [name=content]'),'已完成整理')
    assert.equal(bindings.p.folder,'')
    await click('.deskForm .primary')
    await click('.quietDialog section .primary')
    assert.equal(bindings.p.folder,'知识库/项目资料')
    await p.getByText(/已归档并核对/).waitFor()
    await click('.quietDialog [aria-label=关闭]')
    if(process.env.DESK_SCREEN)await p.screenshot({path:process.env.DESK_SCREEN})
  }else{
    await p.waitForSelector('#directoryMode option[value=layerfs]',{state:'attached'})
  }
  assert.equal(await p.locator('#directoryMode option[value=isolated]').count(),0)
  await p.selectOption('#directoryMode','layerfs')
  assert.match(await p.inputValue('#prompt'),/^\/layerfs /)
  await p.selectOption('#directoryMode','')
  await click('[data-fork="1"]')
  assert.doesNotMatch(await p.inputValue('[name=background]'),/后续私有内容/)
  assert.equal(await p.inputValue('.deskForm [name=mode]'),'layerfs')
  assert.equal(await p.locator('.deskForm [name=mode] option[value=isolated]').count(),0)
  await p.fill('[name=task]','补前端')
  await click('[data-more]')
  await p.fill('[name=extra]','写测试')
  await p.setViewportSize({width:375,height:800})
  assert.ok(await p.locator('.quietDialog').evaluate(el=>el.scrollWidth<=el.clientWidth+1))
  await p.setViewportSize({width:1440,height:900})
  await click('.deskForm .primary')
  await p.waitForURL('**/#agent/s1')
  assert.equal(links.s1.parent,'s')
  assert.equal(links.s2.parent,'s')
  assert.match(sent[0].content,/^\/layerfs 补前端/)
  assert.match(sent[1].content,/^\/layerfs 写测试/)
  assert.notEqual(sent[0].submission_id,sent[1].submission_id)
  assert.match(sent[0].content,/已完成整理/)
  assert.doesNotMatch(sent[0].content,/后续私有内容|测试材料/)
  await p.reload()
  await p.waitForFunction(()=>document.querySelector('#directoryMode')?.value==='layerfs')
  await p.fill('#prompt','继续修改')
  await click('#submitTask')
  await p.waitForFunction(()=>document.querySelector('#messages')?.innerText.includes('继续修改'))
  assert.match(sent[2].content,/^\/layerfs 继续修改/)
  p.once('dialog',d=>d.dismiss())
  await p.selectOption('#directoryMode','')
  assert.equal(await p.inputValue('#directoryMode'),'layerfs')
  await click('[data-desk="open:s"]')
  await click('[data-desk=summary]')
  for(const input of await p.locator('.deskForm input[type=checkbox]').all())await input.check()
  await p.getByText('刷新任务进度').click()
  await p.locator('.branchStatus').getByText(/本轮变更 3 项/).waitFor()
  assert.equal(await p.locator('.branchStatus small').filter({hasText:'未发布'}).count(),2)
  await p.getByText('生成 LayerFS 试合并命令').click()
  const command=p.locator('[aria-label=本机试合并命令]')
  await command.waitFor()
  assert.match(await command.inputValue(),/^python3 deploy\/layerfs_review.py p ef-a{32}@f{66} ef-b{32}@f{66}$/)
  assert.equal(sent.length,3)
  await click('.deskForm .primary')
  await p.waitForFunction(()=>document.querySelector('#prompt').value.includes('分支结论'))
  await click('[data-panel=issues]')
  await click('[data-desk="delegate:42"]')
  assert.equal(await p.inputValue('[name=mode]'),'layerfs')
  assert.equal(await p.locator('[data-more]').count(),0)
  await p.selectOption('[name=mode]','ask')
  assert.match(await p.inputValue('[name=task]'),/^只读分析/)
  assert.equal(await p.locator('#directoryMode option[value=ask]').count(),1)
  await p.selectOption('[name=mode]','layerfs')
  await click('.deskForm .primary')
  await p.waitForURL('**/#agent/s3')
  assert.equal(links.s3.issue,42)
  assert.match(sent[3].content,/^\/layerfs /)
  assert.doesNotMatch(sent[3].content,/提交关联的 PR/)
  await click('[data-desk=checkpoint]')
  await p.getByText('生成 LayerFS 试合并命令').click()
  await command.waitFor()
  assert.match(await command.inputValue(),/^python3 deploy\/layerfs_review.py p ef-b{32}@f{66}$/)
  await click('.quietDialog [aria-label=关闭]')
  if(provider!=='codex'){
    assert.deepEqual(errors,[])
    console.log('PASS',provider,'LayerFS parallel fork, continuation, review and delegation')
    return
  }
  await click('[data-panel=changes]')
  await click('[data-desk="relate:12"]')
  await click('.deskForm .primary')
  await click('[data-panel=issues]')
  await click('[data-desk="review:s3"]')
  await click('[data-desk=accept]')
  await p.locator('#projectPanel').getByText(/已验收/).waitFor()
  assert.equal(links.s3.change,12)
  assert.equal(links.s3.accepted,true)
  assert.equal(sent.length,4)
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
  console.log('PASS folder picker, pagination, search, retry, cancel, repository detection, CI, Quiet, LayerFS parallel fork, fork cutoff, reload, summary, isolated delegation, mobile')
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
