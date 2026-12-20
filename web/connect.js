'use strict'
// Cross-origin calls carry typed application data only. Authentication stays
// with Multica, including when its sign-in is renewed in another tab.
if(window.fleetApiOrigin){
  const origin=window.fleetApiOrigin
  let frame,ready
  const waiters=new Map()
  function connect(){
    frame=document.createElement('iframe')
    frame.hidden=true
    frame.title='Multica 工作区连接'
    frame.src=origin+'/_fleet/connect'
    ready=new Promise((resolve,reject)=>{
      const timer=setTimeout(()=>reject(Error('无法连接 Multica，请检查私网连接后刷新')),10000)
      window.addEventListener('message',event=>{
        if(event.origin!==origin||event.source!==frame.contentWindow)return
        const msg=event.data
        if(msg?.kind==='fleet.ready'){clearTimeout(timer);resolve();return}
        if(msg?.kind==='fleet.result')waiters.get(msg.id)?.(msg)
      })
    })
    document.body.append(frame)
  }
  window.fleetRequest=async(path,data)=>{
    if(!frame)connect()
    await ready
    const id=crypto.randomUUID()
    return new Promise((resolve,reject)=>{
      const chunked=!!(data&&typeof data==='object'&&typeof data.upload_id==='string'&&data.upload_id)
      const timeout=chunked?(data.chunk_index===data.chunk_total-1?96000:36000):(/\/upload$/.test(path)?190000:/\/(image|voice)$/.test(path)?66000:path==='/folders'&&['clone','import','fast-forward'].includes(data?.op)?48000:20000)
      const timer=setTimeout(()=>{
        waiters.delete(id)
        reject(Error('等待调度响应超时，请核对会话状态'))
      },timeout)
      waiters.set(id,msg=>{
        clearTimeout(timer);waiters.delete(id)
        resolve({ok:msg.status>=200&&msg.status<300,status:msg.status,json:async()=>msg.payload})
      })
      frame.contentWindow.postMessage({kind:'fleet.call',id,path,data},origin)
    })
  }
}
