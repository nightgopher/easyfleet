const {chromium}=require('playwright')
const assert=require('node:assert/strict')
const path=require('node:path')
;(async()=>{
 const browser=await chromium.launch({channel:'chrome'})
 try{
 const p=await browser.newPage({serviceWorkers:'block',viewport:{width:1220,height:800}})
 p.setDefaultTimeout(4000)
 const sent=[],actions=[]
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
  if(x==='/dispatch/meetings')value={roles:[
    {id:'product',name:'产品专家',badge:'产品',prompt:'梳理业务需求，区分已确认决策和假设，明确验收条件。'},
    {id:'meeting',name:'会议专家',badge:'会议',prompt:'整理会议事实、分歧和待办，区分发言与决定，注明依据。',meeting:true},
    {id:'ux',name:'UI/UX 专家',badge:'体验',prompt:'从用户目标出发审查流程、信息层级、无障碍和移动端体验。'},
    {id:'qa',name:'QA 专家',badge:'测试',prompt:'设计可复现的测试用例，覆盖边界、失败路径和回归风险。'}
  ].map(r=>({...r,runtime:'mini',sources:[]}))}
  if(body?.action?.startsWith('inbox-')){
    actions.push(body)
    if(body.action==='inbox-targets')return route.fulfill({json:{targets:[item,{kind:'group',chat:'oc_team',name:'产品协作群'}]}})
    if(body.action==='inbox-history')return route.fulfill({json:{cursor:body.cursor?'':'prev',messages:[
      {time:'2026-12-22 10:39',sender:'小陈',text:body.cursor?'更早的讨论':'附件是一期交付范围和验收指标。\n[图片] [图片]',url:'https://applink.feishu.cn/client/chat/open?openChatId=oc_team&position=44'},
      {time:'2026-12-22 10:36',sender:'小林',text:'请一起核对评审材料。',url:'javascript:bad()'}]}})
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
 assert.deepEqual(errors,[])
 console.log('PASS inbox')
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
