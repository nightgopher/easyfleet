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
      const multipart=typeof Blob!=='undefined'&&data&&typeof data==='object'&&data.file instanceof Blob&&typeof data.name==='string'
      const headers={'X-Fleet':'1','X-CSRF-Token':cookie('multica_csrf_session')||cookie('multica_csrf')||''}
      let body
      if(multipart){
        body=new FormData()
        if(typeof data.upload_id==='string'&&data.upload_id){
          body.append('upload_id',data.upload_id)
          body.append('chunk_index',String(data.chunk_index))
          body.append('chunk_total',String(data.chunk_total))
          body.append('file_size',String(data.file_size))
        }
        body.append('file',data.file,data.name)
      }else if(data!==undefined){
        headers['Content-Type']='application/json'
        body=JSON.stringify(data)
      }
      const chunked=multipart&&typeof data.upload_id==='string'&&!!data.upload_id
      const timeout=chunked?(data.chunk_index===data.chunk_total-1?90000:30000):(/\/upload$/.test(path)?180000:/\/(image|voice)$/.test(path)?60000:path==='/folders'&&['clone','import','fast-forward'].includes(data?.op)?45000:18000)
      const res=await fetch(path==='/pair'&&data!==undefined?'/api/fleet-pair':'/_fleet/dispatch'+path,{
        method:data===undefined?'GET':'POST',cache:'no-store',redirect:'error',
        headers,
        body,signal:AbortSignal.timeout(timeout)
      })
      if(res.ok&&res.status!==204&&(path!=='/pair'||data?.action==='review'))payload=await res.json()
      status=res.status
    }catch{}
    parent.postMessage({kind:'fleet.result',id,status,payload},allowed)
  })
  parent.postMessage({kind:'fleet.ready'},allowed)
}
