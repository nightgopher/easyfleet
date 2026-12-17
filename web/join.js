'use strict'
;(()=>{
 const pick=id=>document.getElementById(id)
 const token=location.hash.slice(1)
 if(token)history.replaceState(null,'','/join')
 let timer
 function show(title,info,help,which){
  pick('title').textContent=title;pick('info').textContent=info;pick('help').textContent=help
  for(const id of ['done','request','retry','accept'])pick(id).hidden=id!==which
 }
 async function update(body){
  clearTimeout(timer)
  const controls=document.querySelectorAll('button')
  controls.forEach(b=>b.disabled=true)
  try{
   if(body){
    const r=await fetch('/_entry/join',{method:'POST',headers:{'X-Fleet':'1','Content-Type':'application/json'},body:JSON.stringify(body),signal:AbortSignal.timeout(10000)})
    if(r.status===410)return show('邀请已失效','链接已使用、到期或被撤销。','可以向管理员申请一个新链接，也可以直接发送申请。','request')
    if(!r.ok&&r.status!==409)throw Error('申请未提交，请确认设备已加入私网。')
   }
   const r=await fetch('/_entry/status',{cache:'no-store',signal:AbortSignal.timeout(9000)})
   if(!r.ok)throw Error('无法确认设备身份，请检查私网连接。')
   const v=await r.json()
   if(v.state==='active'||v.state==='legacy'){
    const mac=v.state==='legacy'||v.kind==='mac'||v.kind==='team'
    pick('kit').hidden=!mac
    show('设备已接入',v.ip+' · 登录自己的 Multica 账号后即可使用工作台。',mac?'要在本机执行任务，请解压助手，双击「开始接入.command」，按提示登录。已注册的设备可以直接打开工作台。':v.kind==='linux'?'资源监控需由管理员在设备中心单独配置。':'可通过浏览器将工作台添加到主屏幕。','done')
   }else if(/^[a-f0-9]{48}$/.test(token))show('接受设备邀请',v.ip+' · 请在要接入的设备上确认。','每条链接只能使用一次。请勿在代收邀请的手机上替电脑确认。','accept')
   else if(v.state==='pending'){
    show('等待管理员批准',v.ip+' · 请管理员在设备中心打开「邀请与审批」。','本页会自动更新，申请 15 分钟内有效。','retry')
    timer=setTimeout(()=>update(),6000)
   }else show('申请加入 EasyFleet',v.ip+' · 私网已连接。请填写便于管理员识别的名称。','如果你已有邀请，请直接在这台设备打开邀请链接。','request')
  }catch(e){show('尚未完成接入',e.message,'确认已连接 Tailscale 并启用组网 DNS。','retry')}
  finally{controls.forEach(b=>b.disabled=false)}
 }
 pick('accept').onclick=()=>update({action:'redeem',token})
 pick('request').onsubmit=e=>{e.preventDefault();update({action:'request',...Object.fromEntries(new FormData(e.currentTarget))})}
 pick('retry').onclick=()=>update()
 update()
})()
