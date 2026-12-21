'use strict'
;(()=>{
 const el=id=>document.getElementById(id)
 const params=new URLSearchParams(location.search)
 // Retain only a validated loopback handoff in this history entry across reloads.
 const saved=!location.search&&history.state?.fleetCLI
 const cb=params.get('cli_callback')||saved?.cb||'', state=params.get('cli_state')||saved?.state||''
 const local=/^http:\/\/(?:127\.0\.0\.1|localhost):[1-9][0-9]{0,4}\/callback$/.test(cb)&&/^[a-f0-9]{32}$/.test(state)
 const original='/login?'+new URLSearchParams(local?{cli_callback:cb,cli_state:state,fleet_skip:'1'}:{fleet_skip:'1'})
 el('normal').href=original
 history.replaceState(local?{fleetCLI:{cb,state}}:null,'','/auth/fleet-device')
 let timer
 async function post(action,data){
  return fetch('/auth/fleet-'+action,{method:'POST',redirect:'error',cache:'no-store',headers:{'X-Fleet':'1','Content-Type':'application/json'},body:JSON.stringify(data),signal:AbortSignal.timeout(10000)})
 }
 function stop(msg,retry=true,label='生成新二维码'){
  clearTimeout(timer)
  el('retry').textContent=label
  el('details').hidden=true;el('status').textContent=msg;el('retry').hidden=!retry
 }
 function success(){
  stop(local?'请在接下来的 Multica 页面确认本机命令行授权。':'正在打开工作台…',false)
  el('title').textContent='已登录';el('normal').hidden=true
  location.replace(local?original:'https://easyfleet.hwj123hwj.asia/')
 }
 async function start(){
  stop('正在核对设备并生成二维码…',false)
  try{
   const r=await post('start',{})
   if(r.status===409)return success()
   if(r.status===403)return stop('无法确认这台电脑的扫码权限。请在 EasyFleet 核对设备审批状态，或改用 Multica 常规登录。',true,'重新核对设备')
   if(r.status===429)return stop('请求过于频繁，请稍后再试或使用 Multica 常规登录。',true,'重新尝试')
   if(!r.ok)return stop('暂时无法配对，请稍后重试或使用常规登录。')
   const v=await r.json()
   el('device').textContent=v.name+' · '+v.ip
   el('qr').src='data:image/png;base64,'+v.qr
   el('code').textContent=v.code.slice(0,5)+'-'+v.code.slice(5)
   el('compare').textContent=v.compare;el('details').hidden=false
   const until=Date.now()+v.seconds*1000
   async function poll(){
    if(Date.now()>=until)return stop('配对已过期，请生成新二维码。')
    el('status').textContent='请用自己的手机扫码，核对设备和数字后确认。剩余 '+Math.ceil((until-Date.now())/1000)+' 秒。'
    try{
     const p=await post('poll',{code:v.code})
     if(p.status===204||p.status===409)return success()
     if(p.status===410)return stop('配对已过期、被拒绝或已使用。')
     if(p.status===403)return stop('设备授权或浏览器状态已变更，请重新检查。')
     if(p.status!==202)throw Error()
    }catch{el('status').textContent='连接暂时中断，正在重试…'}
    timer=setTimeout(poll,3000)
   }
   poll()
  }catch{stop('无法连接配对服务，请检查私网。')}
 }
 el('retry').onclick=start
 start()
})()
