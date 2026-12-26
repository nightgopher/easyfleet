'use strict'
window.fleetMobile=(()=>{
  const small=matchMedia('(max-width:720px)')
  const standalone=matchMedia('(display-mode: standalone)')
  const sheet=$('#settingsSheet'),tabs=$('#bottomTabs'),install=$('#installApp')
  let installEvent
  function installState(){install.hidden=standalone.matches||navigator.standalone===true}
  installState()
  standalone.addEventListener('change',installState)
  window.addEventListener('beforeinstallprompt',e=>{e.preventDefault();installEvent=e})
  window.addEventListener('appinstalled',()=>{installEvent=null;install.hidden=true;toast('EasyFleet 已安装')})
  install.onclick=async()=>{
    close()
    if(installEvent){
      const e=installEvent;installEvent=null
      try{await e.prompt();await e.userChoice;return}catch{}
    }
    $('#installSheet').showModal()
  }
  if('serviceWorker' in navigator&&isSecureContext)
    navigator.serviceWorker.register('/sw.js',{scope:'/',updateViaCache:'none'}).catch(()=>{install.title='暂时无法启用离线提示'})
  for(const d of document.querySelectorAll('.sheet')){
    d.querySelector('[data-dismiss]').onclick=()=>d.close()
    d.addEventListener('click',e=>{if(e.target===d&&e.clientY<d.getBoundingClientRect().top)d.close()})
  }
  function restore(){
    const choices=$('#settingsFields #choices'),submit=$('#submitTask')
    if(choices&&submit)submit.before(choices)
  }
  function closeSheet(){if(sheet.open)sheet.close();restore()}
  sheet.addEventListener('close',restore)
  small.addEventListener('change',()=>{closeSheet();resize()})
  function sync(){
    const btn=$('#mobileSettings')
    if(!btn)return
    const choice=id=>$(id)?.selectedOptions[0]?.textContent||''
    const headline=[choice('#machine'),choice('#runtime')].filter(Boolean).join(' · ')
    btn.innerHTML=icon('panels-top-left')+'<span class="truncate">'+esc(headline||'执行设置')+'</span>'+icon('chevron-down')
    $('#sheetInfo').textContent=$('#machine')?.disabled&&!$('#changeTarget')?'独立任务固定在基础设施主机的临时工作区，可调整工具和模型。':$('#machine')?.disabled?'交接可更换默认设备，@ 仅本条可临时指定多台。':
      $('#machine')?.value.startsWith('@')?'先推荐设备，确认后再发送。指定设备可直接发送。':'任务将发往选定的设备。'
    btn.onclick=()=>{
      if(!$('#choices')||sheet.open)return
      $('#settingsFields').append($('#choices'))
      sheet.showModal()
    }
  }
  function render(){
    const sections=[['overview','工作台'],['agent','对话'],['steward','管家'],['projects','项目'],['devices','设备'],['roles','专家']]
    tabs.innerHTML=sections.filter(([k])=>pages[k]).map(([k,label])=>
      '<button data-go="'+k+'"'+((k===page||k==='agent'&&['chat','meetings'].includes(page))?' aria-current="page"':'')+'>'+icon(pages[k][1])+label+'</button>').join('')
    $('#mobileNew').innerHTML=icon('plus')
    $('#mobileNew').hidden=!dispatch.enabled
    const greeting=$('.greeting')
    if(greeting){
      const list=document.createElement('div')
      list.id='mobileRecent'
      greeting.after(list)
      const recent=[...document.querySelectorAll('#recent [data-session]')].sort((a,b)=>a.dataset.rank-b.dataset.rank).slice(0,2)
      if(recent.length){
        list.innerHTML='<div class="recentTop"><b>继续对话</b><button type="button">全部 '+icon('chevron-right')+'</button></div>'
        list.querySelector('button').onclick=()=>$('#menu').click()
        for(const item of recent){
          const row=item.cloneNode(true)
          row.prepend(Object.assign(document.createElement('i'),{innerHTML:icon('history')}))
          list.append(row)
        }
      }
    }
    sync()
  }
  // Do not move the control bar between pointer down and click on blur.
  document.addEventListener('pointerdown',e=>{
    if(small.matches&&document.activeElement?.matches('textarea')&&e.target.closest('#submitTask,#mobileSettings'))e.preventDefault()
  })
  document.addEventListener('click',e=>{
    if(small.matches&&e.target.closest('#submitTask')&&document.activeElement?.matches('textarea'))document.activeElement.blur()
  })
  function resize(){
    const vv=window.visualViewport
    const typing=small.matches&&document.activeElement?.matches('textarea,input')
    const raised=typing&&vv&&innerHeight-vv.height>100
    document.body.toggleAttribute('data-typing',!!typing)
    document.documentElement.style.setProperty('--visible-height',raised?vv.height+'px':'100dvh')
    document.documentElement.style.setProperty('--pan',raised?vv.offsetTop+'px':'0px')
  }
  for(const event of ['focusin','focusout'])document.addEventListener(event,()=>requestAnimationFrame(resize))
  window.visualViewport?.addEventListener('resize',resize)
  window.visualViewport?.addEventListener('scroll',resize)
  function network(){$('#networkNote').hidden=navigator.onLine}
  window.addEventListener('offline',network)
  window.addEventListener('online',()=>{network();refresh()})
  network()
  if(page)render()
  return {render,closeSheet,sync,touchEnter:e=>small.matches&&matchMedia('(pointer:coarse)').matches&&!e.ctrlKey&&!e.metaKey}
})()

;(()=>{
  const body=document.body,desktop=matchMedia('(min-width:721px)'),wide=matchMedia('(min-width:1001px)')
  const key='easyfleet.columnWidths.v1',sizes=[null,null],widths=[],limits=[]
  const min=[184,232],max=[420,520]
  try{
    const saved=JSON.parse(localStorage.getItem(key))
    if(Array.isArray(saved))min.forEach((n,i)=>{
      if(Number.isInteger(saved[i])&&saved[i]>=n&&saved[i]<=max[i])sizes[i]=saved[i]
    })
  }catch{}
  function layout(){
    if(!desktop.matches)return
    const room=innerWidth-510,hidden=!wide.matches||body.hasAttribute('data-rail-hidden')
    const preferred=[sizes[0]??238,sizes[1]??Math.round(Math.max(245,Math.min(300,innerWidth*.21)))]
    widths[0]=body.hasAttribute('data-nav-hidden')?0:Math.min(preferred[0],room-(hidden?0:min[1]))
    widths[1]=Math.min(preferred[1],room-widths[0])
    limits[0]=Math.min(max[0],room-(hidden?0:widths[1]))
    limits[1]=Math.min(max[1],room-widths[0])
    body.style.setProperty('--nav-size',widths[0]+'px')
    body.style.setProperty('--rail-size',widths[1]+'px')
    body.dataset.columns=sizes.some(Boolean)?'custom':'default'
    grips.forEach((el,i)=>{
      el.setAttribute('aria-valuemax',Math.max(min[i],limits[i]))
      el.setAttribute('aria-valuenow',Math.max(min[i],widths[i]))
      el.setAttribute('aria-valuetext',Math.max(min[i],widths[i])+' 像素')
    })
  }
  function save(){
    try{localStorage.setItem(key,JSON.stringify(sizes))}catch{}
  }
  function set(i,n){
    const pane=document.getElementById('messages')
    const bottom=pane&&pane.scrollHeight-pane.clientHeight-pane.scrollTop<30
    sizes[i]=n===null?null:Math.min(limits[i],Math.max(min[i],Math.round(n)))
    layout()
    if(bottom)pane.scrollTop=pane.scrollHeight
  }
  const grips=['sidebar','rail'].map((id,i)=>{
    const el=document.createElement('div'),sign=i?-1:1
    el.className='columnGrip'
    el.tabIndex=0
    el.setAttribute('role','separator')
    el.setAttribute('aria-orientation','vertical')
    el.setAttribute('aria-controls',id)
    el.setAttribute('aria-valuemin',min[i])
    el.title='拖动调整'+(i?'执行详情':'导航栏')+'宽度，双击恢复默认'
    el.setAttribute('aria-label',el.title)
    let drag
    el.onpointerdown=e=>{
      if(e.button!==0||!e.isPrimary||body.hasAttribute('data-sizing'))return
      el.setPointerCapture(e.pointerId)
      drag={x:e.clientX,width:widths[i],prior:sizes[i],id:e.pointerId}
      body.dataset.sizing=id
    }
    el.onpointermove=e=>{
      if(drag?.id===e.pointerId)set(i,e.clientX===drag.x?drag.prior:drag.width+sign*(e.clientX-drag.x))
    }
    el.onlostpointercapture=e=>{
      if(drag?.id!==e.pointerId)return
      delete body.dataset.sizing
      drag=null
      save()
    }
    el.onpointercancel=()=>{if(drag)set(i,drag.prior)}
    el.ondblclick=()=>{set(i,null);save()}
    el.onkeydown=e=>{
      if(e.key==='ArrowLeft'||e.key==='ArrowRight')set(i,widths[i]+sign*(e.key==='ArrowLeft'?-1:1)*(e.shiftKey?32:8))
      else if(e.key==='Enter')set(i,null)
      else return
      e.preventDefault()
      save()
    }
    body.append(el)
    return el
  })
  new MutationObserver(layout).observe(body,{attributes:true,attributeFilter:['data-rail-hidden','data-nav-hidden']})
  window.addEventListener('resize',layout)
  layout()
})()
