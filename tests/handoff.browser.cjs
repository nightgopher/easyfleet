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
 let folderCalls=0
 let review=false,restricted=false,fail=false,dirty=false,wrong=false,revision='1234567890',extra=false
 p.on('pageerror',e=>errors.push(String(e)))
 await p.route('**/*',async route=>{
  const req=route.request(),url=new URL(req.url()),x=url.pathname
  if(url.hostname!=='preview.test')return route.abort()
  if(!x.startsWith('/dispatch/')&&!x.startsWith('/api/'))return route.fulfill({path:path.join(__dirname,'../web',x==='/'?'index.html':x)})
  const body=req.postDataJSON()
  let value=({'/api/status':{Devices:[]},'/api/jobs':[], '/dispatch/me':{id:'u'},'/dispatch/workspaces':[{slug:'easyfleet',id:'w'}],'/dispatch/runtimes':rs,'/dispatch/agents':agents,'/dispatch/chat/sessions':chats,'/dispatch/projects':{projects:[{title:'测试工程',visibility:'private',workspace_id:'w',id:'pr'}]},'/dispatch/projects/pr/resources':{resources:rs.slice(0,restricted?(extra?2:1):3).map(r=>({resource_type:'local_directory',resource_ref:{daemon_id:r.daemon_id,local_path:'/home/'+r.daemon_id+'/Projects/test'}}))},'/dispatch/routing':{infrastructure:{daemon:'Mini',gateway:'https://magpie.hwj123hwj.asia/v1',boundGateway:'https://magpie.hwj123hwj.asia:17443/v1',name:'Mini',services:['Magpie','Multica'],models:'http://127.0.0.1:13425/v1/models',scheduler:'http://127.0.0.1:17880'},hosts:{Mini:{os:'linux',bound:false},Mac:{os:'mac',bound:false},Alice:{os:'mac',bound:true}},terms:[]},'/dispatch/threads':links})[x]||{}
  if(x==='/dispatch/folders'){
   folderCalls++
   const mac=body.daemon==='Mac'
   value=body.parts.length?{path:'/home/'+body.daemon+'/'+body.parts.join('/'),parts:body.parts,names:[],git:{kind:'git',head:mac?revision:'1234567890',repo:wrong&&mac?'other':'test',branch:'main',dirty:dirty==='source'?!mac:mac&&dirty}}:{names:['Projects'],parts:[],root:'可访问的位置',virtual:true}
   if(review&&value.git){
    value.git.handoff=true
    if(body.op==='handoff')value.git.review={trees:[{name:'showcase',head:'1234567890'}],tools:['node'],missing:[],writable:true,remote:'1234567890'}
    if(body.op==='fast-forward'){assert.equal(body.next,'1234567890');revision=body.next;value.status='synced'}
   }
  }
  if(x.endsWith('/pr/resources')&&body){
   assert.deepEqual(body.resource_ref,{daemon_id:'Mac',local_path:'/home/Mac/Projects/test',execution_mode:'in_place'})
   extra=true;value={id:'link'}
  }
  if(x.endsWith('/models'))value={status:'completed',models:[{id:'example'},{id:'fast',thinking:{supported_levels:[{value:'high'}]}}]}
  if(x==='/dispatch/agents'&&body){
   assert.equal(body.permission_mode,'private')
   value={...body,workspace_id:'w',owner_id:'u',id:'preset'+agents.length}
   agents.push(value)
  }
  if(x==='/dispatch/chat/sessions'&&body){
   if(body.title==='独立检查')assert.equal(body.project_id,undefined);else assert.equal(body.project_id,'pr')
   value={...chats[0],project_id:null,...body,id:data[body.agent_id]?'new'+chats.length:body.agent_id}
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
 assert.match(sent[0].content,/当前执行设备 Mac.*测试工程/)
 assert.doesNotMatch(sent[0].content,/127\.0\.0/)
 assert.ok(sent[0].content.includes('https://magpie.hwj123hwj.asia/v1'))
 assert.doesNotMatch(sent[0].content,/17443/)
 assert.equal(sent[0].k,'ag1');assert.match(sent[0].content,/交接背景/)
 await p.reload();await wait(3);assert.equal(await p.inputValue('#machine'),'Mac')
 assert.equal(await p.locator('#recent .thread').count(),1)
 await click('#delegate');await click('[data-pick="0"]');await click('[data-pick="2"]')
 assert.equal(await p.isVisible('#include'),false)
 await p.fill('#nextTask','只读对比');await click('#transferSend');await wait(5)
 assert.match(sent.find(t=>t.k==='a').content,/127\.0\.0\.1:13425/)
 assert.match(sent.find(t=>t.k==='ag2').content,/当前执行设备 Alice[\s\S]*Magpie.*部署在 Mini/)
 assert.doesNotMatch(sent.find(t=>t.k==='ag2').content,/127\.0\.0/)
 const alicePayload=sent.find(t=>t.k==='ag2').content
 assert.ok(alicePayload.includes('https://magpie.hwj123hwj.asia:17443/v1'))
 assert.match(alicePayload,/fleet-magpie models[\s\S]*embeddings[\s\S]*MAGPIE_API_KEY/)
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
 await p.setViewportSize({width:1370,height:820})
 assert.match(await p.innerText('#runContext'),/测试工程.*?Mini.*?example.*?test/s)
 await click('#side');assert.equal(await p.isVisible('#rail'),false);await click('#side')
 await click('[data-fold="pr"]');assert.equal(await p.isVisible('#recent .thread'),false)
 await click('[data-fold="pr"]')
 // Neither a different owner's preset nor an archived preset may be reused.
 agents.push({...agents[0],id:'other',owner_id:'other',model:'fast',thinking_level:'high'},
   {...agents[0],id:'old',archived_at:'yesterday',model:'fast',thinking_level:'high'})
 await click('#switchModel')
 assert.equal(await p.inputValue('#nextTask'),'先不发')
 assert.equal(await p.locator('[data-pick]').count(),0)
 assert.equal(await p.locator('[data-tool]').count(),0)
 await p.selectOption('[data-model="0"]','fast');await p.selectOption('[data-effort="0"]','high')
 await p.fill('#nextTask','换模型');await click('#transferSend');await wait(7)
 assert.equal(agents.length,6);assert.equal(agents.at(-1).thinking_level,'high')
 assert.equal(await p.innerText('#switchModel'),'fast')
 assert.equal(await p.locator('#recent .thread').count(),1)
 await p.reload();await wait(7);assert(await p.isEnabled('#switchEffort'))
 await click('#switchEffort')
 await p.waitForSelector('[data-effort="0"]:enabled')
 assert.equal(await p.inputValue('[data-effort="0"]'),'high')
 await p.selectOption('[data-model="0"]','example')
 await p.fill('#nextTask','恢复');await click('#transferSend');await wait(8)
 assert.equal(sent.at(-1).k,'a');assert.equal(chats.length,4)
 chats.push({...chats[0],id:'temp',title:'测试记录',project_id:null})
 data.temp=[]
 await p.reload();await wait(8)
 assert.equal(await p.locator('#recent .thread').count(),2)
 assert.equal(await p.getAttribute('#recent [data-fold=""]','aria-expanded'),'false')
 assert.equal(await p.locator('#recent .fleetGroup .branch').count(),0)
 await click('#recent [data-fold=""]')
 assert.match(await p.innerText('#recent'),/临时工作区.*?测试记录/s)
 await click('[data-startproject="pr"][data-starton="0"]')
 assert.equal(await p.inputValue('#project'),'pr');assert.equal(await p.inputValue('#machine'),'Mini')
 await click('#modelOptions');await p.selectOption('#model','fast');await p.selectOption('#effort','high')
 await p.fill('#prompt','独立会话');await click('#submitTask');await wait(1)
 assert.equal(agents.length,6);assert.equal(chats.length,6)
 assert.equal(chats.at(-1).agent_id,'preset5')
 assert.equal(await p.locator('#recent .thread').count(),3)
 await click('[data-startproject="pr"][data-starton="0"]')
 await p.selectOption('#machine','Mac')
 await p.fill('#prompt','保留这段草稿')
 await p.waitForSelector('#feedback button')
 assert(await p.isDisabled('#submitTask'))
 await click('#feedback button:has-text("关联 Mac 目录")')
 await click('[data-browse="0"]')
 await click('#browseDialog [data-open="0"]')
 await click('#browseDialog [data-use]')
 await p.waitForSelector('#candidate button')
 await click('.copies .sheetTop button')
 await click('#feedback button:has-text("切到 Mini")')
 assert.equal(await p.inputValue('#machine'),'Mini')
 assert.equal(await p.inputValue('#prompt'),'保留这段草稿')
 await p.selectOption('#machine','Mac')
 await click('#feedback button:has-text("使用临时工作区")')
 assert.equal(await p.inputValue('#project'),'')
 assert.equal(await p.inputValue('#prompt'),'保留这段草稿')
 await click('[data-go="projects"]');await click('[data-copies]')
 wrong=true
 await click('[data-match="0"]')
 await p.waitForFunction(()=>document.querySelector('.copies [role=status]').textContent.includes('仓库不同'))
 assert.equal(await p.locator('#candidate button').count(),0)
 wrong=false
 await click('[data-match="0"]');await click('#candidate button')
 await p.waitForFunction(()=>document.querySelectorAll('#boundCopies .copyLine').length===2)
 assert(extra)
 await click('.copies .sheetTop button');await click('#recent [data-session="a"]');await wait(8)
 dirty=true
 await click('#changeTarget');await click('[data-pick="1"]');await p.fill('#nextTask','检查版本')
 await p.waitForSelector('#acceptVersion')
 assert(await p.isDisabled('#transferSend'))
 await p.check('#acceptVersion')
 revision='2234567890'
 const before=sent.length
 await click('#transferSend')
 await p.waitForFunction(()=>document.querySelector('#handoffError').textContent.includes('版本已变化'))
 assert.equal(sent.length,before)
 await click('#dismiss')
 console.log('PASS: wrong origin blocked, project attachment, dirty checkout acknowledgement, version race')
 await p.setViewportSize({width:1370,height:820})
 await p.fill('#prompt','项目私有草稿')
 await click('[data-infra]')
 await p.waitForFunction(()=>document.querySelector('#heading').textContent.includes('独立任务')&&document.querySelector('#machine:disabled'))
 assert.equal(await p.inputValue('#project'),'')
 assert.equal(await p.inputValue('#machine'),'Mini')
 assert.equal(await p.inputValue('#prompt'),'')
 await p.fill('#prompt','独立检查')
 await click('#submitTask');await wait(1)
 assert.equal(sent.length,before+1)
 assert.match(sent.at(-1).content,/独立检查[\s\S]*临时工作区[\s\S]*Magpie.*部署在 Mini/)
 assert.doesNotMatch(sent.at(-1).content,/项目私有草稿|测试工程|交接背景/)
 assert.equal(await p.innerText('#messages .bubble'),'独立检查')
 await p.goto('http://preview.test/#agent/a');await wait(8)
 assert.equal(await p.inputValue('#prompt'),'项目私有草稿')
 await p.goto('http://preview.test/#agent')
 await p.fill('#prompt','查询 Magpie 服务状态')
 await click('#submitTask')
 await p.waitForSelector('#recommendation b')
 assert.match(await p.innerText('#recommendation'),/推荐 Mini.*Quiet/)
 assert.equal(sent.length,before+1)
 review=true;revision='2234567890';dirty=false
 await p.goto('http://preview.test/#agent/a');await wait(8)
 await p.fill('#prompt','')
 await click('#changeTarget');await click('[data-pick="1"]')
 assert(await p.isDisabled('#transferSend'))
 await click('[data-sync]')
 await p.waitForFunction(()=>document.querySelector('#versionCheck')?.innerText.includes('与远程一致')&&!document.querySelector('#transferSend').disabled)
 assert.match(await p.innerText('#transferSend'),/只读交接到/)
 assert.match(await p.innerText('#versionCheck'),/与远程一致.*node/)
 assert.equal(await p.isDisabled('#transferSend'),false)
 await click('#dismiss')
 review=false;revision='1234567890';dirty='source'
 await p.setViewportSize({width:1320,height:815})
 await p.goto('http://preview.test/#agent/a');await wait(8)
 await p.fill('#prompt','')
 await click('#changeTarget');await click('[data-pick="1"]')
 await p.waitForSelector('#acceptVersion')
 assert.match(await p.innerText('#versionConsent'),/Mini 有未提交改动/)
 for(const [width,height] of [[1320,815],[375,690]]){
   await p.setViewportSize({width,height})
   for(const sel of ['#acceptVersion','#nextTask','#transferSend']){
     assert(await p.locator(sel).evaluate(el=>{
       const r=el.getBoundingClientRect()
       return document.elementFromPoint(r.x+r.width/2,r.y+r.height/2)===el
     }),sel)
   }
 }
 await p.check('#acceptVersion')
 assert(await p.isDisabled('#transferSend'))
 assert.match(await p.innerText('#handoffHint'),/填写/)
 await p.fill('#nextTask','继续在 Mac 检查');await click('#transferSend')
 await p.waitForSelector('#transferSend',{state:'detached'})
 assert.equal(sent.length,before+2)
 assert.match(sent.at(-1).content,/继续在 Mac 检查/)
 assert.equal(links.a.default,sent.at(-1).k)
 const macSession=links.a.default
 rs.push({...rs[1],id:'pi-mac',provider:'pi',name:'Pi (Mac)'},{...rs[1],id:'off',status:'offline',provider:'claude',name:'Claude (Mac)'})
 await p.setViewportSize({width:1280,height:850})
 await p.reload()
 await p.waitForSelector('#runtime:enabled')
 await p.waitForFunction(()=>document.querySelector('#runtime')?.value==='1')
 assert.deepEqual(await p.locator('#runtime option').allTextContents(),['Codex','Pi'])
 const checks=folderCalls
 await p.fill('#prompt','原草稿')
 await p.selectOption('#runtime','pi-mac')
 assert.equal(await p.inputValue('#nextTask'),'原草稿')
 assert.equal(await p.locator('[data-pick]').count(),0)
 assert.equal(await p.isVisible('#brief'),false)
 await click('#dismiss')
 await p.waitForSelector('#nextTask',{state:'detached'})
 assert.equal(await p.inputValue('#runtime'),'1')
 assert.equal(await p.inputValue('#prompt'),'原草稿')
 await p.selectOption('#runtime','pi-mac')
 await click('#transferSend')
 await p.waitForFunction(()=>document.querySelector('#runtime:enabled')?.value==='pi-mac')
 assert.equal(agents.at(-1).runtime_id,'pi-mac')
 assert.equal(chats.at(-1).project_id,'pr')
 assert.match(sent.at(-1).content,/原草稿/)
 assert.doesNotMatch(sent.at(-1).content,/交接背景/)
 await p.setViewportSize({width:375,height:780})
 await click('#mobileSettings')
 await p.selectOption('#runtime','1')
 await p.fill('#nextTask','回到 Codex')
 await click('#transferSend')
 await p.waitForFunction(()=>document.querySelector('#runtime:enabled')?.value==='1')
 assert.equal(sent.at(-1).k,macSession)
 assert.equal(folderCalls,checks)
 console.log('PASS same-device agent switch and resume without Git checks')
 assert.deepEqual(errors,[])
 console.log('PASS: project tree, temporary workspace, rail, switch model and effort, return, private reuse, independent history')
 console.log('PASS: handoff, filter, restore, parallel delegation, resume, failure fallback, project lock, mobile draft')
 }finally{await browser.close()}
})()
