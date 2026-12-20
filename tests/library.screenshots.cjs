// Run once before editing and once after. No live accounts or network requests.
const {chromium}=require('playwright')
const path=require('node:path')
const fs=require('node:fs')
const assert=require('node:assert/strict')
const [output,version,base]=process.argv.slice(2)
if(!output||!['before','after'].includes(version))throw Error('Usage: node tests/library.screenshots.cjs <directory> before|after [web-directory]')
const doc=`# 项目协作约定

这份指南帮助新成员找到项目资料、确认工作范围，并在提交前检查实际效果。

## 开始工作

- 先阅读项目说明，确认要解决的问题和验收方式。
- 需要了解历史决策时，搜索当前项目的关键词，按需阅读相关章节。
- 修改共享内容前，检查是否有其他成员正在编辑同一份文档。

## 提交前检查

在桌面和手机上分别打开阅读页。确认文字、表格和长标题能正常显示，切换目录后仍能找到刚才阅读的段落。

### 记录调整

将调整前后的截图放在一起，标注使用场景、变化和仍需验证的部分。`
const rows=['AGENTS','项目说明','发布流程','常见问题'].map((title,id)=>({id:'d'+id,title,path:'示例库/项目指南/'+title+'.md',modified:'2026-12-16 10:00'}))
const data={
 '/api/status':{Devices:[]},'/api/jobs':[], '/dispatch/me':{id:'demo'},
 '/dispatch/workspaces':[{slug:'easyfleet',id:'w'}],'/dispatch/runtimes':[],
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
   if(x==='/dispatch/library')return route.fulfill({json:{product:req.postDataJSON().id?{text:doc,rev:'demo-01'}:{rows}}})
   if(x.startsWith('/dispatch/')||x.startsWith('/api/'))return route.fulfill({json:data[x]||{}})
   const file=x==='/'?'index.html':x.slice(1)
   return route.fulfill({path:path.join(base||path.join(__dirname,'../web'),file)})
  })
  await page.goto('https://example.test/#library')
  await page.click('.qrList summary')
  await page.click('[data-doc=d0]')
  await page.waitForSelector('.qrContent article h1')
  await page.evaluate(()=>document.fonts.ready)
  const bounds=await page.locator('.qrContent article h1').boundingBox()
  assert(bounds.width>0&&bounds.y<height)
  console.log(name,version,'heading',Math.round(bounds.y),'width',Math.round(bounds.width))
  await page.screenshot({path:path.join(output,name+'-'+version+'.png'),animations:'disabled'})
  await page.close()
 }
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
