'use strict'
if(parent!==window&&window.fleetParent){
  const allowed=window.fleetParent
  const cookie=name=>document.cookie.split('; ').find(s=>s.startsWith(name+'='))?.slice(name.length+1)
  window.addEventListener('message',async event=>{
    if(event.source!==parent||event.origin!==allowed||event.data?.kind!=='fleet.call')return
    const {id,path,data}=event.data
    if(typeof id!=='string'||typeof path!=='string'||!/^\/[a-zA-Z0-9/-]+(?:\?[a-zA-Z0-9_=&-]+)?$/.test(path))return
    let status=502,payload
    try{
      const res=await fetch(path==='/pair'&&data!==undefined?'/api/fleet-pair':'/_fleet/dispatch'+path,{
        method:data===undefined?'GET':'POST',cache:'no-store',redirect:'error',
        headers:{'Content-Type':'application/json','X-Fleet':'1','X-CSRF-Token':cookie('multica_csrf_session')||cookie('multica_csrf')||''},
        body:JSON.stringify(data),signal:AbortSignal.timeout((/\/(upload|image|voice)$/.test(path)?60000:path==='/folders'&&['clone','import','fast-forward'].includes(data?.op)?45000:18000))
      })
      if(res.ok&&res.status!==204&&(path!=='/pair'||data?.action==='review'))payload=await res.json()
      status=res.status
    }catch{}
    parent.postMessage({kind:'fleet.result',id,status,payload},allowed)
  })
  parent.postMessage({kind:'fleet.ready'},allowed)
}
