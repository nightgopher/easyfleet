// Private controller, temporary Store, synthetic CLI. No external login.
const {chromium}=require('playwright')
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict')
const {spawn,execFileSync}=require('node:child_process')
const {once}=require('node:events')
const {setTimeout:delay}=require('node:timers/promises')
const server=process.env.FLEET_TEST_SERVER_BIN, agent=process.env.FLEET_TEST_AGENT_BIN, layer=process.env.FLEET_TEST_LAYERFS_BIN
assert.ok([server,agent,layer].every(v=>v&&path.isAbsolute(v)),'set test binary paths')
const root=fs.realpathSync(fs.mkdtempSync('/tmp/ef-ui-'))
const local=process.env.FLEET_TEST_LOCAL==="1"
const state=root+'/state',store=root+'/store',seed=root+'/seed',home=root+'/home'
const env={HOME:root,PATH:process.env.PATH,LAYERFS_CALLER:'easyfleet',LAYERFS_ROOT:store,FLEET_LAYERFS_CONFIG:root+'/layer.json'}
const opts={env,cwd:root}
const children=[]
function start(file,...args){
  const child=spawn(file,args,{...opts,stdio:['ignore','pipe','inherit']})
  children.push(child)
  return child
}
async function stop(child){
  if(child.exitCode===null&&child.signalCode===null){
    const done=once(child,'exit')
    child.kill('SIGTERM')
    await done
  }
}
;(async()=>{
  let browser
  try{
    for(const d of [store,seed,home])fs.mkdirSync(d,{mode:0o700})
    fs.writeFileSync(seed+'/file','original')
    for(const args of [['home','init'],['store','create','fleet'],['project','init','fleet/demo',seed]])
      execFileSync(layer,[...args,'--json'],opts)
    fs.writeFileSync(env.FLEET_LAYERFS_CONFIG,JSON.stringify({binary:layer,root:store,mode:'export',projects:{demo:{project:'fleet/demo',path:seed}}}))
    fs.writeFileSync(root+'/routes.json',JSON.stringify({mac:{slots:1,projects:{demo:['antigravity']}},mini:{slots:2,projects:{demo:['codex']}},alice:{slots:1,projects:{demo:['pi','antigravity']}}}))
    fs.writeFileSync(root+'/agy',`#!/bin/sh
printf partial > file
echo '{"event":"init","conversation_id":"fixture"}'
exec /bin/sleep 60
`,{mode:0o700})
    if(local)env.PATH=root+':'+env.PATH
    const svc=local?start(server,'-dir',state,'-project','demo','-antigravity-home',home,'local'):
      start(server,'-dir',state,'-config',root+'/routes.json','serve')
    for(let i=0;!fs.existsSync(state+'/control.sock');i++){
      assert.equal(svc.exitCode,null)
      assert.ok(i<400)
      await delay(50)
    }
    const ui=local?svc:start(server,'-dir',state,'console')
    const [line]=await once(ui.stdout,'data')
    const dest=new URL(String(line).trim())
    browser=await chromium.launch({channel:'chrome'})
    const page=await browser.newPage({viewport:{width:1240,height:800}})
    page.setDefaultTimeout(40000)
    const errors=[]
    page.on('pageerror',err=>errors.push(err.message))
    await page.route('**/*',route=>new URL(route.request().url()).origin===dest.origin?route.continue():route.abort())
    await page.addInitScript(token=>sessionStorage.setItem('access',token),dest.hash.slice(1))
    await page.goto(dest.origin)
    await page.getByText('● 已连接').waitFor()
    if(!local){
      assert.equal(await page.locator('#project option').count(),1)
      assert.equal(await page.locator('#device option').count(),4)
      assert(await page.isDisabled('#submit'))
      await page.selectOption('#device','mini')
      assert.equal(await page.inputValue('#provider'),'codex')
      await page.selectOption('#device','alice')
      assert.equal(await page.locator('#provider option').count(),2)
      await page.selectOption('#device','mac')
      assert.equal(await page.inputValue('#provider'),'antigravity')
    }
    await page.fill('#session','check')
    await page.fill('#prompt','测试分支取消后保存现场')
    await page.click('#submit')
    if(!local)await page.locator('#status').getByText('排队中').waitFor()
    const worker=local?null:start(agent,'-queue',state+'/device-mac.sock','-once','-provider','antigravity','-agy',root+'/agy','-home',home,'-project','demo')
    await page.locator('#events').getByText('会话就绪').waitFor()
    if(!local){
      // Restart only the controller while the device still owns the turn.
      // Reconnecting must neither re-run the prompt nor lose cancellation.
      await stop(svc)
      const next=start(server,'-dir',state,'-config',root+'/routes.json','serve')
      for(let i=0;!fs.existsSync(state+'/control.sock');i++){
        assert.equal(next.exitCode,null)
        assert.ok(i<400)
        await delay(50)
      }
      const entries=JSON.parse(execFileSync(server,['-dir',state,'tasks'],opts))
      assert.equal(entries.length,1)
      assert.equal(entries[0].status,'running')
      await page.reload()
      await page.click('#tasks button')
      await page.locator('#events').getByText('会话就绪').waitFor()
    }
    await page.click('#cancel')
    await page.locator('#status').getByText('已取消').waitFor()
    await page.locator('#saved').getByText(/检查点/).waitFor()
    if(worker){
      if(worker.exitCode===null)await once(worker,'exit')
      assert.equal(worker.exitCode,0)
    }
    assert.equal(fs.readFileSync(seed+'/file','utf8'),'original')
    const [task]=JSON.parse(execFileSync(server,['-dir',state,'tasks'],opts))
    assert.equal(task.status,'cancelled')
    const entries=JSON.parse(execFileSync(server,['-dir',state,'events',task.id],opts))
    assert.equal(entries.filter(e=>e.type==='running').length,1)
    assert.ok(task.branch&&task.checkpoint)
    const out=root+'/verify'
    fs.mkdirSync(out)
    execFileSync(layer,['project','export','fleet/demo',out,'--branch',task.branch,'--at',task.checkpoint,'--json'],opts)
    assert.equal(fs.readFileSync(out+'/file','utf8'),'partial')
    if(process.env.QUEUE_SCREEN)await page.screenshot({path:process.env.QUEUE_SCREEN})
    await page.reload()
    await page.click('#tasks button')
    await page.locator('#events').getByText('已取消').waitFor()
    await page.click('#again')
    assert.equal(await page.inputValue('#session'),'check')
    assert.equal(await page.inputValue('#device'),local?'local':'mac')
    assert(await page.isDisabled('#device'))
    await page.click('#new')
    assert(await page.isEnabled('#device'))
    if(!local)assert.equal(await page.inputValue('#device'),'')
    await page.setViewportSize({width:375,height:800})
    assert.ok(await page.evaluate(()=>document.body.scrollWidth<=innerWidth))
    assert.deepEqual(errors,[])
    console.log('PASS independent console, live cancel, verified partial checkpoint, history replay and mobile')
  }finally{
    if(browser)await browser.close()
    for(const child of children.reverse())await stop(child)
    fs.rmSync(root,{recursive:true,force:true})
  }
})().catch(e=>{console.error(e);process.exitCode=1})
