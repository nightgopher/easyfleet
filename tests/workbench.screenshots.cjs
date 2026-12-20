// Run once before editing and once after. No live accounts or network requests.
const {chromium}=require('playwright')
const path=require('node:path')
const fs=require('node:fs')
const [output,version,base]=process.argv.slice(2)
if(!output||!['before','after'].includes(version))throw Error('Usage: node tests/workbench.screenshots.cjs <directory> before|after [web-directory]')

const now='2026-12-19T09:30:18Z'
const runtimes=[
 {id:'rt-mac-agy',name:'Antigravity (weijian的MacBook Pro)',provider:'antigravity',status:'online',daemon_id:'d-mac',workspace_id:'w',owner_id:'demo'},
 {id:'rt-mac-codex',name:'Codex (weijian的MacBook Pro)',provider:'codex',status:'online',daemon_id:'d-mac',workspace_id:'w',owner_id:'demo'},
 {id:'rt-mini-codex',name:'Codex (Mini)',provider:'codex',status:'online',daemon_id:'d-mini',workspace_id:'w',owner_id:'demo'},
 {id:'rt-alice-agy',name:'Antigravity (alice-mbp)',provider:'antigravity',status:'online',daemon_id:'d-alice',workspace_id:'w',owner_id:'demo'}
]
const agents=[
 {id:'ag-mac-agy',name:'Antigravity',runtime_id:'rt-mac-agy',model:'gemini-4-neon-medium',workspace_id:'w',owner_id:'demo',permission_mode:'private'},
 {id:'ag-mini',name:'Codex',runtime_id:'rt-mini-codex',model:'gpt-5',workspace_id:'w',owner_id:'demo',permission_mode:'private'},
 {id:'ag-alice',name:'Antigravity',runtime_id:'rt-alice-agy',model:'gemini-4-neon-medium',workspace_id:'w',owner_id:'demo',permission_mode:'private'}
]
const projects=[
 {id:'p-ea',title:'EasyAgent',workspace_id:'w',creator_id:'demo',visibility:'private'},
 {id:'p-ef',title:'EasyFleet',workspace_id:'w',creator_id:'demo',visibility:'private'}
]
const sessions=[
 {id:'s-1',title:'对啦，对于当前easyfleet的外观，你觉得还有什么值得优化的不',project_id:'p-ef',agent_id:'ag-mac-agy',workspace_id:'w',creator_id:'demo',status:'active',updated_at:now,created_at:now},
 {id:'s-2',title:'咱们当前对于附件限制条件是不是有点严格',project_id:'p-ef',agent_id:'ag-mac-agy',workspace_id:'w',creator_id:'demo',status:'active',updated_at:'2026-12-19T08:10:00Z',created_at:'2026-12-19T08:10:00Z'},
 {id:'s-3',title:'你帮我看一下，我当前的飞书会议纪要归档状态',project_id:'p-ef',agent_id:'ag-mac-agy',workspace_id:'w',creator_id:'demo',status:'active',updated_at:'2026-12-19T07:20:00Z',created_at:'2026-12-19T07:20:00Z'},
 {id:'s-4',title:'按项目资料帮我回顾：咱们对跨设备交接的约定',project_id:'p-ef',agent_id:'ag-mac-agy',workspace_id:'w',creator_id:'demo',status:'active',updated_at:'2026-12-19T06:00:00Z',created_at:'2026-12-19T06:00:00Z'},
 {id:'s-5',title:'EasyFleet 跨设备接续需求。用户想确认状态',project_id:'p-ef',agent_id:'ag-mac-agy',workspace_id:'w',creator_id:'demo',status:'active',updated_at:'2026-12-18T18:00:00Z',created_at:'2026-12-18T18:00:00Z'},
 {id:'s-6',title:'你当前有这个项目的文件夹吗？',project_id:'p-ef',agent_id:'ag-alice',workspace_id:'w',creator_id:'demo',status:'active',updated_at:'2026-12-18T12:00:00Z',created_at:'2026-12-18T12:00:00Z'},
 {id:'s-7',title:'对啦，当前easyagent不是有俩版本吗',project_id:'p-ea',agent_id:'ag-mac-agy',workspace_id:'w',creator_id:'demo',status:'active',updated_at:'2026-12-18T10:00:00Z',created_at:'2026-12-18T10:00:00Z'},
 {id:'s-8',title:'EasyFleet 项目往返验收。代号为 alpha',project_id:'p-ea',agent_id:'ag-mini',workspace_id:'w',creator_id:'demo',status:'active',updated_at:'2026-12-17T15:00:00Z',created_at:'2026-12-17T15:00:00Z'}
]
const resources={
 'p-ef':[{id:'r-1',resource_type:'local_directory',resource_ref:{daemon_id:'d-mac',local_path:'/Users/weijian/Projects/personal/hwj/easyfleet',execution_mode:'in_place'}}],
 'p-ea':[{id:'r-2',resource_type:'local_directory',resource_ref:{daemon_id:'d-mac',local_path:'/Users/weijian/Projects/personal/hwj/easyagent',execution_mode:'in_place'}}]
}
const devices=[
 {Name:'weijian的MacBook Pro',Online:true,CPU:24,Mem:58,Disk:62},
 {Name:'Mini',Online:true,CPU:12,Mem:41,Disk:38},
 {Name:'alice-mbp',Online:true,CPU:18,Mem:49,Disk:51}
]
;(async()=>{
 fs.mkdirSync(output,{recursive:true})
 const browser=await chromium.launch({channel:'chrome'})
 try{
  for(const [name,width,height,scheme] of [['desktop',1280,800,'light'],['desktop-dark',1280,800,'dark'],['mobile',390,844,'light']]){
   const page=await browser.newPage({viewport:{width,height},serviceWorkers:'block',colorScheme:scheme,locale:'zh-CN'})
   page.setDefaultTimeout(6000)
   await page.clock.setFixedTime(new Date(now))
   await page.addInitScript(s=>{
    localStorage.setItem('easyfleet.theme',s)
    localStorage.removeItem('easyfleet.expandedNav')
   },scheme)
   await page.route('**/*',route=>{
    const req=route.request(),url=new URL(req.url()),x=url.pathname
    if(url.host!=='example.test')return route.abort()
    if(x==='/api/status')return route.fulfill({json:{GeneratedAt:now,Devices:devices,Alerts:[]}})
    if(x==='/api/jobs')return route.fulfill({json:[]})
    if(x==='/dispatch/me')return route.fulfill({json:{id:'demo',name:'demo'}})
    if(x==='/dispatch/workspaces')return route.fulfill({json:[{slug:'easyfleet',id:'w'}]})
    if(x==='/dispatch/runtimes')return route.fulfill({json:runtimes})
    if(x==='/dispatch/agents')return route.fulfill({json:agents})
    if(x==='/dispatch/chat/sessions')return route.fulfill({json:sessions})
    if(x==='/dispatch/threads')return route.fulfill({json:{}})
    if(x==='/dispatch/projects')return route.fulfill({json:{projects}})
    if(x==='/dispatch/routing')return route.fulfill({json:{hosts:{'d-mac':{os:'mac',bound:false},'d-mini':{os:'linux',bound:false},'d-alice':{os:'mac',bound:true}},terms:[],infrastructure:{daemon:'d-mini',name:'Mini',services:['Magpie','Multica','EasyFleet','Bield'],gateway:'https://magpie.hwj123hwj.asia/v1',boundGateway:'https://magpie.hwj123hwj.asia:17443/v1',models:'http://127.0.0.1:13425/v1/models',scheduler:'http://127.0.0.1:17880'}}})
    if(x.startsWith('/dispatch/projects/')&&x.endsWith('/resources')){
     const pid=x.split('/')[3]
     return route.fulfill({json:{resources:resources[pid]||[]}})
    }
    if(x.endsWith('/messages'))return route.fulfill({json:[]})
    if(x.endsWith('/tasks')||x.endsWith('/pending-tasks'))return route.fulfill({json:[]})
    if(x.startsWith('/dispatch/chat/sessions/'))return route.fulfill({json:{id:'s-1',messages:[],pending_tasks:[]}})
    if(x==='/dispatch/knowledge')return route.fulfill({json:{sources:[{id:'k1',title:'架构说明',excerpt:'示例摘录'}],rev:'1'}})
    if(x.startsWith('/dispatch/')||x.startsWith('/api/'))return route.fulfill({json:{}})
    const file=x==='/'?'index.html':x.slice(1)
    return route.fulfill({path:path.join(base||path.join(__dirname,'../web'),file)})
   })
   await page.goto('https://example.test/#agent')
   if(width<=720){
    await page.click('#menu')
    await page.waitForSelector('#sidebar [data-session="s-1"]')
    await page.click('#sidebar [data-session="s-1"]')
   }else{
    await page.waitForSelector('[data-session="s-1"]')
    await page.click('[data-session="s-1"]')
   }
   await page.waitForSelector('#view.conversation #compose')
   await page.waitForTimeout(300)
   await page.evaluate(()=>document.fonts.ready)
   await page.screenshot({path:path.join(output,name+'-'+version+'.png'),animations:'disabled'})
   await page.close()
  }
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
