// All traffic stays in the browser. Model the gateway's persisted per-turn field.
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
  const messages=[],writes=[],errors=[]
  const add=(role,content)=>messages.push({role,content,created_at:new Date(1700000000000+1000*messages.length).toISOString()})
  add('user','这个项目能做什么？')
  add('assistant','用 GMR 生成演示视频。')
  p.on('pageerror',e=>errors.push(e.message))
  await p.route('**/*',async route=>{
   const req=route.request(),url=new URL(req.url()),x=url.pathname
   if(url.host!=='example.test')return route.abort()
   if(!x.startsWith('/api/')&&!x.startsWith('/dispatch/'))return route.fulfill({path:path.join(__dirname,'../web',x==='/'?'index.html':x)})
   const body=req.postDataJSON()
   let value=({'/api/status':{Devices:[]},'/api/jobs':[], '/dispatch/me':{id:'u'},
    '/dispatch/workspaces':[{slug:'easyfleet',id:'w'}],'/dispatch/runtimes':[runtime],'/dispatch/agents':[agent],
    '/dispatch/chat/sessions':[chat],'/dispatch/projects':{projects:[]},'/dispatch/threads':{},
    '/dispatch/routing':{hosts:{mac:{bound:false}},serverContext:true,turnEffort:true,terms:[]},
    '/dispatch/chat/pending-tasks':{tasks:[]}
   })[x]||{}
   if(x.endsWith('/models'))value={status:'completed',models:[{id:'glm',thinking:{supported_levels:[{value:'low'},{value:'high'}]}}]}
   if(body&&/^\/dispatch\/(agents|chat\/sessions|threads)\b/.test(x))writes.push({x,...body})
   if(x==='/dispatch/chat/sessions/original/messages'){
    if(body){
     const choice=body.fleet_effort
     add('user',body.content+'\n\n---\n【EasyFleet 设备与服务位置 · Quiet】\n当前执行设备 Mac'+
       (choice?'\nEasyFleet-Thinking-Level'+(choice.once?'-Once':'')+': '+choice.level:''))
     add('assistant','已回答')
     value={task_id:'task'}
    }else value=messages
   }
   await route.fulfill({json:value})
  })
  const ready=async n=>{
   await p.waitForFunction(n=>document.querySelectorAll('#messages article').length===n&&document.querySelector('#switchEffort:enabled'),n)
   assert.equal(p.url(),'http://example.test/#agent/original')
  }
  async function choose(level,text){
   await p.click('#switchEffort')
   await p.waitForSelector('[data-effort]:enabled')
   await p.selectOption('[data-effort]',level)
   await p.fill('#nextTask',text)
  }
  await p.goto('http://example.test/#agent/original')
  await ready(2)
  await choose('high','那它有什么实际用途？')
  assert.match(await p.innerText('#handoffInfo'),/沿用当前对话/)
  assert.equal(await p.isVisible('#brief'),false)
  await p.click('#transferSend')
  await ready(4)
  assert.deepEqual(writes,[{x:'/dispatch/chat/sessions/original/messages',steer:false,content:'那它有什么实际用途？',fleet_effort:{runtime:'r',model:'glm',level:'high',once:false}}])
  await p.reload()
  await ready(4)
  assert.equal(await p.innerText('#switchEffort'),'高')
  assert.match(await p.locator('#messages .by').first().innerText(),/强度 低/)
  assert.match(await p.locator('#messages .by').last().innerText(),/强度 高/)
  await p.fill('#prompt','继续')
  await p.click('#submitTask')
  await ready(6)
  assert.equal(writes[1].fleet_effort.level,'high')
  await p.click('#delegate')
  await p.click('[data-pick="0"]')
  await p.waitForSelector('[data-effort]:enabled')
  await p.selectOption('[data-effort]','low')
  await p.fill('#nextTask','只改一次')
  await p.click('#transferSend')
  await ready(8)
  assert.equal(writes[2].fleet_effort.once,true)
  assert.equal(await p.innerText('#switchEffort'),'高')
  await choose('low','切回')
  await p.click('#transferSend')
  await ready(10)
  assert.equal(await p.innerText('#switchEffort'),'低')
  assert.equal(writes[3].fleet_effort,undefined)
  await p.goto('http://example.test/#agent')
  await p.selectOption('#machine','mac')
  await p.click('#modelOptions')
  await p.selectOption('#effort','high')
  await p.fill('#prompt','继续原临时对话')
  await p.click('#submitTask')
  await ready(12)
  assert.equal(writes[4].fleet_effort.level,'high')
  runtime.metadata.capabilities=[]
  await p.reload()
  await ready(12)
  await choose('low','保留草稿')
  assert.match(await p.innerText('#handoffInfo'),/升级/)
  assert(await p.isDisabled('#transferSend'))
  await p.click('#dismiss')
  await p.waitForFunction(()=>document.querySelector('#prompt').value==='保留草稿')
  assert.equal(writes.length,5)
  assert(writes.every(v=>v.x==='/dispatch/chat/sessions/original/messages'))
  assert.deepEqual(errors,[])
  console.log('PASS: same ZCode session through level changes, reload, follow-up, one-off and temporary reuse, legacy guard')
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
