// Run once before editing and once after. No live accounts or network requests.
const {chromium}=require('playwright')
const path=require('node:path')
const fs=require('node:fs')
const assert=require('node:assert/strict')
const [output,version,base]=process.argv.slice(2)
if(!output||!['before','after'].includes(version))throw Error('Usage: node tests/search.browser.cjs <directory> before|after [web-directory]')
const doc='在同一窗口尺寸下对比调整前后的界面，检查可读性和操作路径。'
const title='Easy 系列前端设计规范'
const results=[{id:'d0',title,path:'示例库/设计指南.md',snippet:doc}]
const data={
 '/dispatch/knowledge':{version:0,docs:[]},'/api/status':{Devices:[]},'/api/jobs':[], '/dispatch/me':{id:'demo'},
 '/dispatch/workspaces':[{slug:'easyfleet',id:'w'}],'/dispatch/runtimes':[{id:'pi',name:'Pi (Device)',workspace_id:'w',owner_id:'demo',daemon_id:'d',status:'online',provider:'pi'}],'/dispatch/routing':{hosts:{d:{os:'mac',bound:false}},terms:['macos']},
 '/dispatch/agents':[],'/dispatch/chat/sessions':[],'/dispatch/threads':{},
 '/dispatch/projects':{projects:['设计规范','帮助中心'].map(title=>({id:title,title,workspace_id:'w',creator_id:'demo',visibility:'private'}))}
}
;(async()=>{
 fs.mkdirSync(output,{recursive:true})
 const browser=await chromium.launch({channel:'chrome'})
 try{
 for(const [name,width,height] of [['desktop',1280,800],['mobile',390,844]]){
  const page=await browser.newPage({viewport:{width,height},serviceWorkers:'block',colorScheme:'light',locale:'zh-CN'})
  page.setDefaultTimeout(6000)
  await page.clock.setFixedTime(new Date('2026-12-16T10:00:00Z'))
  await page.addInitScript(()=>localStorage.setItem('easyfleet.expandedNav','true'))
  await page.route('**/*',route=>{
   const req=route.request(),url=new URL(req.url()),x=url.pathname
   if(url.host!=='example.test')return route.abort()
   if(x==='/dispatch/library')return route.fulfill({json:{product:req.postDataJSON().id?{text:doc,rev:'demo-01'}:{results,hybrid:true}}})
   if(x.startsWith('/dispatch/')||x.startsWith('/api/'))return route.fulfill({json:data[x]||{}})
   const file=x==='/'?'index.html':x.slice(1)
   return route.fulfill({path:path.join(base||path.join(__dirname,'../web'),file)})
  })
  await page.goto('https://example.test/#agent')
  await page.waitForSelector('#project option[value=设计规范]',{state:'attached'})
  await page.selectOption('#project','设计规范',{force:true})
  await page.click('#citeKnowledge')
  await page.fill('[aria-label="搜索项目知识"]',title)
  if(version==='after')await page.waitForSelector('.quietHit')
  await page.screenshot({path:path.join(output,name+'-'+version+'.png'),animations:'disabled'})
  if(version==='after'){
    await page.click('.quietHit')
    const box=page.locator('.libraryPane input[type=checkbox]')
    assert.equal(await box.isChecked(),false)
    await box.check()
    await page.fill('[aria-label="搜索项目知识"]','')
    await page.click('.libraryPane .primary')
    assert.equal(await page.textContent('#citeKnowledge'),'引用 1')
    await page.click('#citeKnowledge')
    assert(await box.isChecked())
    await box.uncheck()
    await page.click('.libraryPane .primary')
    assert.equal(await page.textContent('#citeKnowledge'),'知识')
  }
  console.log(name,version,'ok')
  await page.close()
 }
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
