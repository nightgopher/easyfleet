const {chromium}=require('playwright')
const assert=require('node:assert/strict')
const path=require('node:path')
;(async()=>{
 const browser=await chromium.launch({channel:'chrome'})
 try{
 const p=await browser.newPage({serviceWorkers:'block'})
 p.setDefaultTimeout(5000)
 const errors=[],writes=[]
 p.on('pageerror',e=>errors.push(String(e)))
 const rs=['Source','Alice'].map(name=>({id:name,daemon_id:name,workspace_id:'w',owner_id:'u',status:'online',name:'Codex ('+name+')',provider:'codex'}))
 const refs=[{daemon_id:'Source',local_path:'/home/Source/Projects/test'}]
 let mode='match',clones=0
 await p.route('**/*',async route=>{
   const req=route.request(),x=new URL(req.url()).pathname,body=req.postDataJSON()
   if(!x.startsWith('/dispatch/')&&!x.startsWith('/api/'))return route.fulfill({path:path.join(__dirname,'../web',x==='/'?'index.html':x)})
   let data=({'/api/status':{Devices:[]},'/api/jobs':[], '/dispatch/me':{id:'u'},'/dispatch/workspaces':[{slug:'easyfleet',id:'w'}],'/dispatch/runtimes':rs,'/dispatch/agents':[],'/dispatch/chat/sessions':[],'/dispatch/projects':{projects:[{title:'Test',visibility:'private',workspace_id:'w',id:'pr'}]},'/dispatch/projects/pr/resources':{resources:refs.map(resource_ref=>({resource_type:'local_directory',resource_ref}))},'/dispatch/threads':{}})[x]||{}
   if(x.endsWith('/models'))data={status:'completed',models:[{id:'example'}]}
   if(x.endsWith('/folders')){
     const {daemon,parts,op}=body
     data={names:['Projects'],path:'/home/'+daemon+'/'+parts.join('/'),git:{kind:'git',repo:'r',head:'123456789',branch:'main',dirty:mode==='dirty'&&daemon==='Alice'}}
     if(op==='find'){
       if(mode==='slow')await new Promise(resolve=>setTimeout(resolve,450))
       data={status:'searched',matches:['missing','nested','occupied','wrong'].includes(mode)?[]:mode==='multiple'?[['Projects','a'],['Projects','b']]:[['Projects','other']]}
     }
     if(op==='origin')data={url:'https://github.com/team/test.git'}
     if(body.inspect&&daemon==='Alice'&&parts.at(-1)==='test'){
       if((mode==='missing'&&clones===1)||(mode==='occupied'&&!clones))return route.fulfill({status:404,json:{}})
       if(mode==='wrong')data.git.repo='unrelated'
     }
     if(op==='clone'){clones++;data={status:mode==='occupied'?'occupied':'cloned'}}
   }
   if(x.endsWith('/resources')&&body){writes.push(body.resource_ref);refs.push(body.resource_ref);data={id:'done'}}
   await route.fulfill({json:data})
 })
 await p.goto('https://preview.test/#agent')
 await p.selectOption('#machine','Source')
 await p.selectOption('#project','pr')
 await p.fill('#prompt','keep me')
 const change=async next=>{
   mode=next
   await p.selectOption('#machine','Alice')
 }
 const show=text=>p.waitForFunction(text=>document.querySelector('#feedback').textContent.includes(text),text)
 await change('slow');await p.selectOption('#machine','Source')
 await p.waitForTimeout(600);assert.equal(writes.length,0)
 await change('multiple');await show('多个副本');assert.equal(writes.length,0)
 await p.selectOption('#machine','Source')
 await change('dirty');await show('确认关联此版本');assert.equal(writes.length,0)
 await p.selectOption('#machine','Source')
 await change('match');await show('原目录执行 · /home/Alice/Projects/other')
 assert.equal(writes.length,1);assert.equal(clones,0)
 refs.pop()
 await p.selectOption('#project','')
 await p.selectOption('#machine','Source')
 await p.selectOption('#project','pr')
 const reset=async()=>{
   refs.pop()
   await p.selectOption('#project','')
   await p.selectOption('#machine','Source')
   await p.selectOption('#project','pr')
 }
 await change('wrong');await show('远端仓库不同')
 assert.equal(writes.length,1);assert.equal(clones,0)
 await p.selectOption('#machine','Source')
 await change('nested');await show('原目录执行 · /home/Alice/Projects/test')
 assert.equal(writes.length,2);assert.equal(clones,0)
 await reset()
 await change('occupied');await show('一键克隆并关联')
 await p.click('#feedback button:has-text("一键克隆并关联")')
 await show('原目录执行 · /home/Alice/Projects/test')
 assert.equal(writes.length,3);assert.equal(clones,1)
 await reset()
 await change('missing');await show('一键克隆并关联')
 assert.equal(clones,1)
 await p.click('#feedback button:has-text("一键克隆并关联")')
 await show('原目录执行 · /home/Alice/Projects/test')
 assert.equal(writes.length,4);assert.equal(clones,2)
 assert.equal(await p.inputValue('#prompt'),'keep me')
 assert.deepEqual(errors,[])
 console.log('PASS: stale switch, duplicate, dirty, renamed, nested, occupied, wrong origin, explicit clone and draft retention')
 }finally{await browser.close()}
})()
