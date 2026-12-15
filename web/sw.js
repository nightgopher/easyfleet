// Only the app entry gets a fallback. Never cache API responses or queue mutations.
self.addEventListener('install',event=>event.waitUntil(self.skipWaiting()))
self.addEventListener('activate',event=>event.waitUntil(self.clients.claim()))
self.addEventListener('fetch',event=>{
  const req=event.request,url=new URL(req.url)
  if(req.method!=='GET'||req.mode!=='navigate'||url.origin!==self.location.origin||url.pathname!=='/')return
  event.respondWith(fetch(req).catch(()=>new Response(`<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>EasyFleet · 连接中断</title>
<style>body{margin:0;display:grid;place-items:center;min-height:100dvh;font:16px/1.7 system-ui;color:#182625;background:#f5f8f7}main{margin:24px;max-width:22em}b,a{color:#087962}h1{font-size:24px}a{display:inline-block;padding:10px 24px;border-radius:12px;color:white;background:#087962;text-decoration:none}</style>
<main><b>EasyFleet</b><h1>暂时无法连接工作台</h1><p>请检查网络和 Tailscale 私网连接。恢复后，请先查看原会话的任务状态，避免重复发送。</p><a href="/">重新连接</a></main></html>`,{headers:{'Content-Type':'text/html; charset=utf-8','Cache-Control':'no-store'}})))
})
