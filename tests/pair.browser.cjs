// Runs against synthetic pages only. Exercise both sides of the bridge.
const {chromium}=require('playwright')
const path=require('node:path')
const assert=require('node:assert/strict')
;(async()=>{
 const browser=await chromium.launch({channel:'chrome'})
 try{
  const app='https://preview.test',mc='https://mc.preview.test'
  const ctx=await browser.newContext({serviceWorkers:'block'})
  const phone=await ctx.newPage(),mac=await ctx.newPage()
  await phone.setViewportSize({width:360,height:800})
  let approved=false,review=0,errors=[],cli=false,kind='windows',startStatus=403
  for(const p of [phone,mac]){p.setDefaultTimeout(25000);p.on('pageerror',e=>errors.push(String(e)))}
  // Synthetic QR for https://preview.test/join#pair-ABCD234567 from the server encoder.
  const qr=require('node:fs').readFileSync(path.join(__dirname,'fixtures/pair-preview.png')).toString('base64')
  const data={name:'Test PC',ip:'100.64.0.4',compare:'654321'}
  await ctx.route('**/*',route=>{
   const req=route.request(),url=new URL(req.url()),x=url.pathname
   const file=f=>route.fulfill({path:path.resolve(__dirname,'..',f)})
   const js=body=>route.fulfill({contentType:'text/javascript',body})
   if(url.origin===mc){
    if(x==='/auth/fleet-device')return file('deploy/pair/device.html')
    if(x==='/auth/fleet-device.js')return file('deploy/pair/device.js')
    if(x==='/auth/fleet-start')return startStatus===200?route.fulfill({json:{...data,qr,code:'ABCD234567',seconds:180}}):route.fulfill({status:startStatus,body:''})
    if(x==='/auth/fleet-poll')return route.fulfill({status:approved?204:202})
    if(x==='/login'){cli=url.searchParams.get('cli_callback')==='http://localhost:4567/callback'&&url.searchParams.get('cli_state')==='1'.repeat(32)&&url.searchParams.get('fleet_skip')==='1';return route.fulfill({body:'local consent'})}
    if(x==='/_fleet/connect')return route.fulfill({contentType:'text/html',body:'<script>window.fleetParent="'+app+'"</script><script src="/_fleet/bridge.js"></script>'})
    if(x==='/_fleet/bridge.js')return file('deploy/bridge.js')
    if(x==='/api/fleet-pair'){
     const body=req.postDataJSON()
     assert.equal(body.code,'ABCD234567')
     if(body.action==='review'){review++;return route.fulfill({json:{...data,account:'tester@example.test',type:kind}})}
     assert.equal(body.account,'tester@example.test')
     assert.equal(body.compare,data.compare)
     assert.equal(body.action,'approve')
     approved=true;return route.fulfill({status:200,body:''})
    }
    return route.abort()
   }
   if(url.origin!==app)return route.abort()
   if(x==='/fleet-config.js')return js('window.fleetApiOrigin="'+mc+'"')
   if(x==='/join')return file('web/join.html')
   if(x==='/minimal')return route.fulfill({contentType:'text/html',body:'<meta charset=utf-8><button data-pair>确认</button><script src="/fleet-config.js"></script><script src="/connect.js"></script><script src="/enroll.js"></script>'})
   return file('web'+x)
  })
  await mac.goto(mc+'/auth/fleet-device?cli_callback=http%3A%2F%2Flocalhost%3A4567%2Fcallback&cli_state='+'1'.repeat(32))
  await mac.getByText('重新核对设备').waitFor()
  assert(!/Mac/.test(await mac.innerText('#status')))
  assert.equal(new URL(mac.url()).search,'')
  await mac.reload()
  await mac.getByText('重新核对设备').waitFor()
  startStatus=429
  await mac.click('#retry')
  await mac.getByText(/请求过于频繁/).waitFor()
  startStatus=200
  await mac.click('#retry')
  await mac.getByText('654321').waitFor()
  const image=mac.locator('#qr')
  await image.waitFor({state:'visible'})
  assert.equal(await image.evaluate(async el=>{await el.decode();return el.naturalWidth}),320)
  const rect=await image.boundingBox()
  assert(rect.width>=200 && rect.y>=0 && rect.y+rect.height<=mac.viewportSize().height)
  if(process.env.PAIR_TEST_QR)await image.screenshot({path:process.env.PAIR_TEST_QR})
  await phone.goto(app+'/join#pair-ABCD234567')
  await phone.getByText('核对码　654321').waitFor()
  await phone.locator(".inviteBox").getByText(/Windows 工作站/).waitFor()
  assert.equal(approved,false);assert.equal(new URL(phone.url()).hash,'')
  assert(await phone.locator('.inviteBox').evaluate(el=>el.scrollWidth<=el.clientWidth))
  await phone.click('#allowPair')
  await phone.getByText(/已确认/).waitFor()
  await mac.waitForURL('**/login?**')
  assert(cli);assert(approved)
  kind='mac'
  await phone.goto(app+'/minimal')
  await phone.click('[data-pair]')
  await phone.fill('input','abcd2-34567')
  await phone.click('form button')
  await phone.getByText('核对码　654321').waitFor()
  await phone.locator(".inviteBox").getByText(/个人 Mac/).waitFor()
  assert.equal(review,2);assert.deepEqual(errors,[])
  console.log('PASS phone approval, fallback code, native local confirmation')
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
