'use strict'
window.fleetRich=(()=>{
  const md=window.FleetMarkdown({html:false,breaks:true,linkify:true})
  md.linkify.set({fuzzyLink:false,fuzzyEmail:false})
  const escape=md.utils.escapeHtml
  md.validateLink=url=>/^https?:\/\//i.test(url)
  md.renderer.rules.link_open=(tokens,i,opts,env,self)=>{
    tokens[i].attrSet('target','_blank')
    tokens[i].attrSet('rel','noopener noreferrer')
    return self.renderToken(tokens,i,opts)
  }
  md.renderer.rules.image=(tokens,i,opts,env)=>{
    const alt=escape(tokens[i].content||'图片'),src=tokens[i].attrGet('src')||''
    if(env?.reader&&src.startsWith('https://quiet.invalid/')){
      const data=env.assets[Number(src.split('/').pop())]
      if(data)return '<img loading="lazy" alt="'+alt+'" src="'+escape(data)+'">'
    }
    if(env?.reader&&/^https:\/\//i.test(src))return '<a href="'+escape(src)+'" target="_blank" rel="noopener noreferrer">查看图片 · '+alt+'</a>'
    return alt
  }
  const fence=md.renderer.rules.fence
  md.renderer.rules.fence=(tokens,i,...args)=>{
    const lang=tokens[i].info.trim().split(/\s/)[0].toLowerCase()
    const code=fence(tokens,i,...args)
    const head='<header><span>'+escape(lang||'代码')+'</span><button type="button" data-snippet>复制代码</button></header>'
    return '<section class="snippet">'+head+(lang==='mermaid'?
      '<div class="graph">正在绘图…</div><details><summary>查看源码</summary>'+code+'</details>':code)+'</section>\n'
  }
  md.renderer.rules.table_open=()=>'<div class="tableScroll"><table>'
  md.renderer.rules.table_close=()=>'</table></div>'
  function render(text,env){
    if(env?.reader){
      env.assets=[]
      text=text.replace(/(!\[[^\]\n]*\]\()([^()\s]{1,512})\)/g,(raw,start,src)=>{
        const data=env.images?.[src]
        if(typeof data!=='string'||!/^data:image\/(?:png|jpeg|gif|webp);base64,/.test(data))return raw
        return start+'https://quiet.invalid/'+(env.assets.push(data)-1)+')'
      })
    }
    try{return md.render(text,env)}catch{return '<pre>'+escape(text)+'</pre>'}
  }
  // Overlap the first download with chat history, unless data saving is on.
  if(location.hash.startsWith('#agent')&&!navigator.connection?.saveData&&navigator.serviceWorker){
    navigator.serviceWorker.ready.then(reg=>reg.active?.postMessage('warm-diagram')).catch(()=>{})
  }
  // One serial queue across message refreshes. Keep results in page memory only.
  const cache=new Map(),pending=new Map()
  let worker,idle,running=false,bytes=0
  function stop(){
    worker?.terminate()
    worker=null
  }
  function remember(source,img){
    const size=img.src.length+source.length
    if(size>4000000)return
    while(cache.size>=64||bytes+size>4000000){
      const key=cache.keys().next().value
      bytes-=cache.get(key).size
      cache.delete(key)
    }
    cache.set(source,{img,size})
    bytes+=size
  }
  async function paint(source){
    if(source.length>12000)throw Error('图表超过 12000 字符，请拆分后预览')
    if(!/^(?:gantt|graph|flowchart|sequenceDiagram|classDiagram|stateDiagram(?:-v2)?|erDiagram|xychart-beta)\b/.test(source))
      throw Error('暂不支持此图表类型，可复制源码')
    let timer
    try{
      const svg=await new Promise((resolve,reject)=>{
        const cold=!worker
        worker??=new Worker('/diagram.min.js')
        const timeout=()=>reject(Error('绘图超时，请重试或简化图表'))
        timer=setTimeout(timeout,cold?45000:4000)
        worker.onerror=()=>reject(Error('绘图库加载失败，请刷新重试'))
        worker.onmessage=e=>{
          clearTimeout(timer)
          if(e.data!=='ready')return resolve(e.data)
          timer=setTimeout(timeout,4000)
        }
        worker.postMessage(source)
      })
      if(!svg)throw Error(source.startsWith('gantt')?'无法解析排期，请检查日期、任务依赖和时间单位':'图表语法或格式暂不支持，请查看源码')
      // Never insert model SVG into the DOM.
      const img=new Image()
      img.alt='Mermaid 图表，点击切换原始大小'
      img.src='data:image/svg+xml;charset=utf-8,'+encodeURIComponent(svg)
      await img.decode()
      remember(source,img)
      return img
    }catch(e){
      stop()
      throw e
    }finally{clearTimeout(timer)}
  }
  function show({box,pane},img,error){
    if(!box.isConnected)return
    if(!img){
      box.textContent=error instanceof DOMException?'图表暂无法预览':error.message
      box.nextElementSibling.open=true
      return
    }
    const zoom=document.createElement('button')
    zoom.title=img.alt
    zoom.append(img.cloneNode())
    zoom.onclick=()=>zoom.classList.toggle('actual')
    const bottom=pane.scrollHeight-pane.clientHeight-pane.scrollTop<75
    box.replaceChildren(zoom)
    if(bottom)pane.scrollTop=pane.scrollHeight
  }
  function nextSource(){
    let fallback
    for(const [key,job] of pending){
      job.targets=job.targets.filter(t=>t.box.isConnected)
      if(!job.targets.length){
        pending.delete(key)
        job.done()
        continue
      }
      fallback??=key
      if(job.targets.some(({box})=>{
        const rect=box.getBoundingClientRect()
        return rect.bottom>0&&rect.top<innerHeight
      }))return key
    }
    return fallback
  }
  async function drain(){
    if(running)return
    running=true
    clearTimeout(idle)
    try{
      while(pending.size){
        const source=nextSource()
        if(source===undefined)break
        const job=pending.get(source)
        let img,error
        try{img=await paint(source)}catch(e){error=e}
        pending.delete(source)
        for(const target of job.targets)show(target,img,error)
        job.done()
      }
    }finally{
      running=false
      idle=setTimeout(stop,60000)
    }
  }
  function draw(pane){
    const jobs=[]
    for(const box of pane.querySelectorAll('.graph:not([data-started])')){
      box.dataset.started='1'
      const source=box.nextElementSibling.querySelector('code').textContent
        .replace(/^(?:\s*%%[^\n]*\n)*/,'').trim()
      const cached=cache.get(source)
      if(cached){show({box,pane},cached.img);continue}
      if(!pending.has(source)){
        const job={targets:[]}
        job.promise=new Promise(resolve=>{job.done=resolve})
        pending.set(source,job)
      }
      const job=pending.get(source)
      job.targets.push({box,pane})
      jobs.push(job.promise)
    }
    // Let the chat restore its scroll position before prioritising visible charts.
    if(jobs.length)queueMicrotask(drain)
    return Promise.all(jobs)
  }
  document.addEventListener('click',async e=>{
    const b=e.target.closest('[data-snippet]')
    if(!b)return
    try{await navigator.clipboard.writeText(b.closest('.snippet').querySelector('code').textContent);b.textContent='已复制'}
    catch{b.textContent='请手动复制'}
    setTimeout(()=>b.textContent='复制代码',1600)
  })
  return {render,draw}
})()
