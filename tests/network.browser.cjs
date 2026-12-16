const {chromium}=require('playwright')
const assert=require('node:assert/strict')
const path=require('node:path')
;(async()=>{
 const browser=await chromium.launch({channel:'chrome'})
 try{
  const p=await browser.newPage({serviceWorkers:'block',viewport:{width:320,height:740}})
  p.setDefaultTimeout(4500)
  const errors=[]
  p.on('pageerror',e=>errors.push(String(e)))
  let broken=true,online=true
  await p.route('**/*',async route=>{
   const url=new URL(route.request().url()),x=url.pathname
   if(url.hostname!=='preview.test')return route.abort()
   if(x==='/api/status')return broken?route.abort():route.fulfill({json:{GeneratedAt:new Date(),Devices:[{ID:'a',Name:'Mini',OS:'linux',Online:online}]}})
   if(x.startsWith('/api/')||x.startsWith('/dispatch/'))return route.fulfill({json:[]})
   return route.fulfill({path:path.join(__dirname,'../web',x==='/'?'index.html':x)})
  })
  await p.goto('https://preview.test/#devices')
  await p.waitForSelector('#view .deviceWarning')
  assert.equal(await p.innerText('.railhead span'),'待同步')
  assert.equal(await p.innerText('#nav em'),'—')
  await p.click('#networkSetup summary')
  assert.equal(await p.getAttribute('#networkSetup a.primary','href'),'/easyfleet-mac.zip')
  assert(await p.isVisible('#networkSetup a[href="/easyfleet-network.py"]'))
  broken=false
  await p.click('#view .deviceWarning')
  await p.waitForSelector('#view .box')
  assert(await p.isVisible('#networkSetup a'))
  broken=true
  await p.evaluate(()=>refresh())
  assert.match(await p.innerText('#view .deviceWarning'),/快照/)
  assert.match(await p.innerText('.railhead span'),/上次 1 \/ 1/)
  assert.match(await p.innerText('#view .box'),/Mini/)
  assert(await p.evaluate(()=>document.body.scrollWidth<=innerWidth&&document.querySelector('#view').scrollWidth<=document.querySelector('#view').clientWidth+1))
  broken=false;online=false
  await p.evaluate(()=>window.dispatchEvent(new Event('online')))
  await p.waitForSelector('#view .deviceWarning',{state:'detached'})
  assert.match(await p.innerText('.railhead span'),/^0 \/ 1/)
  assert.deepEqual(errors,[])
  console.log('Network snapshot/reconnect PASS')
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
