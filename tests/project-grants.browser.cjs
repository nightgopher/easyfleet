// Run with node tests/project-grants.browser.cjs. All endpoints are simulated.
const {chromium}=require('playwright')
const path=require('node:path')
const assert=require('node:assert/strict')
;(async()=>{
  const browser=await chromium.launch({channel:'chrome'})
  try{
    const p=await browser.newPage({serviceWorkers:'block',viewport:{width:1280,height:800}})
    p.setDefaultTimeout(4500)
    const errors=[],requests=[]
    const project={id:'demo',creator_id:'me',visibility:'private',workspace_id:'w',title:'蓝电演示'}
    const daemon='m'
    const peer={daemon_id:daemon,workspace_id:'w',owner_id:'me',id:'r',name:'Codex (Alice)',status:'online',provider:'codex'}
    const data={models:['auto/glm-5.3-flash'],enabled:false,revision:0,devices:[{daemon,status:'pending'}]}
    p.on('pageerror',e=>errors.push(e.message))
    await p.route('**/*',async route=>{
      const req=route.request(),{hostname,pathname:x}=new URL(req.url())
      if(hostname!=='preview.test')return route.abort()
      if(!/^\/(dispatch|api)\//.test(x))return route.fulfill({path:path.join(__dirname,'../web',x==='/'?'index.html':x)})
      if(x==='/dispatch/project-model'){
        const body=req.postDataJSON()
        requests.push(body)
        if(body.action==='enable')Object.assign(data,{enabled:true,revision:1,daily:body.daily,model:body.model,used:236})
        if(body.action==='revoke')Object.assign(data,{enabled:false,revision:2})
        if(body.action==='sync')data.devices[0].status='configured'
        return route.fulfill({json:data})
      }
      return route.fulfill({json:({'/api/status':{GeneratedAt:new Date(),Devices:[]},'/api/jobs':[],
        '/dispatch/me':{id:'me'},'/dispatch/workspaces':[{slug:'easyfleet',id:'w'}],
        '/dispatch/runtimes':[peer],'/dispatch/agents':[],'/dispatch/chat/sessions':[],
        '/dispatch/projects':{projects:[project,{...project,id:'other',creator_id:'someone'}]},
        '/dispatch/projects/demo/resources':{resources:[]},'/dispatch/projects/other/resources':{resources:[]},
        '/dispatch/routing':{hosts:{m:{os:'mac',bound:true}},terms:[]}})[x]||{}})
    })
    await p.goto('http://preview.test/#projects')
    await p.click('[data-modelgrant]')
    assert.equal(await p.locator('[data-modelgrant]').count(),1)
    await p.fill('.modelGrant input','20000000')
    await p.click('.modelGrant .primary')
    await p.waitForSelector('.modelUsage')
    assert.match(await p.innerText('.modelUsage'),/236 \/ 20,000,000/)
    await p.setViewportSize({width:375,height:760})
    await p.click('.modelGrant [data-peer]')
    await p.getByText('已写入配置').waitFor()
    assert(await p.locator('dialog[open]').evaluate(d=>d.scrollWidth<=d.clientWidth))
    p.once('dialog',d=>d.accept())
    await p.click('[data-revoke]')
    await p.getByText('Magpie · 已撤销').waitFor()
    assert.deepEqual(requests.map(r=>r.action),['status','enable','sync','revoke'])
    assert.equal(requests[2].daemon,daemon)
    assert.equal(requests[3].revision,1)
    assert.deepEqual(errors,[])
    console.log('Project authorization desktop and mobile passed')
  }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
