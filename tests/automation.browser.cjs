// Synthetic account and local fixtures only. Pass before or after for UI evidence.
const {chromium}=require('playwright')
const assert=require('node:assert/strict')
const path=require('node:path')
const fs=require('node:fs')
const stage=process.argv[2]
const dir=path.join(__dirname,'../docs/ui/automation')
const owner={workspace_id:'w',owner_id:'u'}
const rt={...owner,id:'r',provider:'codex',name:'Codex (MacBook Pro)',daemon_id:'mac',status:'online'}
const agent={...owner,id:'ag',name:'Codex (MacBook Pro)',permission_mode:'private',runtime_id:'r',model:'gpt-6.3-astra'}
const projects=['EasyFleet','知识库搜索','设备监控'].map((title,i)=>({title,id:'p'+i,workspace_id:'w',creator_id:'u',visibility:'private'}))
const titles=['自动化中心的交互方案','整理本周的项目进度','核对设备上的构建环境','对话搜索体验','检查移动端的附件预览','优化离线重连体验','查看本周会议纪要','讨论历史记录保留规则','更新发布文档','修复侧栏滚动问题','文档引用方式','设备状态卡片']
const sessions=titles.map((title,i)=>({id:'s'+i,title,project_id:'p'+Math.max(0,i-9),workspace_id:'w',creator_id:'u',status:'active',agent_id:'ag',created_at:new Date(Date.UTC(2026,11,26-i*3,2)).toISOString()}))
const task={id:'rule',project_id:'p0',title:'GitHub Issue 巡检与低风险修复',assignee_id:'ag',assignee_type:'agent',execution_mode:'run_only',description:'定期检查 EasyFleet 的开放问题，复现后提交修复建议。',status:'active',can_write:true,updated_at:'v1',trigger_kinds:['schedule'],next_run_at:'2026-12-26T10:00:00Z'}
const schedule={id:'timer',kind:'schedule',enabled:true,cron_expression:'0 */6 * * *',timezone:'Asia/Shanghai',next_run_at:task.next_run_at}
;(async()=>{
 if(stage)fs.mkdirSync(dir,{recursive:true})
 const browser=await chromium.launch({channel:'chrome'})
 try{
 for(const [name,width,height] of [['desktop',1280,800],['mobile',390,844]]){
  const p=await browser.newPage({serviceWorkers:'block',viewport:{width,height},timezoneId:'Asia/Shanghai',locale:'zh-CN'})
  p.setDefaultTimeout(5500)
  await p.clock.setFixedTime(new Date('2026-12-26T04:00:00Z'))
  const errors=[],writes=[]
  let readonly=false,partial=false,active=false
  p.on('pageerror',e=>{errors.push(e.message);console.error(e.message)})
  await p.route('**/*',route=>{
   const req=route.request(),url=new URL(req.url()),x=url.pathname
   if(url.host!=='example.test')return route.abort()
   if(!x.startsWith('/api/')&&!x.startsWith('/dispatch/'))return route.fulfill({path:path.join(__dirname,'../web',x==='/'?'index.html':x)})
   const data={'/api/status':{Devices:[]},'/api/jobs':[], '/dispatch/me':{id:'u'},'/dispatch/workspaces':[{slug:'easyfleet',id:'w'}],
    '/dispatch/runtimes':[rt],'/dispatch/agents':[agent],'/dispatch/chat/sessions':sessions,'/dispatch/projects':{projects},
    '/dispatch/chat/pending-tasks':{tasks:active?[{chat_session_id:'s9'}]:[]},'/dispatch/threads':{},'/dispatch/autopilots':{autopilots:[task]},
    '/dispatch/autopilots/rule':{autopilot:{...task,can_write:!readonly},triggers:[schedule]},'/dispatch/autopilots/rule/runs':{runs:[],total:0}}
   if(x==='/dispatch/automation'){
    const b=req.postDataJSON()
    if(b.action==='preview')return route.fulfill({json:{next_runs:['2026-12-27T01:00:00Z']}})
    writes.push(b)
    if(partial&&b.action==='schedule')return route.fulfill({status:409,json:{}})
    return route.fulfill({json:{id:'rule',status:'running'}})
   }
   return route.fulfill({json:data[x]||{}})
  })
  const shot=async label=>{if(stage)await p.screenshot({path:path.join(dir,name+'-'+label+'.png')})}
  await p.goto('https://example.test/#agent')
  await p.waitForSelector('#recent [data-session=s0]',{state:'attached'})
  if(width<720)await p.click('#menu')
  await p.locator('[data-session=s0]').first().waitFor()
  if(stage)await shot(stage)
  if(stage==='before'){await p.close();continue}
  assert.equal(await p.locator('#recent [data-session]').count(),5)
  await p.click('[data-morethreads=p0]')
  assert.equal(await p.locator('#recent [data-session]').count(),12)
  await p.click('[data-morethreads=p0]')
  await p.fill('#sessionSearch','发布文档')
  assert.equal(await p.locator('#recent [data-session=s8]').count(),1)
  await p.fill('#sessionSearch','')
  await p.click('#batchTidy')
  await p.selectOption('[aria-label="最后活跃时间"]','14')
  assert.equal(await p.locator('.tidyList input[value=s0]').count(),0)
  await p.check('.tidyList input[value=s8]')
  await p.click('.quietDialog [data-save]')
  await p.waitForSelector('.quietDialog',{state:'detached'})
  await p.click('#archiveToggle')
  await p.waitForSelector('#recent [data-session=s8]')
  await p.click('#batchTidy')
  await p.click('.quietDialog [data-all]')
  await p.click('.quietDialog [data-save]')
  await p.click('#archiveToggle')
  await p.click('#nav [data-go=automation]')
  await p.waitForSelector('.autoDetail [data-change=pause]')
  assert.match(await p.innerText('.autoDetail'),/每 6 小时/)
  assert.ok(await p.locator('#view').evaluate(el=>el.scrollWidth<=el.clientWidth))
  await p.locator('#toast').waitFor({state:'hidden'})
  await shot('center')
  await p.click('[data-change=run]')
  await p.click('[data-cancel]')
  assert.deepEqual(writes,[])
  await p.click('[data-change=pause]')
  await p.click('.autoDialog [type=submit]')
  assert.deepEqual(writes.pop(),{action:'pause',id:'rule',expected:'v1'})
  await p.click('[data-newrule]')
  await p.fill('[name=phrase]','每天早上九点检查未处理的 Issue')
  await p.click('.autoPhrase button')
  await p.selectOption('[name=agent]','ag')
  await p.selectOption('[name=project]','p0')
  await p.waitForSelector('.autoDialog [type=submit]:enabled')
  await shot('create')
  await p.click('.autoDialog [type=submit]')
  await p.waitForSelector('.autoDialog',{state:'detached'})
  assert.equal(writes[0].action,'create')
  assert.equal(writes[0].title,'检查未处理的 Issue')
  assert.equal(writes[1].cron,'0 9 * * *')
  assert.equal(writes.length,2)

  await p.click('[data-timer]')
  await p.selectOption('[name=preset]','0 * * * *')
  await p.click('.autoDialog [type=submit]')
  await p.waitForSelector('.autoDialog',{state:'detached'})
  assert.equal(writes.at(-1).trigger,'timer')
  assert.equal(writes.at(-1).cron,'0 * * * *')
  partial=true
  await p.click('[data-newrule]')
  await p.fill('[name=phrase]','每周一下午三点半整理项目进展')
  await p.click('.autoPhrase button')
  assert.equal(await p.inputValue('[name=cron]'),'30 15 * * 1')
  await p.selectOption('[name=agent]','ag')
  await p.click('.autoDialog [type=submit]')
  await p.getByText(/任务已创建，请检查执行时间/).waitFor()
  assert.ok(await p.isDisabled('.autoDialog [type=submit]'))
  await p.click('[data-cancel]')
  readonly=true
  await p.click('[data-reloadrules]')
  await p.getByText('当前仅可查看').waitFor()
  assert.equal(await p.locator('[data-change]').count(),0)
  active=true
  await p.evaluate(()=>localStorage.setItem('fleet.library.u.w',JSON.stringify({s8:{pinned:true}})))
  await p.reload()
  if(width<720)await p.click('#menu')
  await p.waitForSelector('#recent [data-session=s9]')
  await p.waitForSelector('#recent [data-session=s8]')
  await p.click('#batchTidy')
  assert.equal(await p.locator('.tidyList input:is([value=s8],[value=s9])').count(),0)
  assert.deepEqual(errors,[])
  await p.close()
 }
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
