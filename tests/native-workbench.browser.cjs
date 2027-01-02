// Both production binaries on private sockets. Synthetic identity service and
// worker protocol. No access to live accounts, models, or projects.
const {chromium}=require('playwright')
const fs=require('node:fs'),http=require('node:http'),path=require('node:path')
const {once}=require('node:events'),{spawn,execFileSync}=require('node:child_process')
const {setTimeout:delay}=require('node:timers/promises')
const assert=require('node:assert/strict')
const root=fs.realpathSync(fs.mkdtempSync('/tmp/ef-wb-'))
const state=root+'/state',socket=root+'/wb.sock',device=state+'/device-mac.sock'
const env={HOME:root,PATH:process.env.PATH,FLEET_NATIVE_SOCKET:state+'/control.sock',FLEET_NATIVE_PROJECTS:'pr',FLEET_NATIVE_OWNER:'u'}
const children=[],writes=[]
const sample='fixture/sample'
let user='u',model=sample,access='private',inference=0,attached=true
const preset=()=>({id:'ag',model,workspace_id:'w',runtime_id:'rt',permission_mode:'private',owner_id:'u'})
const runtime={id:'rt',name:'Pi (Mac)',owner_id:'u',workspace_id:'w',daemon_id:'mac',provider:'pi',status:'online'}
const legacy={id:'old',workspace_id:'w',agent_id:'ag',creator_id:'u',project_id:'pr',status:'active',title:'旧会话'}
const fixture=http.createServer((req,res)=>{
 const route=req.url.split('?')[0]
 if(route==='/v1/chat/completions'){
  let raw=''
  req.on('data',d=>raw+=d)
  req.on('end',()=>{
   const items=JSON.parse(raw).messages
   if(!JSON.stringify(items).includes('验收原生任务')){res.writeHead(400);res.end();return}
   inference++
   res.writeHead(200,{'Content-Type':'text/event-stream'})
   for(const [delta,finish_reason] of [[{role:'assistant',content:'Pi 完成验收'},null],[{},'stop']]){
    const chunk={id:'chatcmpl-demo',object:'chat.completion.chunk',model:'sample',choices:[{index:0,delta,finish_reason}]}
    res.write('data: '+JSON.stringify(chunk)+'\n\n')
   }
   res.end('data: [DONE]\n\n')
  })
  return
 }
 if(req.method!=='GET')writes.push(route)
 const body={'/api/me':{id:user},'/api/projects':{projects:[{id:'pr',title:'演示项目',creator_id:'u',visibility:access,workspace_id:'w'}]},
 '/api/chat/sessions':[legacy],'/api/chat/sessions/old':legacy,'/api/chat/pending-tasks':{tasks:[]},
 '/api/agents':[preset()],'/api/runtimes':[runtime],'/api/workspaces':[{slug:'easyfleet',id:'w'}],
 '/api/projects/pr/resources':{resources:(attached?['mac','mini','alice']:['mini','alice']).map(daemon_id=>({resource_type:'local_directory',resource_ref:{daemon_id,local_path:'/home/demo/Projects/example'}}))}}[route]
 if(!body)res.statusCode=404
 res.setHeader('Content-Type','application/json')
 res.end(JSON.stringify(body||{}))
})
async function start(file,args,ready){
 const c=spawn(file,args,{env,stdio:['ignore','ignore','inherit']})
 children.push(c)
 for(let i=0;i<200;i++){
  assert.equal(c.exitCode,null)
  if(fs.existsSync(ready))return c
  await delay(30)
 }
 throw Error('missing '+ready)
}
async function stop(c){
 if(c.exitCode===null&&c.signalCode===null){
  const end=once(c,'exit')
  c.kill('SIGTERM')
  await end
 }
}
function request(route,body,status=200,peer=false,csrf='ok'){
 const headers={Host:'fleet-integration','X-Fleet':'1',Origin:'https://api.test','X-CSRF-Token':csrf,Cookie:'multica_csrf=ok','Content-Type':'application/json'}
 return new Promise((resolve,reject)=>{
  const req=http.request({socketPath:peer?device:socket,path:(peer?'':'/_fleet/dispatch')+route,headers,method:body===undefined?'GET':'POST'},res=>{
   let raw=''
   res.on('data',d=>raw+=d)
   res.on('end',()=>{
    try{assert.equal(res.statusCode,status,route+' '+raw.slice(0,160));resolve(status===200?JSON.parse(raw):null)}catch(e){reject(e)}
   })
  })
  req.on('error',reject)
  req.end(JSON.stringify(body))
 })
}
async function runPi(){
 const {FLEET_TEST_AGENT_BIN:agent,FLEET_TEST_PI_BIN:pi,FLEET_TEST_LAYERFS_BIN:layer}=process.env
 const store=root+'/store',seed=root+'/seed',home=root+'/agent-home'
 for(const dir of [store,seed,home])fs.mkdirSync(dir,{mode:0o700})
 fs.writeFileSync(seed+'/file','original')
 for(const args of [['home','init'],['store','create','fleet'],['project','init','fleet/demo',seed]])
  execFileSync(layer,[...args,'--json'],{cwd:root,env:{...env,LAYERFS_ROOT:store,LAYERFS_CALLER:'easyfleet'}})
 fs.writeFileSync(root+'/layer.json',JSON.stringify({binary:layer,root:store,mode:'export',projects:{pr:{project:'fleet/demo',path:seed}}}))
 fs.mkdirSync(home+'/.pi/agent',{recursive:true})
 const provider={baseUrl:'http://127.0.0.1:'+fixture.address().port+'/v1',api:'openai-completions',apiKey:'fixture',models:[{id:'sample'}]}
 fs.writeFileSync(home+'/.pi/agent/models.json',JSON.stringify({providers:{fixture:provider}}))
 const draft=await request('/chat/sessions',{agent_id:'ag',project_id:'pr',title:'原生 Pi'})
 const send='/chat/sessions/'+draft.id+'/messages'
 for(const content of ['验收原生任务','续聊']){
  await request(send,{content})
  const worker=spawn(agent,['-once','-queue',device,'-provider','pi','-pi',pi,'-model',sample,'-home',home,'-project','pr','-timeout','30s'],
    {cwd:root,env:{HOME:root,PATH:process.env.PATH,FLEET_LAYERFS_CONFIG:root+'/layer.json'},stdio:'inherit'})
  children.push(worker)
  assert.equal((await once(worker,'exit'))[0],0)
  const rows=await request(send)
  assert.equal(rows.at(-1).content,'Pi 完成验收',JSON.stringify(rows.at(-1)))
  assert.equal(rows.at(-1).failure_reason,'')
 }
 assert.equal(inference,2)
 assert.equal(fs.readFileSync(seed+'/file','utf8'),'original')
 console.log('Pi CLI, LayerFS and native gateway resume passed')
}
;(async()=>{
 let browser
 try{
  fixture.listen(0,'127.0.0.1')
  await once(fixture,'listening')
  fs.writeFileSync(root+'/routes.json',JSON.stringify(Object.fromEntries(['mac','mini','alice'].map(id=>[id,{slots:2,projects:{pr:['pi']},models:{pi:sample}}]))))
  const server=await start(process.env.FLEET_TEST_SERVER_BIN,['-dir',state,'-config',root+'/routes.json','serve'],device)
  const gatewayArgs=['-socket',socket,'-multica','http://127.0.0.1:'+fixture.address().port,'-api-origin','https://api.test','-ui-origin','https://preview.test']
  env.FLEET_ORCA_ROUTES=root+'/orca.json'
  fs.writeFileSync(env.FLEET_ORCA_ROUTES,JSON.stringify([{project:'pr',agent:'ag',provider:'pi',device:'mac',model:sample,path:'/home/demo/Projects/example'}]))
  const gateway=await start(process.env.FLEET_TEST_GATEWAY_BIN,gatewayArgs,socket)
  const draft={agent_id:'ag',project_id:'pr',title:'看板接管验收'}
  const create='/chat/sessions'
  await request(create,draft,403,false,'bad')
  access='public';await request(create,draft,403);access='private'
  model='other';await request(create,draft,409);model=sample
  const chat=await request(create,draft)
  assert(chat.native&&chat.id.startsWith('efc-'))
  const base=create+'/'+chat.id,send=base+'/messages'
  await request(create+'/old/messages',{content:'no'},409)
  await request(send,{content:'no',attachment_ids:['x']},422)
  await request(send,{content:'/ask read only'},422)
  user='stranger';await request(send,undefined,403);user='u'
  model='other';await request(send,{content:'no'},409);model=sample
  runtime.daemon_id='alice'
  await request(send,{content:'wrong machine'},409)
  runtime.daemon_id='mac'
  attached=false
  await request(send,{content:'detached'},409)
  await request(create,draft,409)
  attached=true
  const list=await request(create+'?status=active')
  assert.equal(list.find(c=>c.id==='old').read_only,true)
  const body={content:'第一轮',submission_id:'turn-first'}
  const first=await request(send,body)
  assert.deepEqual(await request(send,body),first)
  const lease='a'.repeat(48)
  const task=await request('/claim',{lease,project:'pr',provider:'pi',model:sample},200,true)
  assert.equal(task.id,first.task_id)
  assert.equal(task.device,'mac')
  assert.match(task.prompt,/第一轮/)
  const report=(number,type,extras={})=>request('/report',{id:task.id,lease,number,event:{session:chat.id,provider:'pi',type,...extras}},200,true)
  await report(1,'delta',{text:'看板正在执行'})
  await request('/tasks/'+task.id+'/cancel?expected_status=queued&chat_session_id='+chat.id+'&queue_action=remove',{},409)
  assert.equal((await request('/chat/pending-tasks')).tasks[0].chat_session_id,chat.id)
  browser=await chromium.launch({channel:'chrome'})
  const p=await browser.newPage({serviceWorkers:'block'})
  p.setDefaultTimeout(9000)
  const errors=[]
  p.on('pageerror',e=>errors.push(String(e)))
  await p.route('**/*',async route=>{
   const req=route.request(),url=new URL(req.url()),x=url.pathname
   if(url.hostname!=='preview.test')return route.abort()
   if(!x.startsWith('/dispatch/')&&!x.startsWith('/api/'))return route.fulfill({path:path.join(__dirname,'../web',x==='/'?'index.html':x)})
   let value=({'/api/status':{Devices:[]},'/api/jobs':[], '/dispatch/routing':{serverContext:true,hosts:{mac:{os:'mac',bound:true}},terms:[]}})[x]
   if(/^\/dispatch\/(me|projects|agents|workspaces|runtimes|chat|tasks)(\/|$)/.test(x)){
    try{value=await request(x.slice(9)+url.search,req.method()==='POST'?req.postDataJSON():undefined)}
    catch(e){errors.push(String(e));return route.abort()}
   }
   return route.fulfill({json:value||{}})
  })
  await p.goto('https://preview.test/#agent/'+chat.id)
  await p.waitForSelector('#stopTurn')
  await p.getByText('看板正在执行',{exact:true}).first().waitFor()
  await p.fill('#prompt','第二轮')
  await p.press('#prompt','Enter')
  await p.waitForSelector('[data-queued]')
  await p.reload()
  await p.click('[data-queue-op=remove]')
  await p.waitForSelector('#turnQueue',{state:'hidden'})
  await report(2,'message',{text:'执行完成'})
  await report(3,'completed',{branch:'b',checkpoint:'c'})
  await p.waitForSelector('#stopTurn',{state:'hidden'})
  assert.equal(await p.locator('#messages .bubble').getByText('执行完成',{exact:true}).count()||await p.getByText('执行完成',{exact:true}).count(),1)
  await p.fill('#prompt','继续上一轮')
  await p.press('#prompt','Enter')
  await p.waitForSelector('#stopTurn')
  const head=await request(base+'/pending-task')
  assert.notEqual(head.task_id,first.task_id)
  await request('/tasks/'+head.task_id+'/cancel',{})
  assert.equal((await request(base+'/pending-task')).task_id,undefined)
  assert.deepEqual(errors,[])
  const oc=await request(create,{...draft,fleet_orca_text:true})
  assert(oc.orca&&oc.id.startsWith('efc-orca-'))
  const ocSend=create+'/'+oc.id+'/messages'
  await request(ocSend,{content:'/layerfs no'},422)
  const ocTurn=await request(ocSend,{content:'orca'})
  assert(ocTurn.task_id.startsWith('eft-'))
  await p.goto('https://preview.test/#agent/'+oc.id)
  await p.reload()
  await p.waitForSelector('#stopTurn')
  await p.locator('#messages').getByText(/Pi · Orca · fixture/).first().waitFor()
  assert.deepEqual(errors,[])
  await browser.close();browser=null
  await request('/tasks/'+ocTurn.task_id+'/cancel',{})
  if(process.env.FLEET_TEST_PI_BIN)await runPi()
  fs.writeFileSync(env.FLEET_ORCA_ROUTES,'[]')
  await request(ocSend,{content:'withdrawn'},409)
  assert((await request(create)).find(s=>s.id===oc.id).read_only)
  await stop(gateway)
  env.FLEET_NATIVE_PROJECTS=''
  if(fs.existsSync(socket))fs.unlinkSync(socket)
  await start(process.env.FLEET_TEST_GATEWAY_BIN,gatewayArgs,socket)
  await request(send,{content:'no'},409)
  assert((await request(send)).some(m=>m.content==='执行完成'))
  assert.deepEqual(writes,[])
  await stop(server)
  await request(send,undefined,503)
  assert.equal((await request(create+'?status=active'))[0].id,'old')
  await request('/chat/pending-tasks',undefined,503)
  console.log('native workbench browser and rollback passed')
 }finally{
  await browser?.close()
  for(const c of children.reverse())await stop(c)
  fixture.close()
  fs.rmSync(root,{recursive:true,force:true})
 }
})().catch(e=>{console.error(e);process.exitCode=1})
