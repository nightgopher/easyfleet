// Standalone mobile regression. Static workbench and fake Multica only.
const {chromium}=require('playwright')
const assert=require('node:assert/strict')
const fs=require('node:fs')
const path=require('node:path')
;(async()=>{
 const browser=await chromium.launch({channel:'chrome'})
 try{
  const page=await browser.newPage({viewport:{width:360,height:800},isMobile:true,hasTouch:true,serviceWorkers:'block',acceptDownloads:true})
  const origin='https://multica.test',filename='EasyFleet-Mac-Offline.zip',id='aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee'
  const zip=Buffer.from('504b0506'+'00'.repeat(18),'hex')
  const link=origin+'/api/attachments/'+id+'/download'
  const messages=[{role:'assistant',content:'[普通下载链接]('+link+')',created_at:'2026-12-01T00:00:00Z',attachments:[
    {filename,id,url:'https://other.test/invalid'},{filename:'超长文件名'.repeat(15)+'.pdf',id:'pdf-1'},
    {filename:'<img onerror="bad()">.txt',id:'../bad'},{filename:'无编号.csv'},{filename:'照片.png',id:'img1'}]}]
  const errors=[]
  page.on('pageerror',e=>errors.push(String(e)))
  let downloads=0
  await page.context().route('**/*',route=>{
    const url=new URL(route.request().url()),x=url.pathname
    if(url.href===link){
      downloads++
      return route.fulfill({contentType:'application/zip',headers:{'Content-Disposition':'attachment; filename="'+filename+'"'},body:zip})
    }
    if(url.hostname!=='preview.test')return route.abort()
    if(x==='/fleet-config.js')return route.fulfill({contentType:'text/javascript',body:'window.fleetApiOrigin="'+origin+'"'})
    if(x==='/connect.js')return route.fulfill({contentType:'text/javascript',body:'// mock API via dispatch'})
    if(!x.startsWith('/dispatch/')&&!x.startsWith('/api/'))return route.fulfill({path:path.join(__dirname,'../web',x==='/'?'index.html':x)})
    const json=({'/api/status':{Devices:[]},'/api/jobs':[], '/dispatch/me':{id:'u'},'/dispatch/workspaces':[{slug:'easyfleet',id:'w'}],
      '/dispatch/runtimes':[{id:'r',daemon_id:'mac',workspace_id:'w',owner_id:'u',status:'online',name:'Codex (Mac)',provider:'codex'}],
      '/dispatch/agents':[{id:'ag',workspace_id:'w',runtime_id:'r',permission_mode:'private',owner_id:'u'}],
      '/dispatch/chat/sessions':[{id:'a',agent_id:'ag',workspace_id:'w',creator_id:'u',title:'附件',status:'active'}],
      '/dispatch/chat/sessions/a/messages':messages,'/dispatch/projects':{projects:[]}})[x]||{}
    return route.fulfill({json})
  })
  await page.goto('https://preview.test/#agent/a')
  const card=page.locator('.reply a.fileLabel').first()
  await page.waitForSelector('.reply .fileLabel',{timeout:5000})
  assert.equal(await page.locator('.reply a.fileLabel').count(),2)
  assert.equal(await page.locator('.reply small.fileLabel').count(),2)
  assert.equal(await page.locator('.reply [onerror]').count(),0)
  assert.equal(await page.locator('.reply [data-photo=img1]').count(),1)
  assert.equal(await card.getAttribute('href'),link)
  assert.equal(downloads,0)
  for(const width of [320,360,390,1280]){
    await page.setViewportSize({width,height:800})
    assert.ok((await card.boundingBox()).height>=44)
    assert.ok(await page.locator('.reply').first().evaluate(el=>el.scrollWidth<=el.clientWidth+1))
  }
  await page.setViewportSize({width:360,height:800})
  for(const anchor of [card,page.getByRole('link',{name:'普通下载链接'})]){
    const [dl]=await Promise.all([page.waitForEvent('download',{timeout:5000}),anchor.tap()])
    assert.equal(dl.suggestedFilename(),filename)
    assert.deepEqual(fs.readFileSync(await dl.path()),zip)
  }
  assert.equal(downloads,2)
  assert.deepEqual(errors,[])
  console.log('Mobile file link and Markdown downloads passed')
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
