// Standalone: NODE_PATH=<playwright installation> node tests/handoff.browser.cjs
// Static files and fake dispatch only. No request leaves the browser.
const {chromium}=require('playwright')
const assert=require('node:assert/strict')
const path=require('node:path')
;(async()=>{
 const browser=await chromium.launch({channel:'chrome'})
 try{
 const p=await browser.newPage({serviceWorkers:'block',viewport:{width:1370,height:820}})
 p.setDefaultTimeout(6500)
 const errors=[],sent=[],links={},data={a:[{role:'user',content:'验证开发环境',created_at:'2026-12-01T00:00:00Z'},{role:'assistant',content:'检查完成。\n/Users/hidden/private\n密码 abc',created_at:'2026-12-01T00:00:01Z'}]}
 const rs=['Mini','Mac','Alice'].map((name,i)=>({id:String(i),daemon_id:name,workspace_id:'w',owner_id:'u',status:'online',name:'Codex ('+name+')',provider:'codex'}))
 const agents=rs.map(r=>({id:'ag'+r.id,model:'example',workspace_id:'w',runtime_id:r.id,permission_mode:'private',owner_id:'u'}))
 const chats=[{id:'a',agent_id:'ag0',workspace_id:'w',creator_id:'u',title:'跨设备验收',status:'active',project_id:'pr'}]
 let round=0
 p.on('pageerror',e=>errors.push(String(e)))
 await p.route('**/*',async route=>{
  const req=route.request(),url=new URL(req.url()),x=url.pathname
  if(url.hostname!=='preview.test')return route.abort()
  if(!x.startsWith('/dispatch/')&&!x.startsWith('/api/'))return route.fulfill({path:path.join(__dirname,'../web',x==='/'?'index.html':x)})
  const body=req.postDataJSON()
  let value=({'/api/status':{Devices:[]},'/api/jobs':[], '/dispatch/me':{id:'u'},'/dispatch/workspaces':[{slug:'easyfleet',id:'w'}],'/dispatch/runtimes':rs,'/dispatch/agents':agents,'/dispatch/chat/sessions':chats,'/dispatch/projects':{projects:[{title:'测试工程',visibility:'private',workspace_id:'w',id:'pr'}]},'/dispatch/projects/pr/resources':{resources:rs.slice(0,3).map(r=>({resource_type:'local_directory',resource_ref:{daemon_id:r.daemon_id,local_path:'/home/'+r.daemon_id+'/Projects/test'}}))},'/dispatch/routing':{hosts:{Mini:{os:'linux',bound:false},Mac:{os:'mac',bound:false},Alice:{os:'mac',bound:true}},terms:[]},'/dispatch/threads':links})[x]||{}

  if(x.endsWith('/pending-task'))value=++round<4?{task_id:'task',status:'running',created_at:new Date().toISOString()}:{}
  if(x.endsWith('/a/messages'))value=round<4?data.a.slice(0,1):[data.a[0],{role:'assistant',content:'### 演示流程\n\n**完成** <script>bad()</script> [bad](javascript:test)\n\n```mermaid\nflowchart LR\n A[填写营销 Brief] --> B[起草文案]\n B --> C[自动审核]\n```\n\n'+ '长文本'.repeat(300)}]
  if(x.endsWith('/task/messages')){
   if(round===2)return route.fulfill({status:502,json:{}})
   if(round===3)assert.equal(url.search,'?since=1')
   value={events:[{seq:1,type:'text',content:'正在检查'},...(round===3?[{seq:2,type:'text',content:'文件'},{seq:3,type:'tool_use',tool:'read'}]:[])],last:round===3?3:1}
  }
  await route.fulfill({json:value})
 })
 await p.goto('http://preview.test/#agent/a')
 await p.waitForSelector('.taskProgress .liveText')
 assert.equal(await p.textContent('.liveText'),'正在检查')
 await p.waitForSelector('.taskProgress details')
 assert.equal(await p.textContent('.liveText'),'正在检查文件')
 await p.waitForSelector('.graph img',{timeout:7000})
 assert.ok(await p.$eval(".graph img",img=>img.clientWidth>250&&img.clientHeight>30))
 assert.equal(await p.locator('.taskProgress').count(),0)
 assert.equal(await p.textContent('.reply h3'),'演示流程')
 assert.equal(await p.locator('.reply script,.reply a,.reply img:not(.graph img):not(.by img)').count(),0)
 for(const width of [1180,390]){
  await p.setViewportSize({width,height:720})
  assert.ok(await p.evaluate(()=>{
   const pane=document.querySelector('#messages')
   pane.scrollTop=pane.scrollHeight
   return pane.scrollWidth<=pane.clientWidth+1 && pane.getBoundingClientRect().bottom<=document.querySelector('.writer').getBoundingClientRect().top+1
  }))
 }
 assert.deepEqual(errors,[])
 console.log('PASS: incremental progress, retry, final replacement, markdown, diagram, desktop and mobile')
 }finally{await browser.close()}
})()
