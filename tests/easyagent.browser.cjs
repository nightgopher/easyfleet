// Exercise unified routing without contacting the actual provider or monitor.
const {chromium}=require('playwright')
const path=require('node:path')
const assert=require('node:assert/strict')
;(async()=>{
 const browser=await chromium.launch({channel:'chrome'})
 try{
 const p=await browser.newPage({serviceWorkers:'block',viewport:{width:375,height:780}})
 p.setDefaultTimeout(5000)
 let prefs={notes:'',model:'',sources:[]},version='一'
 let releaseModels
 const modelsReady=new Promise(resolve=>{releaseModels=resolve})
 const actions=[],sessions=[]
 const errors=[],messages=[],agents=[],writes=[]
 p.on('pageerror',e=>errors.push(String(e)))
 await p.route('**/*',async route=>{
  const req=route.request(),url=new URL(req.url()),x=url.pathname
  if(url.host!=='example.test')return route.abort()
  if(!x.startsWith('/api/')&&!x.startsWith('/dispatch/'))return route.fulfill({path:path.join(__dirname,'../web',x==='/'?'index.html':x)})
  const body=req.postDataJSON(),now=new Date().toISOString()
  const runtime={workspace_id:'w',owner_id:'u',daemon_id:'d',status:'online',provider:'pi'}
  let value=({
   '/api/jobs':[{Thread:'old',ID:'j',Question:'old question',Answer:'archived answer',State:'done',Created:now}],
   '/api/status':{GeneratedAt:now,Devices:[{ID:'1',Name:'Device',Online:true,OS:'linux'}]},
   '/dispatch/me':{id:'u'},'/dispatch/workspaces':[{slug:'easyfleet',id:'w'}],
   '/dispatch/runtimes':[{...runtime,id:'pi',name:'Pi (Device)'},{...runtime,id:'product',profile_id:'p',name:'Fleet Product (Device)'},{...runtime,id:'ea',profile_id:'a',name:'EasyAgent · Mac (Device)'}],
   '/dispatch/routing':{hosts:{d:{os:'mac',bound:false}},terms:['macos']},
   '/dispatch/runtimes/ea/models':{status:'completed',models:[{id:'sample'}]},
   '/dispatch/agents':agents,'/dispatch/threads':{},'/dispatch/chat/sessions':sessions,'/dispatch/projects':{projects:['one','two'].map(id=>({id,title:id,workspace_id:'w',creator_id:'u',visibility:'private'}))},
   '/dispatch/projects/one/resources':{resources:[]},
   '/dispatch/runtimes/product/models':{status:'completed',models:[{id:'default-pm'}]},
   '/dispatch/chat/sessions/new/messages':messages.length===3?[{role:'assistant',content:'建议\n## 决策草稿\n保留草稿',created_at:now}]:[]
  })[x]||{}
  if(x==='/dispatch/runtimes/ea/models')await modelsReady
  if(x==='/dispatch/product'){
    if(body.save)prefs=body.save
    if(body.action)actions.push(body)
    value={product:body.project==='one'?{settings:prefs,docs:[{id:'decision',path:'Quiet/规则',writable:true,title:'项目决定',text:'第'+version+'版',revision:version}]}:{settings:{notes:'',model:'',sources:[]},docs:[]}}
  }
  if(body?.action==='browse')value={product:{rows:[{name:'选项',id:'folder',folder:true,items:['item'],count:1}],total:1}}
  if(body?.action==='preview')value={product:{docs:[{id:'item',title:'文档',text:'内容'}]}}
  if(body?.action==='targets')value={product:{targets:[{id:'decision',path:'Quiet/规则'}]}}
  if(body?.action==='prepare')value={product:{ticket:'nonce',path:'Quiet/规则',tail:'旧',markdown:body.decision}}
  if(body?.action==='commit')value={product:{written:true,path:'Quiet/规则'}}
  if(body&&x.startsWith('/api/'))writes.push(x)
  if(body&&x==='/dispatch/agents'){value={...body,id:'a'+agents.length,owner_id:'u',workspace_id:'w'};agents.push(value)}
  if(body&&x==='/dispatch/chat/sessions'){value={...body,id:'new',workspace_id:'w',status:'active'};sessions.unshift(value)}
  if(body&&x==='/dispatch/chat/sessions/new/messages'){messages.push(body);value={task_id:'task'}}
  await route.fulfill({json:value})
 })
 await p.goto('http://example.test/#chat/old')
 await p.waitForSelector('text=archived answer')
 assert.equal(await p.locator('textarea:visible').count(),0)
 await p.click('#view [data-new]')
 await p.click('#mobileSettings')
 assert.deepEqual((await p.locator('#runtime option').allTextContents()).sort(),['EasyAgent','Pi','产品 Agent · Pi'])
 await p.selectOption('#machine','d')
 await p.selectOption('#runtime','ea')
 assert.equal(await p.isDisabled('#model'),true)
 assert.deepEqual(await p.locator('#model option').allTextContents(),['正在读取模型…'])
 releaseModels()
 await p.selectOption('#model','sample')
 assert.equal(await p.locator('#model option').first().textContent(),'默认模型 · 1 个可选')
 await p.keyboard.press('Escape')
 await p.setViewportSize({width:1320,height:800});await p.fill('#prompt','check')
 await p.click('[data-prompt]')
 assert.match(await p.inputValue('#prompt'),/^check[\s\S]+Bield[\s\S]+Device/)
 assert.equal(messages.length,0)
 await p.fill('#prompt','only this')
 await p.click('#submitTask')
 await p.waitForURL('**/#agent/new')
 assert.equal(agents[0].runtime_id,'ea')
 assert.equal(agents[0].model,'sample')
 assert.deepEqual(messages,[{content:'only this',steer:false}])
 await p.goto('http://example.test/#agent')
 await p.fill('#prompt','跨设备切换能否保留草稿？')
 await p.click('#productDiscuss')
 assert.equal(await p.inputValue('#runtime'),'product')
 assert.equal(await p.inputValue('#prompt'),'跨设备切换能否保留草稿？')
 assert.equal(messages.length,1)
 await p.click('#submitTask')
 await p.waitForURL('**/#agent/new')
 assert.equal(agents[1].runtime_id,'product')
 assert.equal(messages[1].content,'跨设备切换能否保留草稿？')
 await p.setViewportSize({width:375,height:780})
 await p.goto('http://example.test/#roles/product-settings')
 await p.selectOption('#roleProject','one')
 await p.waitForSelector('.roleSource')
 assert.ok(await p.evaluate(()=>document.querySelector('#view').scrollWidth<=document.querySelector('#view').clientWidth+1))
 await p.selectOption('#roleProject','two')
 await p.waitForSelector('.roleSource',{state:'detached'})
 await p.selectOption('#roleProject','one')
 await p.check('.roleSource input')
 await p.selectOption('#roleModel','default-pm')
 await p.fill('#roleNotes','先核对来源')
 await p.click('#rolePick')
 await p.check('.quietRows input')
 await p.click('.quietDialog .primary')
 await p.waitForSelector('.roleSource:nth-child(2)')
 assert.equal(await p.inputValue('#roleNotes'),'先核对来源')
 await p.uncheck('.roleSource:nth-child(2) input')
 await p.click('[value=start]')
 await p.setViewportSize({width:1320,height:800})
 await p.waitForFunction(()=>document.querySelector('#model')?.value==='default-pm')
 version='二'
 await p.fill('#prompt','测试资料')
 await p.click('#submitTask')
 await p.waitForFunction(()=>location.hash==='#agent/new')
 assert.match(messages[2].content,/先核对来源[\s\S]*第二版/)
 assert.doesNotMatch(messages[2].content,/第一版/)
 await p.click('[data-decision]')
 await p.selectOption('.quietEdit select','decision')
 assert.equal(await p.inputValue('.quietEdit textarea'),'保留草稿')
 await p.click('.quietEdit button')
 await p.waitForSelector('.quietPreview .primary')
 assert.equal(actions.at(-1).action,'prepare')
 await p.click('.quietPreview .primary')
 await p.waitForSelector('text=已写入并核对')
 assert.equal(actions.at(-1).ticket,'nonce')
 assert.deepEqual(writes,[])
 assert.deepEqual(errors,[])
 console.log('PASS: archive, separate Pi and EasyAgent, mobile dispatch, editable telemetry')
 }finally{await browser.close()}
})()
