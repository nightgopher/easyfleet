// Standalone Chromium test. All dispatch calls go to synthetic sessions.
const {chromium}=require('playwright')
const assert=require('node:assert/strict')
const path=require('node:path')
;(async()=>{
 const browser=await chromium.launch({channel:'chrome'})
 try{
 const p=await browser.newPage({serviceWorkers:'block',viewport:{width:1360,height:810}})
 p.setDefaultTimeout(4200)
 const errors=[],sent=[],created=[]
 p.on('pageerror',e=>errors.push(e.message))
 const owner={workspace_id:'w',owner_id:'u'}
 const tools=['Mac','Mini','Mac'].map((name,i)=>({...owner,name:'Tool ('+name+')',id:'r'+i,provider:i===2?'pi':'codex',daemon_id:name,status:'online'}))
 const agents=tools.map((r,i)=>({...owner,permission_mode:'private',runtime_id:r.id,id:'a'+i,model:'sample',thinking_level:'high'}))
 const base={workspace_id:'w',creator_id:'u',status:'active'}
 const sessions=['old','latest','mini','project','expert'].map((id,i)=>({...base,id,title:id==='expert'?'〔专家〕产品':id,agent_id:'a'+[2,0,1,0,0][i],created_at:'2026-01-0'+(i+1),project_id:id==='project'?'pr':null}))
 const msgs=Object.fromEntries(sessions.map(s=>[s.id,[{role:'user',content:'history-'+s.id,created_at:s.created_at}]]))
 let running=''
 await p.route('**/*',async route=>{
   const req=route.request(),url=new URL(req.url()),x=url.pathname
   if(url.host!=='example.test')return route.abort()
   if(!x.startsWith('/api/')&&!x.startsWith('/dispatch/'))return route.fulfill({path:path.join(__dirname,'../web',x==='/'?'index.html':x)})
   const body=req.postDataJSON()
   let value=({'/api/status':{Devices:[]},'/api/jobs':[],
    '/dispatch/me':{id:'u'},'/dispatch/workspaces':[{slug:'easyfleet',id:'w'}],
    '/dispatch/runtimes':tools,'/dispatch/agents':agents,'/dispatch/chat/sessions':sessions,
    '/dispatch/projects':{projects:[{id:'pr',title:'Project',workspace_id:'w'}]},'/dispatch/threads':{},
    '/dispatch/chat/pending-tasks':{tasks:[]}
   })[x]||{}
   if(x.endsWith('/models'))value={status:'completed',models:[{id:'sample',thinking:{supported_levels:[{value:'high'}]}}]}
   const k=x.split('/')[4]
   if(x.endsWith('/pending-task')&&k===running)value={task_id:'running',supports_queue:true,queued_tasks:[{task_id:'q',content:'queued'}]}
   if(x==='/dispatch/chat/sessions'&&body){
     created.push(body)
     value={...base,...body,id:'fresh'+created.length,created_at:new Date().toISOString()}
     sessions.push(value);msgs[value.id]=[]
   }
   if(x.endsWith('/messages')){
     if(body){sent.push([k,body.content]);msgs[k].push({role:'user',content:body.content,created_at:new Date().toISOString()});value={task_id:'sent'}}
     else value=msgs[k]
   }
   await route.fulfill({json:value})
 })
 await p.goto('http://example.test/#agent/latest')
 await p.waitForSelector('#clearTemp:enabled')
 const row=id=>'#recent [data-session="'+id+'"]'
 for(const id of ['latest','project','mini','expert'])assert.equal(await p.locator(row(id)).count(),1)
 assert.equal(await p.locator(row('old')).count(),0)
 await p.click('#archiveToggle')
 await p.waitForSelector(row('old'))
 await p.click('#archiveToggle')
 await p.goto('http://example.test/#agent')
 await p.selectOption('#machine','Mac')
 await p.fill('#prompt','follow')
 await p.click('#submitTask')
 await p.waitForSelector('#clearTemp:enabled')
 assert.deepEqual(sent,[['latest','follow']])
 assert.equal(created.length,0)
 running='latest'
 await p.fill('#prompt','/clear')
 await p.click('#submitTask')
 await p.waitForSelector('#toast:has-text("排队")')
 assert.equal(created.length,0)
 running=''
 await p.reload()
 await p.waitForSelector('#clearTemp:enabled')
 await p.fill('#prompt','/clear')
 await p.press('#prompt','Enter')
 await p.waitForURL('**/#agent/fresh1')
 await p.waitForSelector('#clearTemp:enabled')
 assert.deepEqual(created.map(c=>c.agent_id),['a0'])
 assert.equal(sent.length,1)
 assert.doesNotMatch(await p.innerText('#messages'),/history|follow/)
 await p.reload()
 await p.waitForSelector('#clearTemp:enabled')
 assert.equal(await p.locator(row('latest')).count(),0)
 await p.click('#archiveToggle')
 for(const id of ['latest','old'])await p.waitForSelector(row(id))
 await p.click('#archiveToggle')
 await p.fill('#prompt','new')
 await p.click('#submitTask')
 await p.waitForSelector('#messages article')
 assert.deepEqual(sent.at(-1),['fresh1','new'])
 await p.setViewportSize({width:390,height:800})
 await p.click('#mobileSettings')
 await p.click('#clearTemp')
 await p.waitForURL('**/#agent/fresh2')
 await p.goto('http://example.test/#agent/project')
 await p.waitForSelector('#messages article')
 assert.equal(await p.locator('#clearTemp').count(),0)
 assert.equal(created.length,2)
 assert.equal(sent.length,2)
 assert.deepEqual(errors,[])
 console.log('PASS single temporary device slot, archives, reuse, queue, /clear, reload, mobile and project isolation')
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
