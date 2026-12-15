// Exercise unified routing without contacting the actual provider or monitor.
const {chromium}=require('playwright')
const path=require('node:path')
const assert=require('node:assert/strict')
;(async()=>{
 const browser=await chromium.launch({channel:'chrome'})
 try{
 const p=await browser.newPage({serviceWorkers:'block',viewport:{width:375,height:780}})
 p.setDefaultTimeout(5000)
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
   '/dispatch/runtimes':[{...runtime,id:'pi',name:'Pi (Device)'},{...runtime,id:'ea',profile_id:'a',name:'EasyAgent · Mac (Device)'}],
   '/dispatch/routing':{hosts:{d:{os:'mac',bound:false}},terms:['macos']},
   '/dispatch/runtimes/ea/models':{status:'completed',models:[{id:'sample'}]},
   '/dispatch/agents':agents,'/dispatch/chat/sessions':[],'/dispatch/projects':{projects:[]},
   '/dispatch/chat/sessions/new/messages':[]
  })[x]||{}
  if(body&&x.startsWith('/api/'))writes.push(x)
  if(body&&x==='/dispatch/agents'){value={...body,id:'a',owner_id:'u',workspace_id:'w'};agents.push(value)}
  if(body&&x==='/dispatch/chat/sessions')value={...body,id:'new',workspace_id:'w',status:'active'}
  if(body&&x==='/dispatch/chat/sessions/new/messages'){messages.push(body);value={task_id:'task'}}
  await route.fulfill({json:value})
 })
 await p.goto('http://example.test/#chat/old')
 await p.waitForSelector('text=archived answer')
 assert.equal(await p.locator('textarea:visible').count(),0)
 await p.click('#view [data-new]')
 await p.click('#mobileSettings')
 assert.deepEqual((await p.locator('#runtime option').allTextContents()).sort(),['EasyAgent','Pi'])
 await p.selectOption('#machine','d')
 await p.selectOption('#runtime','ea')
 await p.selectOption('#model','sample')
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
 assert.deepEqual(writes,[])
 assert.deepEqual(errors,[])
 console.log('PASS: archive, separate Pi and EasyAgent, mobile dispatch, editable telemetry')
 }finally{await browser.close()}
})()
