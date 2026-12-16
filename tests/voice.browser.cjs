const {chromium}=require('playwright')
const assert=require('node:assert/strict')
const path=require('node:path')
;(async()=>{
 const browser=await chromium.launch({channel:'chrome',args:['--use-fake-device-for-media-stream','--use-fake-ui-for-media-stream']})
 try{
 const p=await browser.newPage({serviceWorkers:'block',viewport:{width:360,height:780},isMobile:true,hasTouch:true})
 p.setDefaultTimeout(6000)
 const errors=[]
 let calls=0
 p.on('pageerror',e=>errors.push(String(e)))
 await p.route('**/*',async route=>{
  const req=route.request(),url=new URL(req.url()),x=url.pathname
  if(url.hostname!=='preview.test') return route.abort()
  if(!x.startsWith('/dispatch/')&&!x.startsWith('/api/'))return route.fulfill({path:path.join(__dirname,'../web',x==='/'?'index.html':x)})
  if(x==='/dispatch/voice'){
    calls++
    const bytes=Buffer.from(req.postDataJSON().pcm,'base64')
    assert(bytes.length>11000&&bytes.length<=1920000&&bytes.length%2===0)
    return route.fulfill({status:calls===1?200:502,json:{text:'语音测试'}})
  }
  const value=({'/api/status':{GeneratedAt:new Date(),Devices:[],Alerts:[]},'/api/jobs':[], '/dispatch/me':{id:'u'},'/dispatch/workspaces':[{slug:'easyfleet',id:'w'}],'/dispatch/runtimes':[],'/dispatch/agents':[],'/dispatch/chat/sessions':[],'/dispatch/projects':{projects:[]}})[x]||{}
  await route.fulfill({json:value})
 })
 await p.goto('https://preview.test/#agent')
 await p.fill('#prompt','草稿')
 await p.tap('#voiceMic')
 await p.waitForSelector('#voiceFinish')
 await p.tap('#voiceCancel')
 assert.equal(calls,0)
 for(const i of [1,2]){
   await p.tap('#voiceMic')
   await p.waitForFunction(()=>document.querySelector('#voiceLabel').textContent.includes('1 /'))
   assert(await p.isDisabled('#submitTask'))
   assert(await p.evaluate(()=>document.querySelector('#voiceFinish').getBoundingClientRect().right<=innerWidth))
   await p.tap('#voiceFinish')
   await p.waitForSelector('#voiceMic')
   assert.equal(calls,i)
   assert.equal(await p.inputValue('#prompt'),'草稿 语音测试')
 }
 await p.evaluate(()=>{
   navigator.mediaDevices.getUserMedia=async()=>{
     const ctx=new AudioContext()
     await ctx.resume()
     const dst=ctx.createMediaStreamDestination()
     const source=ctx.createConstantSource()
     source.offset.value=0
     source.connect(dst);source.start()
     return dst.stream
   }
 })
 await p.tap('#voiceMic')
 await p.waitForFunction(()=>document.querySelector('#voiceLabel').textContent.includes('1 /'))
 await p.tap('#voiceFinish')
 await p.waitForSelector('#voiceMic')
 assert.equal(calls,2)
 assert.equal(await p.inputValue('#prompt'),'草稿 语音测试')
 assert.deepEqual(errors,[])
 console.log('Voice mobile PASS')
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
