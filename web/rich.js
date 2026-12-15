'use strict'
window.fleetRich=(()=>{
  const md=window.FleetMarkdown({html:false,breaks:true})
  const escape=md.utils.escapeHtml
  md.validateLink=url=>/^https?:\/\//i.test(url)
  md.renderer.rules.link_open=(tokens,i,opts,env,self)=>{
    tokens[i].attrSet('target','_blank')
    tokens[i].attrSet('rel','noopener noreferrer')
    return self.renderToken(tokens,i,opts)
  }
  md.renderer.rules.image=(tokens,i)=>escape(tokens[i].content||'图片')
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
  function render(text){
    try{return md.render(text)}catch{return '<pre>'+escape(text)+'</pre>'}
  }
  // Use a disposable worker and image context. Never insert model SVG into the DOM.
  async function draw(pane){
    for(const box of pane.querySelectorAll('.graph:not([data-started])')){
      if(!box.isConnected)return
      box.dataset.started='1'
      const source=box.nextElementSibling.querySelector('code').textContent
      let worker,timer
      try{
        if(source.length>12000||!/^\s*(?:graph|flowchart|sequenceDiagram|classDiagram|stateDiagram(?:-v2)?|erDiagram|xychart-beta)\b/.test(source))throw Error()
        const svg=await new Promise((resolve,reject)=>{
          worker=new Worker('/diagram.min.js')
          timer=setTimeout(reject,30000)
          worker.onerror=reject
          worker.onmessage=e=>{
            if(e.data!=='ready')return resolve(e.data)
            clearTimeout(timer)
            timer=setTimeout(reject,4000)
          }
          worker.postMessage(source)
        })
        if(!svg)throw Error()
        const img=new Image()
        img.alt='Mermaid 图表，点击切换原始大小'
        img.src='data:image/svg+xml;charset=utf-8,'+encodeURIComponent(svg)
        await img.decode()
        const zoom=document.createElement('button')
        zoom.title=img.alt
        zoom.append(img)
        zoom.onclick=()=>zoom.classList.toggle('actual')
        const bottom=pane.scrollHeight-pane.clientHeight-pane.scrollTop<75
        box.replaceChildren(zoom)
        if(bottom)pane.scrollTop=pane.scrollHeight
      }catch{
        box.textContent='图表暂无法预览'
        box.nextElementSibling.open=true
      }finally{clearTimeout(timer);worker?.terminate()}
    }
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
