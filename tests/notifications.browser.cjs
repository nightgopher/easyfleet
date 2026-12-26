// Offline fixture. No push registration, personal conversations or upstream requests.
const {chromium}=require('playwright')
const assert=require('node:assert/strict')
const path=require('node:path')
;(async()=>{
 const browser=await chromium.launch({channel:'chrome'})
 try{
 for(const [kind,width,height] of [['mobile',390,844],['desktop',1280,800]]){
  const p=await browser.newPage({viewport:{width,height},locale:'zh-CN',colorScheme:'light',serviceWorkers:'block'})
  const baseline=process.env.BEFORE
  const root=baseline||path.resolve(__dirname,'../web')
  p.setDefaultTimeout(15000)
  const errors=[],me={workspace_id:'w',owner_id:'u'},rt={...me,id:'rt',daemon_id:'mac',name:'Codex (Mac)',provider:'codex',status:'online'}
  const agent={...me,id:'ag',name:'Codex',permission_mode:'private',runtime_id:'rt'}
  const sessions=['本周的发布计划','修复移动端目录选择','核对新版本构建','整理项目文档'].map((title,i)=>({...me,id:'s'+i,title,project_id:'p',creator_id:'u',agent_id:'ag',status:'active'}))
  const items=sessions.slice(1).map((s,i)=>({session:s.id,task:'t'+i,state:i===1?'failed':'done',read:i===2,at:1798300000-i*3600}))
  p.on('pageerror',e=>errors.push(e.message))
  let offline=false,enabled=false,tests=0
  await p.addInitScript(()=>{
   const mock={permission:'default',async requestPermission(){this.permission='granted';return 'granted'}}
   Object.defineProperty(window,'Notification',{value:mock})
   Object.defineProperty(window,'PushManager',{value:class {}})
   let sub=null
   const pushManager={getSubscription:async()=>sub,async subscribe(options){
     if(!options.userVisibleOnly||options.applicationServerKey.length!==65)throw Error('key')
     return sub={options,toJSON:()=>({endpoint:'synthetic'}),unsubscribe:async()=>{sub=null}}
   }}
   Object.defineProperty(navigator,'serviceWorker',{value:{addEventListener(){},register:async()=>({}),ready:Promise.resolve({pushManager})}})
  })
  await p.route('**/*',route=>{
   const req=route.request(),url=new URL(req.url()),x=url.pathname
   if(url.host!=='example.test')return route.abort()
   if(!x.startsWith('/api/')&&!x.startsWith('/dispatch/'))return route.fulfill({path:path.join(root,x==='/'?'index.html':x)})
   const a=req.postDataJSON()
   let result=({'/api/status':{Devices:[]},'/api/jobs':[], '/dispatch/me':{id:'u'},'/dispatch/workspaces':[{slug:'easyfleet',id:'w'}],
    '/dispatch/runtimes':[rt],'/dispatch/agents':[agent],'/dispatch/chat/sessions':sessions,'/dispatch/projects':{projects:[{workspace_id:'w',id:'p',title:'EasyFleet',creator_id:'u',visibility:'private'}]},
    '/dispatch/projects/p/resources':{resources:[]},'/dispatch/desk':{links:{},bindings:{}},
    '/dispatch/chat/pending-tasks':{tasks:[]},'/dispatch/threads':{}})[x]
   if(x.endsWith('/messages'))result=[{role:'user',content:'帮我梳理一下这周的发布计划。',created_at:'2026-12-26T08:00:00Z'},{role:'assistant',content:'本周优先验证手机端交互，再检查归档和搜索。',created_at:'2026-12-26T08:01:00Z'}]
   if(x==='/dispatch/alerts'){
    if(offline)return route.fulfill({status:503,json:{}})
    if(a.action==='read')for(const item of items)if(a.tasks.includes(item.task))item.read=true
    if(a.action==='enable')enabled=a.subscription.endpoint==='synthetic'
    if(a.action==='disable')enabled=false
    if(a.action==='test'&&enabled)tests++
    result={items,enabled,owner:'u',publicKey:Buffer.alloc(65).toString('base64url'),accepted:enabled}
   }
   return route.fulfill({json:result||{}})
  })
  await p.goto('https://example.test/#agent/s0')
  await p.getByText(/本周优先验证/).first().waitFor()
  const capture=async stage=>{if(process.env.CAPTURE)await p.screenshot({path:'docs/ui/notifications/'+kind+'-'+stage+'.png'})}
  if(baseline){await capture('before');await p.close();continue}
  const count=async n=>p.waitForFunction(n=>document.querySelector('#activityBell span')?.textContent===String(n),n)
  await count(2)
  await capture('after')
  await p.click('#activityBell')
  await p.waitForSelector('.activityItem')
  await capture('inbox')
  assert.ok(await p.locator('#activityPanel').evaluate(el=>el.scrollWidth<=el.clientWidth+1))
  await p.click('#activityPanel [data-push]')
  await p.click('#activityPanel [data-test]')
  await p.getByText(/推送服务已接收/).waitFor()
  assert.equal(tests,1)
  await p.click('#activityPanel [data-push]')
  await p.getByText(/已关闭本机系统通知/).waitFor()
  assert.equal(enabled,false)
  await p.click('[data-activity-view=unread]')
  assert.equal(await p.locator('.activityItem').count(),2)
  await p.click('[data-activity-view=failed]')
  assert.equal(await p.locator('.activityItem').count(),1)
  await p.click('.activityItem')
  await p.waitForURL('**/#agent/s2')
  await count(1)
  assert.equal(items[1].read,true)
  await p.click('#activityBell')
  offline=true
  await p.click('#activityPanel [data-retry-activity]')
  await p.getByText(/同步失败，请检查登录/).waitFor()
  await count(1)
  offline=false
  await p.click('#activityPanel [data-clear-activity]')
  await count(0)
  await p.click('#activityPanel [data-close-activity]')
  items.unshift({session:'s3',task:'new',state:'done',at:1798300300})
  await p.evaluate(()=>window.dispatchEvent(new Event('online')))
  await p.waitForSelector('#activityBanner')
  await p.click('#activityBanner')
  await p.waitForURL('**/#agent/s3')
  await count(0)
  assert.deepEqual(errors,[])
  await p.close()
  console.log(kind,'notifications PASS')
 }
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
