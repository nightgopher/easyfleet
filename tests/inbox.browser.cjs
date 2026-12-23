const {chromium}=require('playwright')
const assert=require('node:assert/strict')
const path=require('node:path')
;(async()=>{
 const browser=await chromium.launch({channel:'chrome'})
 try{
 const p=await browser.newPage({serviceWorkers:'block',viewport:{width:1220,height:800}})
 p.setDefaultTimeout(4000)
 const sent=[],actions=[],expertCalls=[]
 const item={phase:'ready',kind:'p2p',name:'小林',sender:'小林',chat:'oc_demo',who:'ou_demo',
   text:'下午评审的材料准备好了吗？',draft:'我先核对一下最新版本，确认后把链接发你。',created:Math.floor(Date.now()/1000)}
 const state={configured:true,enabled:false,node:'alice-mbp',assistantNotice:'',appName:'测试助手',model:'测试模型',last:item.created,count:2,items:[
   {...item,id:'a',token:'first'},
   {...item,id:'b',token:'second',kind:'group',name:'产品协作群',sender:'小陈',text:'@我 今天的联调有哪些问题需要一起看？',draft:'我整理一下待确认的问题，发到群里一起看。'}
 ]}
 const errors=[]
 p.on('pageerror',e=>errors.push(String(e)))
 await p.route('**/*',async route=>{
  const req=route.request(),url=new URL(req.url()),x=url.pathname
  if(url.hostname!=='preview.test') return route.abort()
  if(!x.startsWith('/dispatch/')&&!x.startsWith('/api/'))return route.fulfill({path:path.join(__dirname,'../web',x==='/'?'index.html':x)})
  const body=req.postDataJSON()
  let value=({'/api/status':{GeneratedAt:new Date(),Devices:[],Alerts:[]},'/api/jobs':[], '/dispatch/me':{id:'u'},'/dispatch/workspaces':[{slug:'easyfleet',id:'w'}],'/dispatch/runtimes':[{name:'Fleet Product (Mac)',id:'r',profile_id:'x',daemon_id:'mac',workspace_id:'w',owner_id:'u',provider:'pi',status:'online'}],'/dispatch/agents':[],'/dispatch/chat/sessions':[],'/dispatch/projects':{projects:[{title:'测试工程',creator_id:'u',visibility:'private',workspace_id:'w',id:'pr'}]}})[x]||{}
  if(x==='/dispatch/knowledge')value={docs:[{title:'示例依据',text:'只供核对的联调记录'}]}
  if(x==='/dispatch/meetings')value={roles:[
    {id:'product',name:'产品专家',badge:'产品',prompt:'梳理业务需求，区分已确认决策和假设，明确验收条件。'},
    {id:'meeting',name:'会议专家',badge:'会议',prompt:'整理会议事实、分歧和待办，区分发言与决定，注明依据。',meeting:true},
    {id:'ux',name:'UI/UX 专家',badge:'体验',prompt:'从用户目标出发审查流程、信息层级、无障碍和移动端体验。'},
    {id:'qa',name:'QA 专家',badge:'测试',prompt:'设计可复现的测试用例，覆盖边界、失败路径和回归风险。'}
  ].map(r=>({...r,runtime:'mini',sources:[]}))}
  if(body?.action==='expert-factory'){
    expertCalls.push(body)
    value=body.create?{review:{id:'reviewdemo',project:'pr'}}:{missing:true}
  }
  if(body?.action==='experts')value.roles.push({id:'reviewdemo',name:'验收',badge:'验收',prompt:'复核',project:'pr',runtime:'mini',sources:[]})
  if(body?.action==='expert-read')value={phase:'done',messages:[]}
  if(body?.action==='expert-chat')throw Error('不得自动发送给专家')
  if(body?.action?.startsWith('inbox-')){
    actions.push(body)
    if(body.action==='inbox-targets')return route.fulfill({json:{targets:[item,{kind:'group',chat:'oc_team',name:'产品协作群'}]}})
    if(body.action==='inbox-history')return route.fulfill({json:{cursor:body.cursor?'':'prev',messages:[
      {time:'2026-12-22 10:39',sender:'小陈',text:body.cursor?'更早的讨论':'附件是一期交付范围和验收指标。\n[图片] [图片]',url:'https://applink.feishu.cn/client/chat/open?openChatId=oc_team&position=44'},
      {time:'2026-12-22 10:36',sender:'小林',text:'请一起核对评审材料。',url:'javascript:bad()'}]}})
    if(body.action==='inbox-memory'){
      state.profiles=body.clear?{}:{[body.scope]:{...body,version:'new',members:{[body.who]:{role:body.role}}}}
      state.items[0].work=body.clear?{}:{expert:'交付专家',factory:'delivery',projectID:'pr',why:'会话绑定',sources:['联系人记忆','上文 2 条'],project:body.title,warning:'请核对进展'}
      state.items[0].token=body.clear?'':'updated'
      if(body.clear)Object.assign(state.items[0],{phase:'failed',draft:'',reason:'会话记忆已变更，请重新拟稿'})
    }
    if(body.action==='inbox-rule')state.rules={[body.scope]:body}
    if(body.action==='inbox-compose')state.items.unshift({...item,mid:'new_1',id:'c',token:'ccc',draft:body.text,format:'interactive',identity:'bot'})
    if(body.action==='inbox-enable')state.enabled=true
    if(body.action==='inbox-confirm'){
      sent.push(body)
      state.items[0].phase='sent'
      state.items[0].draft=body.text
    }
    if(body.action==='inbox-dismiss')state.items.pop()
    value=state.enabled?state:{...state,count:0,items:[]}
  }
  await route.fulfill({json:value})
 })
 await p.goto('http://preview.test/#roles')
 await p.waitForSelector('.expertCard')
 if(process.env.SHOTS)await p.screenshot({path:path.join(process.env.SHOTS,'after.png')})
 await p.click('[data-go="roles/inbox"]')
 await p.click('[data-act="enable"]')
 await p.waitForSelector('.inboxItem')
 assert.match(await p.locator('#inboxState').innerText(),/alice-mbp/)
 assert.equal(sent.length,0)
 if(process.env.SHOTS)await p.screenshot({path:path.join(process.env.SHOTS,'inbox.png')})
 await p.click('#inboxActions [data-act=history]')
 await p.selectOption('[aria-label="选择群聊"]','oc_team')
 await p.waitForSelector('[data-page=older]:visible')
 assert.equal(await p.locator('#inboxPanel a').count(),1)
 assert.match(await p.locator('#inboxPanel').innerText(),/验收指标/)
 if(process.env.SHOTS)await p.screenshot({path:path.join(process.env.SHOTS,'history.png')})
 await p.click('[data-page=older]')
 await p.waitForSelector('text=更早的讨论')
 assert.equal(actions.filter(x=>x.action==='inbox-history').at(-1).cursor,'prev')
 await p.click('#inboxPanel [data-act=close]')
 assert.equal(sent.length,0)
 await p.locator('textarea').first().fill('我先看下最新材料。')
 await p.click('[data-act=refresh]')
 await p.waitForTimeout(120)
 assert.equal(await p.locator('textarea').first().inputValue(),'我先看下最新材料。')
 await p.locator('[data-act=confirm]').first().evaluate(b=>{b.click();b.click()})
 await p.waitForFunction(()=>document.querySelectorAll('.inboxItem').length===1)
 assert.deepEqual(sent,[{action:'inbox-confirm',id:'a',token:'first',text:'我先看下最新材料。',format:'text',identity:'user'}])
 await p.setViewportSize({width:390,height:844})
 await p.waitForTimeout(250)
 assert(await p.evaluate(()=>document.querySelector('#view').scrollWidth<=document.querySelector('#view').clientWidth+1))
 if(process.env.SHOTS)await p.screenshot({path:path.join(process.env.SHOTS,'mobile.png')})
 await p.click('[data-act=dismiss]')
 await p.waitForSelector('.inboxEmpty')
 await p.click('[data-tab=done]')
 assert.match(await p.locator('#inboxRows').innerText(),/已发送/)
 state.items[0].phase='failed'
 state.items[0].reason='飞书权限不足（错误码 99991672）'
 await p.click('[data-tab=open]')
 await p.click('[data-act=refresh]')
 await p.waitForSelector('.inboxItem')
 assert.match(await p.locator('#inboxRows').innerText(),/99991672/)
 assert.match(await p.locator('#inboxState').innerText(),/测试助手/)
 if(process.env.SHOTS)await p.screenshot({path:path.join(process.env.SHOTS,'failed.png')})
 assert.equal(sent.length,1)
 await p.click('#inboxActions [data-act=preferences]')
 await p.selectOption('[data-field=target]','ou_demo')
 await p.fill('#inboxPanel textarea','先说结论')
 await p.selectOption('#inboxPanel [data-field=format]','interactive')
 await p.selectOption('#inboxPanel [data-field=identity]','bot')
 if(process.env.SHOTS)await p.screenshot({path:path.join(process.env.SHOTS,'rules.png')})
 await p.click('[data-act=rule]')
 await p.waitForSelector('#inboxPanel',{state:'hidden'})
 assert.equal(actions.find(a=>a.action==='inbox-rule').note,'先说结论')
 await p.click('[data-act=new]')
 await p.selectOption('[data-field=target]','oc_demo')
 await p.fill('#inboxPanel textarea','验收计划\n先核对原文\n请确认样例')
 await p.click('[data-act=verbatim]')
 await p.waitForSelector('.sample.interactive')
 const first=p.locator('.inboxItem').first()
 assert.equal(await first.locator('.sample strong').innerText(),'验收计划')
 assert.match(await first.locator('[data-act=confirm]').innerText(),/机器人/)
 if(process.env.SHOTS)await p.screenshot({path:path.join(process.env.SHOTS,'card.png')})
 assert(await p.evaluate(()=>document.querySelector('#view').scrollWidth<=document.querySelector('#view').clientWidth+1))
 await first.locator('[data-field=format]').selectOption('post')
 await first.locator('[data-field=identity]').selectOption('user')
 assert.equal(await first.locator('textarea').inputValue(),'验收计划\n先核对原文\n请确认样例')
 await first.locator('textarea').fill('您好')
 await first.locator('[data-act=learn]').click()
 assert.match(await p.locator('#inboxPanel textarea').inputValue(),/敬称/)
 assert.equal(actions.filter(a=>a.action==='inbox-rule').length,1)
 assert.equal(sent.length,1)
 state.items=[{...item,id:'query',token:'query1',mid:'om_q',text:'项目目前怎么样了？还需要我协助吗？',draft:'联调这边还在等验收，是否需要协调我再核实一下。'}]
 await p.click('[data-act=refresh]')
 await p.getByText('项目目前怎么样了？还需要我协助吗？').waitFor()
 await p.click('.inboxItem:first-child [data-act=memory]')
 await p.selectOption('#memoryFields [data-field=project]','pr')
 await p.selectOption('#memoryFields [data-field=factory]','delivery')
 await p.fill('#memoryFields [data-field=role]','资源协调')
 await p.click('[data-act=lookup]')
 await p.waitForSelector('#workDocs summary')
 assert.match(await p.locator('#workDocs').textContent(),/示例依据/)
 assert.equal(await p.locator('[data-field=fact]').inputValue(),'')
 await p.fill('[data-field=fact]','待验收')
 assert(await p.evaluate(()=>document.querySelector('#view').scrollWidth<=document.querySelector('#view').clientWidth+1))
 if(process.env.SHOTS){
   await p.locator('#toast').waitFor({state:'hidden',timeout:5000})
   await p.fill('[data-field=note]','先说进度，再说明需要协调的事项。')
   await p.setViewportSize({width:1300,height:1150})
   await p.locator('#inboxPanel').screenshot({path:path.join(process.env.SHOTS,'memory.png')})
   await p.setViewportSize({width:390,height:844})
 }
 await p.click('[data-act=saveMemory]')
 await p.waitForSelector('.workBrief')
 const memory=actions.filter(x=>x.action==='inbox-memory').at(-1)
 assert.equal(memory.project,'pr')
 assert.equal(memory.scope,'oc_demo:ou_demo')
 assert.equal(memory.role,'资源协调')
 assert.equal(memory.fact,'待验收')
 assert(!JSON.stringify(memory).includes('只供核对'))
 await p.selectOption('#workFilter','delivery')
 assert.equal(await p.locator('.inboxItem').count(),1)
 assert.match(await p.locator('.workBrief').innerText(),/请核对进展/)
 if(process.env.SHOTS){
   await p.locator('#toast').waitFor({state:'hidden',timeout:5000})
   await p.setViewportSize({width:390,height:1400})
   await p.locator('.inboxItem').screenshot({path:path.join(process.env.SHOTS,'routed.png')})
   await p.setViewportSize({width:390,height:844})
 }
 p.once('dialog',d=>d.accept())
 await p.click('.inboxItem [data-act=review]')
 await p.waitForSelector('#expertComposer')
 const prepared=await p.locator('#expertComposer textarea').inputValue()
 assert.match(prepared,/独立复核/)
 assert.match(prepared,/待复核草稿/)
 assert(!prepared.includes('资源协调'))
 assert.equal(expertCalls.length,2)
 assert.equal(expertCalls[1].project,'pr')
 assert.equal(sent.length,1)
 await p.goto('http://preview.test/#roles/inbox')
 await p.waitForSelector('.inboxItem')
 await p.click('.inboxItem [data-act=memory]')
 assert.equal(await p.locator('[data-field=role]').inputValue(),'资源协调')
 await p.selectOption('#memoryFields [data-field=project]','')
 assert.equal(await p.locator('[data-field=role]').inputValue(),'')
 assert.equal(await p.locator('[data-field=fact]').inputValue(),'')
 p.once('dialog',d=>d.accept())
 await p.click('[data-act=forget]')
 await p.waitForSelector('#inboxPanel',{state:'hidden'})
 assert(actions.at(-1).clear)
 assert.equal(sent.length,1)
 assert.deepEqual(errors,[])
 console.log('PASS inbox')
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
