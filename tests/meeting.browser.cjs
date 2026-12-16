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
  if(x==='/dispatch/meetings'){
    if(body.action==='join'){
      assert.equal(body.focus,'进展')
      job={id:'a',title:'会议测试',phase:'listening',number:'123456789',created:1700000000,deadline:1700003600,captions:[['11:33:20','测试内容 <img>']],count:1}
    }
    if(body.action==='stop')Object.assign(job,{phase:'done',draft:'## 测试纪要 [11:33:20]'})
    if(body.action==='review'){asked=true;job.answers=[{question:body.question,text:'回答'}]}
    value=body.action==='list'?{ready:true,jobs:job?[job]:[]}:job
  }
  if(x==='/dispatch/product'){
    if(body.action==='targets')value={product:{targets:[{id:'t',path:'A.md'}]}}
    if(body.action==='meeting-preview'){preview=true;value={product:{ticket:'ok',path:'A.md',markdown:body.decision}}}
    if(body.action==='commit'){writes++;value={product:{written:true,path:'A.md'}}}
  }
  await route.fulfill({json:value})
 })
 await p.goto('http://preview.test/#meetings')
 await p.fill('[name=invite]','123 456 789')
 await p.fill('[name=focus]','进展')
 for(const width of [1200,390,320]){
   await p.setViewportSize({width,height:760})
   assert(await p.locator('#view').evaluate(v=>v.clientWidth>=v.scrollWidth))
 }
 await p.click('#meetForm button')
 await p.waitForSelector('#meetStop')
 assert.equal(await p.locator('#meetLines img').count(),0)
 await p.click('#meetStop')
 await p.fill('#meetAsk textarea','进度？')
 await p.click('#meetAsk button')
 await p.getByText('回答',{exact:true}).waitFor()
 assert(asked)
 await p.click('#meetQuiet')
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
