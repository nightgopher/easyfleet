const {chromium}=require('playwright')
const assert=require('node:assert/strict')
const path=require('node:path')
;(async()=>{
 const browser=await chromium.launch({channel:'chrome'})
 try{
  const p=await browser.newPage({serviceWorkers:'block',viewport:{width:360,height:800},isMobile:true,hasTouch:true})
  p.setDefaultTimeout(4500)
  let state='new',kind='team',records=[],calls=0
  const errors=[],token='1'.repeat(48)
  p.on('pageerror',e=>errors.push(String(e)))
  p.on('dialog',d=>d.accept())
  await p.route('**/*',async route=>{
   const req=route.request(),url=new URL(req.url()),x=url.pathname
   if(url.hostname!=='preview.test')return route.abort()
   const body=req.postDataJSON()
   if(x==='/_entry/status')return route.fulfill({json:{state,ip:'100.64.0.4',kind}})
   if(x==='/_entry/join'){
    calls++
    if(body.action==='redeem')assert.equal(body.token,token)
    if(body.action==='request')kind=body.kind
    state=body.action==='redeem'?'active':'pending'
    return route.fulfill({json:{}})
   }
   if(x==='/connect.js')return route.fulfill({contentType:'text/javascript',body:`window.fleetApiOrigin="https://mc.test";window.fleetRequest=(path,data)=>fetch('/dispatch'+path,data?{method:'POST',body:JSON.stringify(data)}:{})`})
   if(x.startsWith('/dispatch/')){
    if(x==='/dispatch/enroll'){
     if(body.action==='invite')records.push({...body,id:'123',state:'invite',until:1800000000})
     if(body.action==='revoke')records=[]
     return route.fulfill({json:{entries:records,token:body.action==='invite'?token:undefined}})
    }
    const json=({'/dispatch/me':{id:'u'},'/dispatch/workspaces':[{slug:'easyfleet',id:'w'}],'/dispatch/runtimes':[],'/dispatch/agents':[],'/dispatch/projects':{projects:[]},'/dispatch/chat/sessions':[],'/dispatch/monitor/status':{Devices:[]},'/dispatch/monitor/jobs':[]})[x]||{}
    return route.fulfill({json})
   }
   return route.fulfill({path:path.join(__dirname,'../web',x==='/'?'index.html':x==='/join'?'join.html':x)})
  })
  await p.goto('https://preview.test/#devices')
  await p.tap('[data-enroll]')
  assert.equal(await p.locator('.inviteBox option[value=windows]').count(),1)
  await p.fill('.inviteBox input[name=name]','新电脑')
  await p.tap('.inviteBox form button')
  await p.waitForSelector('.inviteResult input')
  const link=await p.inputValue('.inviteResult input')
  assert.equal(link,'https://preview.test/join#'+token)
  assert(await p.locator('.inviteBox').evaluate(el=>el.scrollWidth<=el.clientWidth))
  await p.tap('.requests button')
  await p.getByText('暂无新设备').waitFor()
  await p.goto(link)
  await p.waitForSelector('#accept');assert.equal(calls,0);assert.equal(new URL(p.url()).hash,'')
  await p.tap('#accept')
  await p.waitForSelector('#kit');assert.equal(calls,1)
  assert.equal(await p.locator('#done a:visible').first().textContent(),'显示登录二维码')
  assert.equal(await p.locator('#pairMac').getAttribute('href'),'https://multica.hwj123hwj.asia/auth/fleet-device')
  state='legacy';await p.reload();await p.waitForSelector('#kit');assert(await p.isHidden('#pairMac'))
  state='new';await p.reload();await p.fill('#request input','同事电脑');await p.tap('#request button')
  await p.getByText('等待管理员批准').waitFor()
  state='active';await p.tap('#retry');await p.waitForSelector('#enter')
  state='new';await p.reload();await p.selectOption('#request select','windows')
  await p.fill('#request input','Windows PC');await p.tap('#request button')
  await p.getByText('等待管理员批准').waitFor()
  assert.equal(kind,'windows')
  state='active';await p.tap('#retry');await p.getByText('Windows 工作站已接入').waitFor()
  assert(await p.isHidden('#kit'));assert(await p.isVisible('#pairMac'))
  for(kind of ['phone','linux']){
   await p.reload();await p.waitForSelector('#enter')
   assert(await p.isHidden('#kit'));assert(await p.isHidden('#pairMac'))
  }
  assert.deepEqual(errors,[])
  console.log('PASS mobile invite, revoke, redeem, request, approval')
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
