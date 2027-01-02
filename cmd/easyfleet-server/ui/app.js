'use strict'
const $=id=>document.getElementById(id)
const key=location.hash.slice(1)||sessionStorage.getItem('access')
if(location.hash){history.replaceState(null,'','/');sessionStorage.setItem('access',key)}
const labels={queued:'排队中',running:'执行中',cancelling:'正在取消',cancelled:'已取消',uncertain:'待核对',abandoned:'已中止',completed:'已完成',failed:'失败',preparing:'准备工作区',ready:'工作区就绪',thread:'会话就绪',saving:'保存检查点','item/started':'开始工具调用','item/completed':'工具调用结束'}
const names={codex:'Codex',pi:'Pi',antigravity:'Antigravity'}
function warn(message){$('warning').textContent=message;$('warning').hidden=!message}
async function call(path,body={}){
  const res=await fetch('/'+path,{method:'POST',headers:{'Authorization':'Bearer '+key,'Content-Type':'application/json'},body:JSON.stringify(body),signal:AbortSignal.timeout(9000)})
  if(!res.ok)throw Error(res.status===403?'请使用当前控制台的本机链接重新进入。':'请求没有确认，请查看任务记录后重试。')
  return res.json()
}
const routes=new Map()
let tasks=[],focusID='',cursor=0,delta=null,pending=null,loading=false
function deviceChanged(){
  const route=routes.get($('project').value)?.get($('device').value)
  $('provider').replaceChildren(...(route?.tools||[]).map(v=>new Option(names[v],v)))
  $('route').textContent=route?'此设备最多同时执行 '+route.slots+' 项任务':'请选择执行设备'
  $('submit').disabled=!route
}
function projectChanged(){
  const choices=routes.get($('project').value)
  const options=[...choices.keys()].map(id=>new Option(id,id))
  if(options.length>1)options.unshift(new Option('请选择设备',''))
  $('device').replaceChildren(...options)
  deviceChanged()
}
function compose(t){
  focusID=''
  $('form').hidden=false
  $('detail').hidden=true
  $('title').textContent=t?'继续会话':'新任务'
  for(const id of ['project','device','provider','session'])$(id).disabled=!!t
  $('session').value=t?t.session:'session-'+crypto.randomUUID().slice(0,8)
  if(t){
    $('project').value=t.project
    projectChanged()
    $('device').value=t.device
    deviceChanged()
    $('provider').value=t.provider
  }else projectChanged()
  $('prompt').value=''
  pending=null
  render()
  $('prompt').focus()
}
function render(){
  const rows=tasks.filter(t=>!$('filter').value||t.status===$('filter').value)
  $('count').textContent=rows.length+' 项'
  const list=$('tasks')
  const buttons=rows.map(t=>{
    const b=document.createElement('button'),title=document.createElement('b'),info=document.createElement('small')
    b.classList.toggle('selected',focusID===t.id)
    title.textContent=t.prompt.slice(0,80)
    info.textContent=[t.project,t.device,names[t.provider],labels[t.status]].join(' · ')
    b.append(title,info)
    b.onclick=()=>select(t)
    return b
  })
  list.replaceChildren(...buttons)
  if(!rows.length)list.textContent='暂无任务'
}
function describe(t){
  $('heading').textContent=t.session
  $('status').textContent=labels[t.status]
  $('meta').textContent=[t.project,names[t.provider],t.device,new Date(t.created*1000).toLocaleString(),t.id].join(' · ')
  $('request').textContent=t.prompt
  $('uncertain').hidden=t.status!=='uncertain'
  $('cancel').hidden=!['queued','running','uncertain'].includes(t.status)
  $('again').disabled=t.status==='uncertain'||t.session.startsWith('efc-')||!routes.get(t.project)?.get(t.device)?.tools.includes(t.provider)
  $('again').onclick=()=>compose(t)
  $('saved').hidden=!t.branch
  $('saved').textContent='分支 '+t.branch+(t.checkpoint?'\n检查点 '+t.checkpoint:'')
}
function select(t){
  focusID=t.id
  cursor=0
  delta=null
  $('form').hidden=true
  $('detail').hidden=false
  $('events').replaceChildren()
  describe(t)
  render()
  refresh()
}
function append(e){
  if(e.type==='delta'&&delta){delta.append(e.text||'');return}
  let row=e.type==='message'&&delta?delta:document.createElement('div')
  if(e.type==='message'||e.type==='delta'){
    row.className='answer'
    row.textContent=e.text||''
    delta=e.type==='delta'?row:null
  }else{
    row.textContent=[e.resumed?'已恢复会话':labels[e.type]||e.type,e.backend,e.item,e.error].filter(Boolean).join(' · ')
  }
  if(!row.isConnected)$('events').append(row)
}
async function refresh(){
  if(loading)return
  loading=true
  try{
    const rows=await call('tasks')
    if(JSON.stringify(tasks)!==JSON.stringify(rows)){tasks=rows;render()}
    const id=focusID
    if(id){
      const t=tasks.find(t=>t.id===id)||(await call('tasks',{id}))[0]
      if(focusID!==id||!t)return
      describe(t)
      const events=await call('events',{id,after:cursor})
      if(focusID===id)for(const e of events){
        if(e.cursor<=cursor)continue
        append(e)
        cursor=e.cursor
      }
    }
    $('connection').textContent='● 已连接'
  }catch{$('connection').textContent='连接中断，正在重试'}
  finally{loading=false}
}
$('form').onsubmit=async e=>{
  e.preventDefault()
  const data={project:$('project').value,device:$('device').value,provider:$('provider').value,session:$('session').value,prompt:$('prompt').value}
  if(!data.prompt.trim()||new TextEncoder().encode(data.prompt).length>65536)return warn('请填写 64 KiB 以内的任务要求。')
  const fingerprint=JSON.stringify(data)
  if(!pending||pending.fingerprint!==fingerprint)pending={fingerprint,id:crypto.randomUUID()}
  $('submit').disabled=true
  try{
    const task=await call('submit',{...data,id:pending.id})
    warn('');pending=null;select(task)
  }catch(err){warn(err.message+' 保持输入不变重试时会复用提交编号。')}
  finally{$('submit').disabled=false}
}
$('cancel').onclick=async()=>{
  const id=focusID
  try{const t=await call('cancel',{id});if(id===focusID)describe(t);refresh()}catch(err){warn(err.message)}
}
$('filter').onchange=render
$('new').onclick=()=>compose()
async function start(){
  const devices=await call('routes')
  for(const [id,d] of Object.entries(devices))for(const [p,tools] of Object.entries(d.projects)){
    if(!routes.has(p)){
      routes.set(p,new Map())
      $('project').add(new Option(p,p))
    }
    routes.get(p).set(id,{slots:d.slots,tools})
  }
  $('project').onchange=projectChanged
  $('device').onchange=deviceChanged
  if(routes.size){
    compose()
  }else{
    $('form').hidden=true
    $('new').disabled=true
    warn('队列待命中，尚未配置项目和执行设备。')
  }
  await refresh()
  setInterval(refresh,1500)
}
start().catch(e=>{warn(e.message);$('connection').textContent='未连接'})
