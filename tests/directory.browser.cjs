// Offline fixture. Use SCREENSHOT to compare identical queue states.
const {chromium}=require('playwright')
const assert=require('node:assert/strict')
const path=require('node:path')
;(async()=>{
 const browser=await chromium.launch({channel:'chrome'})
 try{
 const p=await browser.newPage({serviceWorkers:'block',viewport:{width:1370,height:820}})
 p.setDefaultTimeout(10000)
 const errors=[],sent=[],requests=[]
 const id='01234567-4567-7980-9090-0123456789ab'
 let reason='fleet-wait-v1 '+id+' EASY-15',status='waiting_local_directory'
 const r={id:'r',daemon_id:'Mac',workspace_id:'w',owner_id:'u',status:'online',name:'Codex (Mac)',provider:'codex',
   metadata:{capabilities:['easyfleet-directory-v1','easyfleet-layerfs-v1','easyfleet-layerfs-scoped-v1','ef-lfs-148de9c5a7a44d19e56cd9ae']}}
 const values={'/api/status':{Devices:[]},'/api/jobs':[], '/dispatch/me':{id:'u'},'/dispatch/workspaces':[{slug:'easyfleet',id:'w'}],'/dispatch/runtimes':[r],
   '/dispatch/agents':[{id:'ag',model:'example',workspace_id:'w',runtime_id:'r',permission_mode:'private',owner_id:'u'}],
   '/dispatch/chat/sessions':[{id:'a',agent_id:'ag',workspace_id:'w',creator_id:'u',title:'检查项目的执行状态',status:'active',project_id:'pr'}],
   '/dispatch/projects':{projects:[{title:'示例项目',creator_id:'u',visibility:'private',workspace_id:'w',id:'pr'}]},
   '/dispatch/projects/pr/resources':{resources:[{resource_type:'local_directory',resource_ref:{daemon_id:'Mac',local_path:'/home/example/Projects/demo'}}]},
   '/dispatch/routing':{serverContext:true,hosts:{Mac:{os:'mac',bound:false}},terms:[]}}
 p.on('pageerror',e=>errors.push(String(e)))
 await p.route('**/*',async route=>{
  const req=route.request(),url=new URL(req.url()),x=url.pathname
  if(url.hostname!=='preview.test')return route.abort()
  if(!x.startsWith('/dispatch/')&&!x.startsWith('/api/'))return route.fulfill({path:path.join(__dirname,'../web',x==='/'?'index.html':x)})
  let value=values[x]||{}
  if(x.endsWith('/pending-task'))value=status?{task_id:'main',status,created_at:new Date(Date.now()-476000).toISOString(),wait_reason:reason,supports_queue:true,queued_tasks:[]}:{}
  if(x.endsWith('/a/upload'))value={id:'fixture'}
  if(x.endsWith('/a/messages')){
   if(req.method()==='POST'){sent.push(req.postDataJSON());value={task_id:'next',queued:true}}
   else value=[{role:'user',content:'帮我核对一下这个项目的执行状态。',created_at:'2026-12-01T00:00:00Z'}]
  }
  if(x.includes('/tasks/')){
   requests.push(x+url.search)
   value=x.includes(id)?(url.search?{events:[{seq:3,type:'tool_result'}],last:3}:
    {events:[{seq:1,type:'text',content:'PRIVATE_REPORT'},{seq:2,type:'tool_use',tool:'download'}],last:2}):{events:[],last:-1}
  }
  await route.fulfill({json:value})
 })
 await p.goto('https://preview.test/#agent/a')
 await p.waitForSelector('#stopTurn')
 if(!process.env.BEFORE)await p.getByText(/正在调用 download/).first().waitFor()
 if(process.env.SCREENSHOT)await p.screenshot({path:process.env.SCREENSHOT})
 if(process.env.BEFORE)return
 assert.ok((await p.locator('.taskProgress').innerText()).includes('EASY-15'))
 assert.ok(!(await p.locator('body').innerText()).includes('PRIVATE_REPORT'))
 await p.getByText(/已返回 1 \/ 1/).first().waitFor()
 assert.ok(requests.some(x=>x.endsWith('?since=2')))
 reason='/private/secret (held by task 01234567)'
 await p.getByText(/任务 01234567/).first().waitFor()
 assert.ok(!(await p.locator('body').innerText()).includes('private/secret'))
 status='running'
 await p.waitForFunction(()=>document.querySelector('.taskProgress')?.innerText.includes('等待设备返回消息'))
 assert.ok(!(await p.locator('body').innerText()).includes('任务 01234567'))
 assert.equal(await p.locator('#directoryMode option[value=layerfs]').count(),0)
 await p.fill('#prompt','分析目录结构')
 await p.selectOption('#directoryMode','isolated')
 assert.equal(await p.inputValue('#prompt'),'/isolated 分析目录结构')
 await p.selectOption('#directoryMode','ask')
 assert.equal(await p.inputValue('#prompt'),'/ask 分析目录结构')
 await p.setViewportSize({width:390,height:844})
 assert.ok(await p.evaluate(()=>document.body.scrollWidth<=innerWidth))
 await p.setInputFiles('#fileInput',{name:'example.txt',mimeType:'text/plain',buffer:Buffer.from('demo')})
 await p.waitForSelector('#fileTray:not([hidden])')
 await p.click('#submitTask')
 await p.waitForTimeout(400)
 assert.equal(sent[0]?.content,'/ask 〔附件 1 个〕\n分析目录结构')
 assert.deepEqual(sent[0].attachment_ids,['fixture'])
 // Switching this same project to a scoped device must supersede an old
 // worktree binding, including queued messages and legacy isolation commands.
 r.metadata.capabilities.push('ef-lfs-'+require('node:crypto').createHash('sha256').update('pr').digest('hex').slice(0,24))
 values['/dispatch/projects/pr/resources'].resources[0].resource_ref.execution_mode='worktree'
 await p.setViewportSize({width:1370,height:820})
 await p.reload()
 await p.waitForFunction(()=>document.querySelector('#directoryMode')?.value==='layerfs')
 assert.equal(await p.locator('#directoryMode option[value=isolated]').count(),0)
 assert.match(await p.locator('#runContext .execPath').textContent(),/LayerFS/)
 await p.fill('#prompt','/isolated 继续开发')
 await p.click('#submitTask')
 await p.waitForFunction(()=>document.querySelector('#prompt').value==='')
 assert.equal(sent[1]?.content,'/layerfs 继续开发')
 assert.deepEqual(errors,[])
 console.log('PASS directory: progress, privacy, legacy, release, mode, mobile, queue')
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
