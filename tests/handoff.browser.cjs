// Standalone: NODE_PATH=<playwright installation> node tests/handoff.browser.cjs
// Static files and fake dispatch only. No request leaves the browser.
const {chromium}=require('playwright')
const assert=require('node:assert/strict')
const path=require('node:path')
;(async()=>{
 const browser=await chromium.launch({channel:'chrome'})
 try{
 const p=await browser.newPage({serviceWorkers:'block',viewport:{width:1370,height:820}})
 p.setDefaultTimeout(3200)
 const errors=[],sent=[],links={},data={a:[{role:'user',content:'验证开发环境',created_at:'2026-12-01T00:00:00Z'},{role:'assistant',content:'检查完成。\n/Users/hidden/private\n密码 abc',created_at:'2026-12-01T00:00:01Z'}]}
 const rs=['Mini','Mac','Alice'].map((name,i)=>({id:String(i),daemon_id:name,workspace_id:'w',owner_id:'u',status:'online',name:'Codex ('+name+')',provider:'codex'}))
 const agents=rs.map(r=>({id:'ag'+r.id,model:'example',workspace_id:'w',runtime_id:r.id,permission_mode:'private',owner_id:'u'}))
 const chats=[{id:'a',agent_id:'ag0',workspace_id:'w',creator_id:'u',title:'跨设备验收',status:'active',project_id:'pr'}]
 let restricted=false,fail=false
 p.on('pageerror',e=>errors.push(String(e)))
 await p.route('**/*',async route=>{
  const req=route.request(),url=new URL(req.url()),x=url.pathname
  if(url.hostname!=='preview.test')return route.abort()
  if(!x.startsWith('/dispatch/')&&!x.startsWith('/api/'))return route.fulfill({path:path.join(__dirname,'../web',x==='/'?'index.html':x)})
  const body=req.postDataJSON()
  let value=({'/api/status':{Devices:[]},'/api/jobs':[], '/dispatch/me':{id:'u'},'/dispatch/workspaces':[{slug:'easyfleet',id:'w'}],'/dispatch/runtimes':rs,'/dispatch/agents':agents,'/dispatch/chat/sessions':chats,'/dispatch/projects':{projects:[{title:'测试工程',workspace_id:'w',id:'pr'}]},'/dispatch/projects/pr/resources':{resources:rs.slice(0,restricted?1:3).map(r=>({resource_type:'local_directory',resource_ref:{daemon_id:r.daemon_id,local_path:'/test'}}))},'/dispatch/routing':{hosts:{Mini:{os:'linux',bound:false},Mac:{os:'mac',bound:false},Alice:{os:'mac',bound:true}},terms:[]},'/dispatch/threads':links})[x]||{}
  if(x==='/dispatch/chat/sessions'&&body){
   assert.equal(body.project_id,'pr')
   value={...chats[0],...body,id:body.agent_id}
   chats.push(value);data[value.id]=[]
  }
  if(x==='/dispatch/threads'&&body)links.a={...body,members:[...new Set([...(links.a?.members||['a']),...body.members])]}
  if(x.endsWith('/messages')){
   const k=x.split('/')[4]
   if(body){
    if(fail)return route.fulfill({status:502,json:{}})
    sent.push({k,...body});data[k].push({role:'user',content:body.content,created_at:new Date().toISOString()})
    value={task_id:'test'}
   }else value=data[k]
  }
  await route.fulfill({json:value})
 })
 const click=s=>p.click(s),wait=async n=>p.waitForFunction(n=>document.querySelectorAll('#messages article').length===n&&!document.querySelector('#changeTarget')?.disabled,n)
 await p.goto('http://preview.test/#agent/a')
 await wait(2)
 await click('#changeTarget');await click('[data-pick="1"]')
 assert.match(await p.inputValue('#note'),/检查完成/)
 assert.doesNotMatch(await p.inputValue('#note'),/hidden|密码/)
 await p.fill('#nextTask','检查 Mac');await click("#brief summary");await p.check('#include')
 if(process.env.SHOT)await p.screenshot({path:'/tmp/ef-shot.png'})
 await click('#transferSend');await wait(3)
 assert.equal(sent[0].k,'ag1');assert.match(sent[0].content,/交接背景/)
 await p.reload();await wait(3);assert.equal(await p.inputValue('#machine'),'Mac')
 assert.equal(await p.locator('#recent .thread').count(),1)
 await click('#delegate');await click('[data-pick="0"]');await click('[data-pick="2"]')
 assert.equal(await p.isVisible('#include'),false)
 await p.fill('#nextTask','只读对比');await click('#transferSend');await wait(5)
 assert.deepEqual(sent.slice(1).map(x=>x.k).sort(),['a','ag2']);assert.equal(await p.inputValue('#machine'),'Mac')
 await click('#changeTarget');await click('[data-pick="0"]');await p.fill('#nextTask','回到原会话');await click('#transferSend');await wait(6)
 assert.equal(chats.length,3);assert.equal(sent[3].k,'a')
 fail=true
 await click('#changeTarget');await click('[data-pick="1"]')
 await p.fill('#nextTask','断线保留');await click('#transferSend')
 await p.waitForFunction(()=>!document.querySelector('.transfer')&&document.querySelector('#prompt').value==='断线保留')
 assert.equal(links.a.default,'a')
 assert.equal(await p.inputValue('#machine'),'Mini')
 fail=false
 restricted=true
 await p.reload();await wait(6)
 await p.setViewportSize({width:375,height:780})
 await click('#mobileSettings');await click('#changeTarget')
 assert(await p.isDisabled('[data-pick="1"]'))
 await p.fill('#nextTask','先不发');await click('#dismiss')
 await p.waitForFunction(()=>document.querySelector("#prompt").value==="先不发")
 assert.equal(await p.inputValue('#prompt'),'先不发')
 assert.equal(await p.evaluate(()=>document.body.scrollWidth),375)
 assert.deepEqual(errors,[])
 console.log('PASS: handoff, filter, restore, parallel delegation, resume, failure fallback, project lock, mobile draft')
 }finally{await browser.close()}
})()
