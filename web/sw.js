// Only cache the bundled drawing engine, never messages or generated diagrams.
const diagramHash='4e2cd2728f1a005f53e752a2a497f6c45980b47f0fd13f54156445c8cb9e0fe1'
const diagramURL='/diagram.min.js'
let loading
async function loadDiagram(){
  const key=diagramURL+'?v='+diagramHash
  let store
  try{
    store=await caches.open('easyfleet-drawing-engine')
    const hit=await store.match(key)
    if(hit)return hit
  }catch{}
  const response=await fetch(diagramURL,{credentials:'omit',redirect:'error'})
  if(store&&response.ok){
    try{
      const digest=await crypto.subtle.digest('SHA-256',await response.clone().arrayBuffer())
      const hash=Array.from(new Uint8Array(digest),b=>b.toString(16).padStart(2,'0')).join('')
      if(hash===diagramHash){
        await store.put(key,response.clone())
        for(const old of await store.keys())if(new URL(old.url).search!=='?v='+diagramHash)await store.delete(old)
      }
    }catch{}
  }
  return response
}
function diagram(){
  loading??=loadDiagram().finally(()=>{loading=null})
  return loading.then(res=>res.clone())
}
self.addEventListener('message',event=>{
  if(event.data==='warm-diagram')event.waitUntil(diagram().then(()=>{},()=>{}))
})
// Only the app entry gets a fallback. Never cache API responses or queue mutations.
self.addEventListener('install',event=>event.waitUntil(self.skipWaiting()))
self.addEventListener('activate',event=>event.waitUntil(self.clients.claim()))
self.addEventListener('fetch',event=>{
  const req=event.request,url=new URL(req.url)
  if(req.method==='GET'&&url.origin===self.location.origin&&url.pathname===diagramURL&&!url.search&&req.destination==='worker'){
    event.respondWith(diagram())
    return
  }
  if(req.method!=='GET'||req.mode!=='navigate'||url.origin!==self.location.origin||url.pathname!=='/')return
  event.respondWith(fetch(req).catch(()=>new Response(`<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>EasyFleet · 连接中断</title>
<style>body{margin:0;display:grid;place-items:center;min-height:100dvh;font:16px/1.7 system-ui;color:#182625;background:#f5f8f7}main{margin:24px;max-width:22em}b,a{color:#087962}h1{font-size:24px}a{display:inline-block;padding:10px 24px;border-radius:12px;color:white;background:#087962;text-decoration:none}</style>
<main><b>EasyFleet</b><h1>暂时无法连接工作台</h1><p>请检查网络和 Tailscale 私网连接。恢复后，请先查看原会话的任务状态，避免重复发送。</p><a href="/">重新连接</a></main></html>`,{headers:{'Content-Type':'text/html; charset=utf-8','Cache-Control':'no-store'}})))
})

// Only opaque IDs and a terminal state arrive here. Never follow a supplied URL.
self.addEventListener('push',event=>{
  let data
  try{data=event.data.json()}catch{return}
  if(data?.state==='test'){
    event.waitUntil(self.registration.showNotification('EasyFleet · 测试通知',{body:'这台设备可以接收会话提醒',tag:'easyfleet-test',icon:'/icon-192.png'}))
    return
  }
  const id=/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/
  if(!id.test(data?.session)||!id.test(data.task)||!['done','failed'].includes(data.state))return
  event.waitUntil(Promise.all([
    self.registration.showNotification(data.state==='done'?'EasyFleet · 会话已完成':'EasyFleet · 执行异常',{
      body:'轻点查看这轮执行结果',tag:'task-'+data.task,icon:'/icon-192.png',data:{session:data.session}
    }),
    self.clients.matchAll({type:'window'}).then(list=>list.forEach(c=>c.postMessage('activity')))
  ]))
})
self.addEventListener('notificationclick',event=>{
  event.notification.close()
  if(event.notification.tag==='easyfleet-test'){event.waitUntil(self.clients.openWindow('/'));return}
  const id=event.notification.data?.session
  if(!/^[a-f0-9-]{36}$/.test(id))return
  const dest=new URL('/#agent/'+id,self.location.origin).href
  event.waitUntil(self.clients.matchAll({type:'window'}).then(list=>{
    const existing=list.find(c=>c.url===dest)
    return existing?existing.focus():self.clients.openWindow(dest)
  }))
})
