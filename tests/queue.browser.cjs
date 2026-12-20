// Standalone: NODE_PATH=<playwright installation> node tests/queue.browser.cjs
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
 rs[0].metadata={capabilities:['easyfleet-chat-effort-v1']}
 data.a[0].content+='\n\n---\n【EasyFleet 设备与服务位置 · Quiet】\n当前执行设备 Mini\nEasyFleet-Thinking-Level: high'
 const agents=rs.map(r=>({id:'ag'+r.id,model:'example',workspace_id:'w',runtime_id:r.id,permission_mode:'private',owner_id:'u'}))
 const chats=[{id:'a',agent_id:'ag0',workspace_id:'w',creator_id:'u',title:'跨设备验收',status:'active',project_id:'pr'}]
 let downloads=0
 let library={docs:[],version:0}
 const uploads=[]
 let queue=[],active=true,cap=true,conflict=false,seq=0
 p.on('pageerror',e=>errors.push(String(e)))
 await p.route('**/*',async route=>{
  const req=route.request(),url=new URL(req.url()),x=url.pathname
  if(url.hostname!=='preview.test')return route.abort()
  if(!x.startsWith('/dispatch/')&&!x.startsWith('/api/'))return route.fulfill({path:path.join(__dirname,'../web',x==='/'?'index.html':x)})
  const isMultipart=(req.headers()['content-type']||'').startsWith('multipart/form-data')
  const body=isMultipart?null:req.postDataJSON()
  let value=({'/api/status':{Devices:[]},'/api/jobs':[], '/dispatch/me':{id:'u'},'/dispatch/workspaces':[{slug:'easyfleet',id:'w'}],'/dispatch/runtimes':rs,'/dispatch/agents':agents,'/dispatch/chat/sessions':chats,'/dispatch/projects':{projects:[{title:'测试工程',creator_id:'u',visibility:'private',workspace_id:'w',id:'pr'}]},'/dispatch/projects/pr/resources':{resources:rs.slice(0,3).map(r=>({resource_type:'local_directory',resource_ref:{daemon_id:r.daemon_id,local_path:'/home/'+r.daemon_id+'/Projects/test'}}))},'/dispatch/routing':{serverContext:true,turnEffort:true,hosts:{Mini:{os:'linux',bound:false},Mac:{os:'mac',bound:false},Alice:{os:'mac',bound:true}},terms:[]},'/dispatch/threads':links})[x]||{}
  if(x.endsWith('/knowledge')){
   assert.equal(body.project,'pr')
   if(body.save)library={docs:body.save.docs,version:library.version+1}
   value=library
  }
  if(x.endsWith('/product'))value={product:body.action==='browse'?{rows:[{name:'方案',id:'one'}],total:1}:{docs:[{id:'one',title:'方案',text:'测试参考内容',revision:'rev1'}]}}
  if(x.endsWith('/a/upload')){
   if(isMultipart){
    const raw=req.postDataBuffer()
    const headEnd=raw.indexOf('\r\n\r\n')
    const tailStart=raw.lastIndexOf('\r\n--')
    assert(headEnd>0&&tailStart>headEnd)
    const name=raw.subarray(0,headEnd).toString().match(/filename="([^"]+)"/)?.[1]
    uploads.push({name,data:raw.subarray(headEnd+4,tailStart).toString('base64')})
   }else uploads.push(body)
   value={id:'img'+uploads.length}
  }
  if(x.endsWith('/img2/image'))value={src:'data:image/png;base64,'+uploads[0].data}
  if(x.endsWith('/img1/image')){downloads++;value={src:'data:image/png;base64,'+uploads[0].data}}
  if(x.endsWith('/pending-task'))value=active?{task_id:'main',status:'running',supports_queue:true,can_supplement:cap,queued_tasks:queue}:{}
  if(x.endsWith('/a/messages')){
   if(body){
    assert.ok(body.submission_id)
    assert.equal(body.fleet_effort.level,'high')
    sent.push(body)
    const task_id='q'+(++seq)
    if(!body.steer)queue.push({task_id,content:body.content,status:'queued'})
    value={task_id,attachment_ids:body.attachment_ids,queued:!body.steer,steered:body.steer}
   }else value=data.a
  }
  if(x.endsWith('/main/messages'))value={events:[],last:0}
  if(x.endsWith('/prioritize')){
   const n=queue.findIndex(q=>x.endsWith('/'+q.task_id+'/prioritize'))
   assert(n>=0);queue.unshift(queue.splice(n,1)[0])
  }
  if(x.endsWith('/cancel')){
   if(x.endsWith('/main/cancel'))active=false
   else{
    assert.equal(url.searchParams.get('expected_status'),'queued')
    assert.equal(url.searchParams.get('chat_session_id'),'a')
    assert(['edit','remove'].includes(url.searchParams.get('queue_action')))
    if(conflict)return route.fulfill({status:409,json:{}})
    queue=queue.filter(q=>!x.endsWith('/'+q.task_id+'/cancel'))
   }
  }
  await route.fulfill({json:value})
 })
 const click=s=>p.click(s),fill=s=>p.fill('#prompt',s)
 await p.goto('https://preview.test/#agent/a')
 await p.waitForSelector('#stopTurn')
 await p.keyboard.press('Enter')
 await click('#citeKnowledge')
 await click('[data-mode]')
 await click('[data-pick]')
 await click('.quietRows input')
 await click('.quietDialog:last-of-type .primary')
 await click('.libraryPane .primary')
 await p.check('.libraryPane input[name=source]:not(:checked)')
 await click('.libraryPane .primary')
 await fill('第一条');await p.press('#prompt','Enter')
 await p.waitForSelector('[data-queued=q1]')
 assert.match(sent[0].content,/测试参考内容/)
 await fill('第二条');await click('#submitTask')
 await p.waitForSelector('[data-queued=q2]')
 assert.doesNotMatch(sent[1].content,/测试参考内容/)
 assert(active)
 await p.reload()
 await click('[data-queued=q2] [data-queue-op=first]')
 await p.waitForSelector('[data-queued=q2]:first-of-type')
 await click('[data-queued=q2] [data-queue-op=edit]')
 await p.waitForFunction(()=>document.querySelector('#prompt').value==='第二条')
 await fill('中途修正');await click('#steerTurn')
 await p.waitForFunction(()=>document.querySelector('#prompt').value==='')
 assert.equal(sent.at(-1).steer,true)
 assert.equal(queue.length,1)
 for(const width of [1180,721,390,320]){
   await p.setViewportSize({width,height:720})
   assert(await p.evaluate(()=>document.querySelector('#compose').scrollWidth<=document.querySelector('#compose').clientWidth+1),'overflow '+width)
 }
 conflict=true
 await click('[data-queue-op=remove]')
 await p.waitForFunction(()=>document.querySelector('#toast').innerText.includes('已离开队列'))
 assert(active)
 conflict=false;cap=false
 await click('[data-queue-op=remove]')
 await p.waitForSelector('#turnQueue',{state:'hidden'})
 await p.waitForSelector('#steerTurn',{state:'hidden'})
 // Paste + drop at phone width, remove a file, queue image-only, reload history.
 await p.evaluate(async()=>{
   const canvas=document.createElement('canvas')
   canvas.width=1440;canvas.height=940
   const blob=await new Promise(done=>canvas.toBlob(done))
   const dt=new DataTransfer()
   dt.items.add(new File([blob],'截图.png',{type:'image/png'}))
   document.querySelector('#prompt').dispatchEvent(new ClipboardEvent('paste',{clipboardData:dt}))
   document.querySelector('#compose').dispatchEvent(new DragEvent('drop',{dataTransfer:dt}))
 })
 await p.waitForSelector('.fileItem:nth-child(2)')
 assert.equal(uploads.length,0)
 await click('.fileItem:last-child button:last-child')
 await click('.fileItem .pic')
 await click('.photoZoom button')
 assert(await p.evaluate(()=>document.querySelector('#compose').scrollWidth<=document.querySelector('#compose').clientWidth+1))
 await p.press('#prompt','Enter')
 await p.waitForSelector('[data-queued]')
 assert.deepEqual(sent.at(-1).attachment_ids,['img1'])
 assert.equal(uploads[0].name,'截图.png')
 assert(!await p.isVisible('[data-queue-op=edit]'))
 data.a.push({role:'user',content:'截图',created_at:new Date().toISOString(),attachments:[{filename:'截图.png',id:'img1'}]})
 queue=[]
 await p.waitForFunction(()=>document.querySelector('.historyImage img')?.naturalWidth>0)
 assert.equal(downloads,0,'sent image should reuse local bytes')
 await p.reload()
 await p.locator('.historyImage').scrollIntoViewIfNeeded()
 await p.waitForFunction(()=>document.querySelector('.historyImage img')?.naturalWidth>0)
 assert.equal(downloads,1,'reload uses authenticated history')
 await click('.historyImage')
 await click('.photoZoom button')
 await click('#stopTurn')
 await p.waitForSelector('#stopTurn',{state:'hidden'})
 assert(!active)
 data.a.push({role:'assistant',content:'活动战报',created_at:new Date().toISOString(),attachments:[{filename:'预览.png',id:'img2'}]})
 await p.reload()
 const preview=p.locator('.reply .historyImage')
 await preview.scrollIntoViewIfNeeded()
 await p.waitForFunction(()=>document.querySelector('.reply .historyImage img')?.naturalWidth===1440)
 for(const width of [320,390,970,1440]){
   await p.setViewportSize({width,height:780})
   const dims=await preview.evaluate(button=>{
     const img=button.querySelector('img'),article=button.closest('article')
     return [img.width,img.height,article.clientWidth,article.querySelector('.by img').width]
   })
   assert(dims[0]>=Math.min(600,dims[2]-12)&&dims[0]<=dims[2],JSON.stringify(dims))
   assert(Math.abs(dims[1]-dims[0]*940/1440)<2)
   assert(dims[3]<=24)
   await preview.click()
   assert.equal(await p.locator('.photoZoom img').evaluate(img=>img.naturalWidth),1440)
   await click('.photoZoom button')
 }
 assert.deepEqual(errors,[])
 console.log('PASS queue, reload, prioritize, edit, steer, conditional remove, stop, mobile')
 }finally{await browser.close()}
})()
