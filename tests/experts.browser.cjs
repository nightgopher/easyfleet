const {chromium}=require('playwright')
const assert=require('node:assert/strict')
const path=require('node:path')
;(async()=>{
 const browser=await chromium.launch({channel:'chrome'})
 try{
 const p=await browser.newPage({serviceWorkers:'block',viewport:{width:1220,height:800}})
 p.setDefaultTimeout(4000)
 let joined=0,last=[],refs=[],reads=0
 const docs=['交付进度','进度副本','部署手册','开发','交付清单','交付计划','未授权'].map((title,i)=>({
   id:'q-'+i,title,revision:'v'+i,text:['项目进度已确认','项目进度已确认','部署域名','无关段落\n\n交付流程','交付验收','交付说明','交付秘密'][i]
 }))
 const roles=[{id:'meeting',name:'会议专家',badge:'会议',runtime:'mini',prompt:'会议纪要',meeting:true,auto:true,minutes:90,sources:[],rev:0}]

 const errors=[]
 p.on('pageerror',e=>errors.push(String(e)))
 await p.route('**/*',async route=>{
  const req=route.request(),url=new URL(req.url()),x=url.pathname
  if(url.hostname!=='preview.test') return route.abort()
  if(!x.startsWith('/dispatch/')&&!x.startsWith('/api/'))return route.fulfill({path:path.join(__dirname,'../web',x==='/'?'index.html':x)})
  const body=req.postDataJSON()
  let value=({'/api/status':{GeneratedAt:new Date(),Devices:[],Alerts:[]},'/api/jobs':[], '/dispatch/me':{id:'u'},'/dispatch/workspaces':[{slug:'easyfleet',id:'w'}],'/dispatch/runtimes':[...['pi','codex','zcode','claude','antigravity'].map(provider=>({name:provider+' (Mac)',id:provider,daemon_id:'mac',workspace_id:'w',owner_id:'u',provider,status:'online'})),{name:'Fleet Product (Mac)',id:'r',profile_id:'x',daemon_id:'mac',workspace_id:'w',owner_id:'u',provider:'pi',status:'online'}],'/dispatch/agents':[],'/dispatch/chat/sessions':[],'/dispatch/projects':{projects:[{title:'测试工程',creator_id:'u',visibility:'private',workspace_id:'w',id:'pr'}]}})[x]||{}

  if(x==='/dispatch/product'){
    reads++
    assert.equal(body.project,'pr')
    assert.equal(body.daemon,'mac')
    if(body.action==='browse')value={product:{rows:docs.map(d=>({id:d.id,name:d.title})),total:docs.length}}
    else {
      assert(!body.items.includes('q-6'))
      value={product:{docs}}
    }
  }
  if(x==='/dispatch/meetings'){
    switch(body.action){
    case 'expert-list':case 'experts': value={roles,botRoles:['factory'],macPi:{role:'meter',model:'magpie/ea-easycode/glm-5.3-flash'},alicePi:{online:true,model:'magpie/ea-easycode/glm-5.3-flash'},selectiveSupported:true,models:['magpie/test']};break
    case 'expert-save': {
      const role={...body.profile,id:'custom',rev:1}
      roles.push(role);value={role,roles};break
    }
    case 'expert-read': value={phase:'done',messages:last};break
    case 'expert-chat':refs.push(body.refs);last=[{role:'user',text:body.text},{role:'assistant',text:'已完成测试'}];value={phase:'running'};break
    case 'list':value={ready:true,jobs:[],participants:roles};break
    case 'join':joined++
    }
  }
  await route.fulfill({json:value})
 })
 await p.goto('http://preview.test/#roles')
 await p.waitForSelector('.expertCard')
 assert.equal(await p.locator('#nav [data-go=meetings]').count(),0)
 await p.click('#createExpert')
 await p.selectOption('[name=runtime]','alice-pi')
 assert.match(await p.innerText('#engineHint'),/Alice/)
 await p.selectOption('[name=model]','magpie/ea-easycode/glm-5.3-flash')
 await p.selectOption('[name=runtime]','mini')
 await p.fill('[name=name]','交付顾问')
 await p.fill('[name=prompt]','整理交付问题')
 await p.fill('[name=memory]','先说结论')
 await p.selectOption('[name=model]','magpie/test')
 assert.equal(reads,0)
 assert(await p.isChecked('[name=selective]'))
 await p.selectOption('[name=project]','pr')
 await p.selectOption('[name=daemon]','mac')
 await p.click('#expertPick')
 for(const d of docs.slice(0,6))await p.getByRole('checkbox',{name:d.title,exact:true}).check()
 await p.getByRole('button',{name:'添加到配置'}).click()
 await p.waitForSelector('#roleSources input')
 await p.check('[name=meeting]')
 await p.selectOption('[name=minutes]','30')
 await p.uncheck('[name=auto]')
 await p.fill('[name=focus]','风险')
 await p.click('#expertEdit .primary')
 await p.waitForSelector('[data-expert=custom]')
 for(const width of [390,320,1220]){
   await p.setViewportSize({width,height:780})
   assert(await p.locator('#view').evaluate(v=>v.clientWidth>=v.scrollWidth))
 }
 assert.equal(roles[1].model,'magpie/test')
 assert.equal(roles[1].memory,'先说结论')
 await p.goto('http://preview.test/#agent')
 await p.fill('#prompt','项目进度')
 await p.selectOption('#expertPicker','custom')
 await p.waitForSelector('#expertComposer')
 assert.equal(await p.inputValue('#expertComposer textarea'),'项目进度')
 await p.click('#expertComposer .primary')
 await p.getByText('已完成测试',{exact:true}).waitFor()
 assert.equal(refs[0],'交付进度 · v0\n项目进度已确认')
 for(const q of ['帮我改按钮颜色','交付','流程']){
   await p.fill('#expertComposer textarea',q)
   await p.click('#expertComposer .primary')
   await p.getByText(q,{exact:true}).waitFor()
 }
 assert.equal(refs[1],'')
 assert.equal(refs[2].split('\n\n').length,3)
 assert(!refs[2].includes('秘密'))
 assert.equal(refs[3],'开发 · v3\n交付流程')
 await p.fill('#expertComposer textarea','帮我参加 123 456 789 会议，重点关注产品计划')
 await p.click('#expertComposer .primary')
 await p.waitForSelector('#meetForm')
 assert.equal(await p.inputValue('[name=invite]'),'123 456 789')
 assert.equal(await p.inputValue('[name=focus]'),'产品计划')
 assert.equal(await p.inputValue('[name=minutes]'),'30')
 assert.equal(await p.isChecked('[name=auto]'),false)
 assert.equal(joined,0)
 roles.push({id:'alice',name:'设备试点',badge:'试点',runtime:'alice-pi',prompt:'讨论',meeting:false,sources:[],rev:1})
 await p.goto('http://preview.test/#roles')
 await p.click('[data-expert=alice]')
 await p.waitForSelector('#expertComposer')
 assert.match(await p.innerText('#expertChat'),/Alice · Pi/)
 await p.fill('#expertComposer textarea','测试 Alice 只读讨论')
 await p.click('#expertComposer .primary')
 await p.getByText('测试 Alice 只读讨论',{exact:true}).waitFor()
 assert.equal(refs.at(-1),'')
 roles.push({id:'meter',name:'Meter 项目专家',badge:'计量',runtime:'mac-pi',prompt:'答疑',meeting:false,sources:[],rev:4})
 await p.goto('http://preview.test/#roles/meter')
 await p.waitForSelector('#expertEdit')
 assert.equal(await p.inputValue('[name=runtime]'),'mac-pi')
 assert.match(await p.innerText('#engineHint'),/离线时暂停/)
 await p.goto('http://preview.test/#roles')
 await p.click('[data-expert=meter]')
 await p.waitForSelector('#expertComposer')
 assert.match(await p.innerText('#expertChat'),/MacBook Pro · Pi/)
 await p.fill('#expertComposer textarea','查询 Meter 主线')
 await p.click('#expertComposer .primary')
 await p.getByText('查询 Meter 主线',{exact:true}).waitFor()
 assert.equal(refs.at(-1),'')
 roles.push({id:'factory',name:'技能市场执行专家',badge:'执行',runtime:'factory-mac',model:'magpie/zcode/GLM-5.3-Flash',prompt:'评测',meeting:false,sources:[],rev:1})
 await p.goto('http://preview.test/#roles/factory')
 await p.waitForSelector('#expertEdit')
 assert.equal(await p.inputValue('[name=runtime]'),'factory-mac')
 assert(await p.isDisabled('[name=model]'))
 assert.match(await p.innerText('#engineHint'),/ZCode/)
 for(const provider of ['pi','codex','zcode','claude','antigravity']){
   await p.selectOption('[name=runtime]',provider)
   assert.equal(await p.inputValue('[name=runtime]'),provider)
   assert(await p.isEnabled('[name=model]'))
   assert.match(await p.innerText('#engineHint'),/飞书私聊/)
 }
 assert.equal(await p.getAttribute('[name=runtime] option[value=mini]','disabled'),'')
 await p.goto('http://preview.test/#roles')
 await p.click('[data-expert=factory]')
 await p.waitForSelector('#expertComposer')
 assert.match(await p.innerText('#expertChat'),/ZCode/)
 await p.fill('#expertComposer textarea','模拟包评测')
 await p.click('#expertComposer .primary')
 await p.getByText('模拟包评测',{exact:true}).waitFor()
 assert.equal(refs.at(-1),'')
 assert.deepEqual(errors,[])
 console.log('PASS experts')
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
