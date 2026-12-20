const {chromium}=require('playwright')
const assert=require('node:assert/strict')
const path=require('node:path')
;(async()=>{
 const browser=await chromium.launch({channel:'chrome'})
 try{
 const p=await browser.newPage({serviceWorkers:'block',viewport:{width:1220,height:800}})
 p.setDefaultTimeout(4000)
 let job,asked=false,preview=false,writes=0
 const errors=[]
 p.on('pageerror',e=>errors.push(String(e)))
 await p.route('**/*',async route=>{
  const req=route.request(),url=new URL(req.url()),x=url.pathname
  if(url.hostname!=='preview.test') return route.abort()
  if(!x.startsWith('/dispatch/')&&!x.startsWith('/api/'))return route.fulfill({path:path.join(__dirname,'../web',x==='/'?'index.html':x)})
  const body=req.postDataJSON()
  let value=({'/api/status':{GeneratedAt:new Date(),Devices:[],Alerts:[]},'/api/jobs':[], '/dispatch/me':{id:'u'},'/dispatch/workspaces':[{slug:'easyfleet',id:'w'}],'/dispatch/runtimes':[{name:'Fleet Product (Mac)',id:'r',profile_id:'x',daemon_id:'mac',workspace_id:'w',owner_id:'u',provider:'pi',status:'online'}],'/dispatch/agents':[],'/dispatch/chat/sessions':[],'/dispatch/projects':{projects:[{title:'测试工程',creator_id:'u',visibility:'private',workspace_id:'w',id:'pr'}]}})[x]||{}
  if(x==='/dispatch/quiet-status')value={ok:true,synced:Math.floor(Date.now()/1000)}
  if(x==='/dispatch/meetings'){
    if(body.action==='join'){
      assert.equal(body.focus,'进展')
      assert.equal(body.invite,'123456789')
      job={id:'a',title:'会议测试',phase:'listening',number:'123456789',created:1700000000,deadline:1700003600,captions:[['11:33:20','测试内容 <img>']],count:1}
    }
    if(body.action==='stop')Object.assign(job,{phase:'done',draft:'## 测试纪要 [11:33:20]'})
    if(body.action==='review'){asked=true;job.answers=[{question:body.question,text:'回答'}]}
    value=body.action==='list'?{ready:true,jobs:job?[job]:[]}:job
  }
  if(x==='/dispatch/product'){
    if(body.action)assert.equal(body.daemon,'quiet-mini')
    if(body.action==='targets')value={product:{targets:[{id:'t',path:'A.md'}]}}
    if(body.action==='meeting-preview'){preview=true;value={product:{ticket:'ok',path:'A.md',markdown:body.decision}}}
    if(body.action==='commit'){writes++;value={product:{written:true,path:'A.md'}}}
  }
  await route.fulfill({json:value})
 })
 await p.addInitScript(()=>{
   const source=document.createElement('canvas')
   source.width=1000;source.height=600
   let surface='monitor'
   Object.defineProperty(navigator,'mediaDevices',{value:{getDisplayMedia:async options=>{
     if(options.audio!==false)throw Error('audio requested')
     const stream=source.captureStream(8),track=stream.getVideoTracks()[0],selected=surface
     track.getSettings=()=>({displaySurface:selected})
     surface='window';window.previewTrack=track
     source.getContext('2d').fillRect(0,0,1000,600)
     return stream
   }}})
 })
 await p.goto('http://preview.test/#meetings')
 const invite=p.locator('[name=invite]'),hint=p.locator('#inviteHint')
 const message='https://applink.feishu.cn/client/message/link/open?token=123456789'
 await invite.fill(message)
 await p.click('#meetForm button[type=submit]')
 assert.equal(await hint.locator('a').getAttribute('href'),message)
 assert.equal(job,undefined)
 for(const input of ['会议号：１２３－４５６－７８９','Meeting ID: 123 456 789','https://vc.feishu.cn/j/123456789?pwd=example，欢迎加入','会议 ID：123 456 789\nhttps://vc.feishu.cn/j/123456789','123 456 789']){
   await invite.fill(input)
   assert.match(await hint.textContent(),/已识别会议号 123456789/)
 }
 for(const input of ['https://vc.feishu.cn.evil.invalid/j/123456789','https://vc.feishu.cn/j/123456789abc','1234567890123','会议号 123456789 会议号 999999999','https://example.test/?x=https://vc.feishu.cn/j/123456789']){
   await invite.fill(input)
   assert.doesNotMatch(await hint.textContent(),/已识别/)
 }
 const paste=async html=>invite.evaluate((el,html)=>{
    const data=new DataTransfer()
    data.setData('text/plain','https://applink.feishu.cn/client/message/link/open?token=example')
    data.setData('text/html',html)
    el.select()
    el.dispatchEvent(new ClipboardEvent('paste',{clipboardData:data,bubbles:true,cancelable:true}))
 },html)
 await paste('<b>会议号：987654321</b><a href="https://vc.feishu.cn/j/123456789">加入</a>')
 assert.match(await hint.textContent(),/多个/)
 await paste('<a href="https://vc.feishu.cn/j/123456789?pwd=demo">点击加入会议</a>')
 assert.equal(await invite.inputValue(),'123456789')
 assert.equal(job,undefined)
 await p.fill('[name=focus]','进展')
 for(const width of [1200,390,320]){
   await p.setViewportSize({width,height:760})
   assert(await p.locator('#view').evaluate(v=>v.clientWidth>=v.scrollWidth))
 }
 await p.click('#meetForm button')
 await p.waitForSelector('#meetStop')
 assert.equal(await p.locator('#meetLines img').count(),0)
 const livePreview=p.locator('.captionPreview button')
 await livePreview.click()
 await p.getByText(/请选择单个飞书会议窗口/).waitFor()
 assert.equal(await p.evaluate(()=>window.previewTrack.readyState),'ended')
 await livePreview.click()
 await p.waitForFunction(()=>document.querySelector('.captionPreview canvas')?.width===740)
 await p.click('#meetRefresh')
 assert.equal(await livePreview.textContent(),'停止预览')
 assert.equal(await p.evaluate(()=>window.previewTrack.readyState),'live')
 await p.click('#meetStop')
 await p.waitForFunction(()=>window.previewTrack.readyState==='ended')
 await p.fill('#meetAsk textarea','进度？')
 await p.click('#meetAsk button')
 await p.getByText('回答',{exact:true}).waitFor()
 assert(asked)
 await p.click('#meetQuiet')
 await p.selectOption('.quietBody select >> nth=1','quiet-mini')
 await p.click('.quietBody button')
 await p.selectOption('.quietEdit select','t')
 await p.click('.quietEdit button')
 await p.waitForSelector('.quietPreview .primary')
 assert(preview);assert.equal(writes,0)
 await p.click('.quietPreview .primary')
 await p.getByText(/已写入并核对/).waitFor()
 assert.equal(writes,1)
 assert.deepEqual(errors,[])
 console.log('Meeting browser passed')
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
