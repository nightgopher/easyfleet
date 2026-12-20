const {chromium}=require('playwright')
const path=require('node:path')
const assert=require('node:assert/strict')
;(async()=>{
 const browser=await chromium.launch({channel:'chrome'})
 try{
 const p=await browser.newPage({serviceWorkers:'block',viewport:{width:1440,height:850}})
 p.setDefaultTimeout(4500)
 const errors=[],requests=[]
 p.on('pageerror',e=>errors.push(e.message))
 await p.route('**/*',async route=>{
   const req=route.request(),url=new URL(req.url()),x=url.pathname
   if(url.host!=='example.test')return route.abort()
   if(!x.startsWith('/api/')&&!x.startsWith('/dispatch/'))return route.fulfill({path:path.join(__dirname,'../web',x==='/'?'index.html':x)})
   const body=req.postDataJSON()
   const value={
    '/api/status':{Devices:[]},'/api/jobs':[],
    '/dispatch/me':{id:'u'},'/dispatch/workspaces':[{slug:'easyfleet',id:'w'}],
    '/dispatch/runtimes':[{id:'pi',workspace_id:'w',owner_id:'u',daemon_id:'d',status:'online',provider:'pi',name:'Pi (Device)'}],
    '/dispatch/agents':[],'/dispatch/chat/sessions':[],
    '/dispatch/projects':{projects:[{id:'one',title:'项目一',workspace_id:'w',creator_id:'u',visibility:'private'}]},
    '/dispatch/projects/one/resources':{resources:[]}
   }
   if(x==='/dispatch/library'){
     requests.push(body)
     return route.fulfill({json:{product:body.id?{text:'## 说明\n\n域名记录\n\n不应发送',rev:'v1'}:body.query?{matches:{doc:'域名记录'}}:
       {rows:[{id:'doc',path:'personal-vault/笔记/记录.md',title:'记录',modified:'2026-12-16'}]}}})
   }
   return route.fulfill({json:value[x]||{}})
 })
 await p.goto('http://example.test/#library')
 await p.click('.qrList summary')
 assert.deepEqual(requests,[{}])
 await p.fill('#qrSearch','域名')
 await p.click('.qrList mark')
 await p.waitForSelector('.qrContent mark')
 assert.equal(await p.isVisible('#sidebar'),false)
 assert.equal(await p.locator('.qrContent h1').count(),1)
 await p.click('#qrFocus')
 assert.equal(await p.isVisible('.qrIndex'),false)
 await p.click('#qrFocus')
 await p.click('#qrStar')
 await p.click('#qrInfo')
 await p.selectOption('#qrProject','one')
 await p.click('[data-tab=stars]')
 await p.locator('.qrContent article p').first().evaluate(el=>window.getSelection().selectAllChildren(el))
 await p.click('#qrCite')
 await p.waitForSelector('#prompt')
 assert.equal(await p.isVisible('#sidebar'),true)
 assert.equal(await p.inputValue('#project'),'one')
 assert.match(await p.inputValue('#prompt'),/域名记录/)
 assert.doesNotMatch(await p.inputValue('#prompt'),/不应发送/)
 await p.setViewportSize({width:390,height:800})
 await p.goto('http://example.test/#library')
 await p.click('[data-tab=stars]')
 await p.click('[data-doc=doc]')
 await p.waitForSelector('#qrStar')
 assert.equal(await p.inputValue('#qrProject'),'one')
 await p.click('.qrBack')
 await p.click('[data-tab=recent]')
 await p.waitForSelector('[data-doc=doc]')
 assert.deepEqual(errors,[])
 console.log('PASS Quiet search, highlights, project, selected citation, favorites, mobile reading')
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
