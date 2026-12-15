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
    $('#sheetInfo').textContent=$('#machine')?.disabled?'交接可更换默认设备，@ 仅本条可临时指定多台。':
      $('#machine')?.value.startsWith('@')?'先推荐设备，确认后再发送。指定设备可直接发送。':'任务将发往选定的设备。'
    btn.onclick=()=>{
      if(!$('#choices')||sheet.open)return
      $('#settingsFields').append($('#choices'))
      sheet.showModal()
    }
  }
  function render(){
    const sections=[['overview','工作台'],['agent','对话'],['projects','项目'],['devices','设备']]
    tabs.innerHTML=sections.filter(([k])=>pages[k]).map(([k,label])=>
      '<button data-go="'+k+'"'+((k===page||k==='agent'&&page==='chat')?' aria-current="page"':'')+'>'+icon(pages[k][1])+label+'</button>').join('')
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
