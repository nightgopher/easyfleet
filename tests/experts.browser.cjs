const {chromium}=require('playwright')
const assert=require('node:assert/strict')
const path=require('node:path')
;(async()=>{
 const browser=await chromium.launch({channel:'chrome'})
 try{
 const p=await browser.newPage({serviceWorkers:'block',viewport:{width:1220,height:800}})
 p.setDefaultTimeout(4000)
 let joined=0,last=[]
 const roles=[{id:'meeting',name:'会议专家',badge:'会议',runtime:'mini',prompt:'会议纪要',meeting:true,auto:true,minutes:90,sources:[],rev:0}]

 const errors=[]
 p.on('pageerror',e=>errors.push(String(e)))
 await p.route('**/*',async route=>{
  const req=route.request(),url=new URL(req.url()),x=url.pathname
  if(url.hostname!=='preview.test') return route.abort()
  if(!x.startsWith('/dispatch/')&&!x.startsWith('/api/'))return route.fulfill({path:path.join(__dirname,'../web',x==='/'?'index.html':x)})
  const body=req.postDataJSON()
  let value=({'/api/status':{GeneratedAt:new Date(),Devices:[],Alerts:[]},'/api/jobs':[], '/dispatch/me':{id:'u'},'/dispatch/workspaces':[{slug:'easyfleet',id:'w'}],'/dispatch/runtimes':[{name:'Fleet Product (Mac)',id:'r',profile_id:'x',daemon_id:'mac',workspace_id:'w',owner_id:'u',provider:'pi',status:'online'}],'/dispatch/agents':[],'/dispatch/chat/sessions':[],'/dispatch/projects':{projects:[{title:'测试工程',creator_id:'u',visibility:'private',workspace_id:'w',id:'pr'}]}})[x]||{}

  if(x==='/dispatch/meetings'){
    switch(body.action){
    case 'expert-list':case 'experts': value={roles,models:['magpie/test']};break
    case 'expert-save': {
      const role={...body.profile,id:'custom',rev:1}
      roles.push(role);value={role,roles};break
    }
    case 'expert-read': value={phase:'done',messages:last};break
    case 'expert-chat':last=[{role:'user',text:body.text},{role:'assistant',text:'已完成测试'}];value={phase:'running'};break
    case 'list':value={ready:true,jobs:[],participants:roles};break
    case 'join':joined++
    }
  }
  await route.fulfill({json:value})
 })
 await p.goto('http://preview.test/#roles')
 await p.waitForSelector('.expertCard')
 assert.equal(await p.locator('#nav [data-go=meetings]').count(),0)
 await p.click('#createExpert')
 await p.fill('[name=name]','交付顾问')
 await p.fill('[name=prompt]','整理交付问题')
 await p.fill('[name=memory]','先说结论')
 await p.selectOption('[name=model]','magpie/test')
 await p.check('[name=meeting]')
 await p.selectOption('[name=minutes]','30')
 await p.uncheck('[name=auto]')
 await p.fill('[name=focus]','风险')
 await p.click('#expertEdit .primary')
 await p.waitForSelector('[data-expert=custom]')
 for(const width of [390,320,1220]){
   await p.setViewportSize({width,height:780})
   assert(await p.locator('#view').evaluate(v=>v.clientWidth>=v.scrollWidth))
 }
 assert.equal(roles[1].model,'magpie/test')
 assert.equal(roles[1].memory,'先说结论')
 await p.goto('http://preview.test/#agent')
 await p.fill('#prompt','项目进度')
 await p.selectOption('#expertPicker','custom')
 await p.waitForSelector('#expertComposer')
 assert.equal(await p.inputValue('#expertComposer textarea'),'项目进度')
 await p.click('#expertComposer .primary')
 await p.getByText('已完成测试',{exact:true}).waitFor()
 await p.fill('#expertComposer textarea','帮我参加 123 456 789 会议，重点关注产品计划')
 await p.click('#expertComposer .primary')
 await p.waitForSelector('#meetForm')
 assert.equal(await p.inputValue('[name=invite]'),'123 456 789')
 assert.equal(await p.inputValue('[name=focus]'),'产品计划')
 assert.equal(await p.inputValue('[name=minutes]'),'30')
 assert.equal(await p.isChecked('[name=auto]'),false)
 assert.equal(joined,0)
 assert.deepEqual(errors,[])
 console.log('PASS experts')
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
