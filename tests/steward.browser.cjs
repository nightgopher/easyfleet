const {chromium}=require('playwright')
const path=require('node:path')
const assert=require('node:assert/strict')
;(async()=>{
 const browser=await chromium.launch({channel:'chrome'})
 try{
 for(const [kind,width,height] of [['mobile',390,844],['desktop',1280,800]]){
 const p=await browser.newPage({viewport:{width,height},locale:'zh-CN',colorScheme:'light',serviceWorkers:'block'})
 const root=process.env.WEB||path.resolve(__dirname,'../web')
 const me={workspace_id:'w',owner_id:'u'},rt={...me,id:'rt',daemon_id:'mac',name:'Codex (MacBook)',provider:'codex',status:'online'}
 const agent={...me,id:'ag',name:'Codex',permission_mode:'private',runtime_id:'rt',model:'gpt-test'}
 const projects=['EasyFleet','Quiet.md','项目看板'].map((title,i)=>({workspace_id:'w',id:'p'+i,title,creator_id:i?'other':'u',visibility:'private'}))
 const errors=[],sent=[],batches=[]
 p.on('pageerror',e=>errors.push(e.message))
 p.setDefaultTimeout(8000)
 await p.route('**/*',route=>{
  const req=route.request(),url=new URL(req.url()),x=url.pathname
  if(url.host!=='example.test')return route.abort()
  if(!x.startsWith('/api/')&&!x.startsWith('/dispatch/'))return route.fulfill({path:path.join(root,x==='/'?'index.html':x)})
  let result=({'/api/status':{Devices:[]},'/api/jobs':[], '/dispatch/me':{id:'u'},'/dispatch/workspaces':[{slug:'easyfleet',id:'w'}],
    '/dispatch/runtimes':[rt],'/dispatch/agents':[agent],'/dispatch/chat/sessions':[],'/dispatch/projects':{projects},
    '/dispatch/desk':{links:{},bindings:{}},'/dispatch/chat/pending-tasks':{tasks:[]},'/dispatch/threads':{}})[x]
  if(x==='/dispatch/steward'){
    const a=req.postDataJSON()
    assert.equal(a.owner,'u')
    if(a.action==='catalog')result={projects:projects.map((v,i)=>({...v,joined:i>0,context:'项目目录',version:'v',options:i===2?[]:[{name:'Codex (MacBook) · gpt-test',agent:agent.id,pin:'fixture'}]})),history:batches,draft:a.ticket?'来自飞书的调研':''}
    if(a.action==='start'){sent.push(a.batch);batches.unshift({...a.batch,at:1798300300});result={id:a.batch.id}}
    if(a.action==='status'){
     const b=batches.find(b=>b.id===a.batch.id)
     result={...b,lines:b.lines.map((l,i)=>({...l,state:i?'blocked':'done',session:i?'':'sid',result:i?'':'建议优先验证首次使用流程，把设备连接检查放在创建任务之前。'}))}
    }
  }
  return route.fulfill({json:result||{}})
 })
 await p.goto('https://example.test/#overview')
 await p.waitForSelector('#workNow h2')
 const capture=async stage=>{if(process.env.CAPTURE)await p.screenshot({path:'docs/ui/steward/'+kind+'-'+stage+'.png'})}
 await capture(process.env.BEFORE?'before':'after')
 if(process.env.BEFORE){await p.close();continue}
 await p.locator('.stewardEntry').click()
 await p.waitForSelector('[data-review]')
 assert.equal(await p.locator('[data-pick]:checked').count(),2)
 assert.equal(await p.locator('[data-pick]:disabled').count(),1)
 await p.fill('.stCompose textarea','调研同类产品的新思路，结合各自项目提出三项最值得做的改进。')
 assert.equal(await p.locator('.steward').evaluate(e=>e.scrollWidth>e.clientWidth+1),false)
 await p.locator('.stCompose textarea').blur()
 await capture('plan')
 await p.uncheck('[data-pick="p1"]')
 p.once('dialog',d=>d.accept('常用产品'))
 await p.click('[data-save]')
 await p.click('[data-all]')
 await p.selectOption('[data-group]','0')
 assert.equal(await p.locator('[data-pick]:checked').count(),1)
 await p.click('[data-all]')
 await p.click('[data-review]')
 assert.equal(sent.length,0)
 await p.click('[data-edit]')
 await p.click('[data-review]')
 await p.locator('[data-confirm]').evaluate(el=>{el.click();el.click()})
 await p.waitForSelector('[data-follow]')
 assert.equal(sent.length,1)
 assert.equal(sent[0].mode,'research')
 assert.deepEqual(sent[0].lines.map(x=>x.project),['p0','p1'])
 assert.equal(await p.locator('.stResults script').count(),0)
 await capture('results')
 await p.check('[data-follow]')
 await p.click('[data-next]')
 await p.fill('.stCompose textarea','按建议完善第一项')
 await p.selectOption('[data-mode]','develop')
 await p.click('[data-review]')
 await p.click('[data-confirm]')
 await p.waitForSelector('[data-follow]')
 assert.equal(sent[1].parent,sent[0].id)
 assert.equal(sent[1].lines.length,1)
 assert.equal(sent[1].mode,'develop')
 await p.click('.stHistory button:last-child')
 await p.waitForURL('**/#steward/'+sent[0].id)
 await p.goto('https://example.test/#steward/draft-ticket')
 await p.waitForSelector('.stCompose textarea')
 assert.equal(await p.inputValue('.stCompose textarea'),'来自飞书的调研')
 assert.equal(sent.length,2)
 assert.deepEqual(errors,[])
 await p.close()
 console.log(kind,'steward PASS')
 }
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
