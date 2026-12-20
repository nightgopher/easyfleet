// Project lifecycle with synthetic workspaces. No external requests.
const {chromium}=require('playwright')
const assert=require('node:assert/strict')
const path=require('node:path')
;(async()=>{
 const browser=await chromium.launch({channel:'chrome',args:['--disable-gpu','--renderer-process-limit=2']})
 try{
  const p=await browser.newPage({serviceWorkers:'block',viewport:{width:1280,height:800}})
  p.setDefaultTimeout(25000)
  const owner={workspace_id:'w',owner_id:'u'}
  const rt={...owner,id:'r',provider:'codex',name:'Codex (Mac)',daemon_id:'mac',status:'online'}
  const agent={...owner,id:'ag',permission_mode:'private',runtime_id:'r',model:'sample'}
  const mine={id:'p',workspace_id:'w',creator_id:'u',title:'旧标题',visibility:'private'}
  const projects=[mine,{...mine,id:'shared',creator_id:'other',title:'他人的私有项目'},{...mine,id:'team',visibility:'workspace',title:'工作区项目'}]
  const sessions=Array.from({length:6},(_,i)=>({id:'s'+i,project_id:'p',workspace_id:'w',creator_id:'u',status:'active',agent_id:'ag',title:'测试对话'+i,created_at:'2026-01-0'+(i+1)}))
  const dirs=[{id:'link',project_id:'p',resource_type:'local_directory',resource_ref:{daemon_id:'offline',local_path:'/test/旧项目'}}]
  const writes=[],errors=[]
  let reject=0,failList=false
  p.on('pageerror',e=>errors.push(e.message))
  await p.route('**/*',async route=>{
   const req=route.request(),url=new URL(req.url()),x=url.pathname
   if(url.host!=='example.test')return route.abort()
   if(!x.startsWith('/api/')&&!x.startsWith('/dispatch/'))return route.fulfill({path:path.join(__dirname,'../web',x==='/'?'index.html':x)})
   const body=req.postDataJSON()
   if(x==='/dispatch/projects'&&!body&&failList)return route.fulfill({status:502,json:{}})
   let value=({'/api/status':{Devices:[]},'/api/jobs':[], '/dispatch/me':{id:'u'},'/dispatch/workspaces':[{slug:'easyfleet',id:'w'}],
    '/dispatch/runtimes':[rt],'/dispatch/agents':[agent],'/dispatch/chat/sessions':sessions,
    '/dispatch/projects':{projects:projects.filter(v=>!v.archived_at||url.searchParams.get('include_archived')==='true')},
    '/dispatch/chat/pending-tasks':{tasks:[]},'/dispatch/threads':{}})[x]||{}
   if(x.endsWith('/resources'))value={resources:x.endsWith('/p/resources')?dirs:[]}
   if(x.endsWith('/messages'))value=[{role:'user',content:'原有内容',created_at:'2026-01-01'}]
   if(x.endsWith('/models'))value={status:'completed',models:[{id:'sample'}]}
   if(x==='/dispatch/projects'&&body){
    value={...mine,id:'created',title:body.title}
    projects.push(value)
   }
   if(x==='/dispatch/project-action'){
    writes.push(body)
    if(reject)return route.fulfill({status:reject,json:{}})
    assert.equal(body.project,mine.id)
    assert.equal(body.expected,mine.title)
    if(body.action==='detach'){
     assert.equal(body.path,dirs[0].resource_ref.local_path)
     assert.equal(body.resource,'link')
     dirs.pop()
     return route.fulfill({status:204})
    }
    if(body.action==='rename')mine.title=body.title
    if(body.action==='archive')mine.archived_at='2026-01-01'
    if(body.action==='restore')mine.archived_at=null
    value=mine
   }
   await route.fulfill({json:value})
  })
  const card='[data-project-card=p]',dialog='.projectChange[open]',ok=dialog+' .primary'
  const act=op=>p.click(card+' [data-project-action='+op+']')
  const fits=()=>p.evaluate(()=>[document.body,...document.querySelectorAll('#projectList,.projectActions,.projectChange[open],.projectHeader')].every(el=>el.scrollWidth<=el.clientWidth+1))
  await p.goto('http://example.test/#projects')
  await p.waitForSelector(card)
  assert.equal(await p.locator('[data-project-action=archive]').count(),1)
  assert.equal(await p.locator('.projectChat:visible').count(),4)
  assert.equal(await p.locator('.projectChat').first().innerText(),'测试对话5')
  await p.click(card+' summary')
  assert.equal(await p.locator('.projectChat:visible').count(),6)
  await p.fill('#projectForm [name=title]','未提交的草稿')
  await act('archive')
  await p.click(dialog+' [type=button]')
  assert.equal(writes.length,0)
  await act('rename')
  await p.fill(dialog+' input','   ')
  assert(await p.isDisabled(ok))
  await p.fill(dialog+' input','新版 <示例>')
  failList=true
  await p.click(ok)
  await p.waitForSelector('#recent [data-fold=p]:has-text("新版")')
  await p.waitForSelector('text=项目列表加载失败，请刷新')
  failList=false
  await p.click('#syncProjects')
  await p.waitForSelector('text=项目列表加载失败，请刷新',{state:'detached'})
  assert.equal(await p.inputValue('#projectForm [name=title]'),'未提交的草稿')
  await p.click('[data-copies=p]')
  await p.click('[data-detach]')
  assert.match(await p.innerText(dialog),/旧项目/)
  await p.click(ok)
  await p.waitForSelector('#boundCopies:has-text("还没有")')
  await p.click('.copies .sheetTop button')
  await p.waitForSelector('[data-proj=p]:has-text("暂未关联")')
  await p.setViewportSize({width:375,height:800})
  assert(await fits())
  await act('archive')
  assert(await fits())
  for(const [code,message] of [[412,'排队'],[423,'模型授权'],[409,'刷新']]){
   reject=code
   await p.click(ok)
   await p.waitForSelector(dialog+' [role=status]:has-text("'+message+'")')
   assert(await p.isVisible(card))
  }
  reject=0
  await p.click(ok)
  await p.waitForSelector(card,{state:'detached'})
  assert.equal(await p.locator('#recent [data-fold=p]').count(),0)
  await p.click('.projectHeader [data-go="projects/archived"]')
  await p.waitForSelector(card+' [data-project-action=restore]')
  assert(!await p.isVisible('#projectForm'))
  assert.equal(await p.locator(card+' [data-startproject]').count(),0)
  await p.reload()
  await p.click(card+' .projectChat:first-of-type')
  await p.waitForSelector('#messages .bubble')
  assert.match(await p.innerText('#messages'),/原有内容/)
  assert(await p.isDisabled('#submitTask'))
  assert.match(await p.innerText('#feedback'),/归档/)
  await p.goto('http://example.test/#projects/archived')
  await act('restore')
  await p.click(ok)
  await p.waitForSelector('#projectList:has-text("暂无已归档")')
  await p.click('.projectHeader [data-go=projects]')
  await p.waitForSelector(card)
  await p.setViewportSize({width:1280,height:800})
  await p.waitForSelector('#recent [data-fold=p]')
  await p.fill('#projectForm [name=title]','新增')
  await p.click('#projectForm .primary')
  await p.waitForSelector('#recent [data-fold=created]')
  assert.equal(writes.length,7)
  assert.deepEqual(errors,[])
  console.log('PASS project lifecycle, ownership, drafts, offline detach, archive conflicts, mobile, history and restore')
 } finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
