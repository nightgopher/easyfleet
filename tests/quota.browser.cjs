const {chromium}=require('playwright')
const assert=require('node:assert/strict')
const path=require('node:path')
;(async()=>{
 const browser=await chromium.launch({channel:'chrome'})
 try{
 for(const width of [320,390,1440]){
 const p=await browser.newPage({viewport:{width,height:840},serviceWorkers:'block'})
 p.setDefaultTimeout(4000)
 let fail=false
 await p.route('**/*',async route=>{
 const x=new URL(route.request().url()).pathname
 if(x==='/api/quota')return fail?route.fulfill({status:503}):route.fulfill({json:{cards:[{Provider:'智谱 Z.ai',Windows:[{Label:'MCP 月度',Remaining:0},{Label:'5 小时',Remaining:98,Reset:'2099-01-01T12:00:00Z'}]}]}})
 if(x.startsWith('/api/')||x.startsWith('/dispatch/'))return route.fulfill({json:x==='/api/status'?{Devices:[],GeneratedAt:new Date()}:[]})
 return route.fulfill({path:path.join(__dirname,'../web',x==='/'?'index.html':x)})
 })
 await p.goto('http://localhost/#overview')
 await p.waitForSelector('#quota progress')
 assert.match(await p.innerText('#quota'),/0%/)
 assert.match(await p.innerText('#quota'),/Codex 暂无/)
 assert(await p.evaluate(()=>{const x=document.querySelector('#quota');return x.scrollWidth<=x.clientWidth&&x.getBoundingClientRect().right<=innerWidth}))
 fail=true;await p.click('[data-quota]');await p.waitForSelector('text=读取失败 · 上次记录')
 console.log(width,'ok')
 await p.close()
 }
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
