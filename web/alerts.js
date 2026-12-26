'use strict'
window.fleetAlerts=function({user,call,chat,rootOf,caption,projectName,historyList,visible,refresh}){
  const bell=document.createElement('button'),panel=document.createElement('dialog'),banner=document.createElement('button')
  const deviceKey='easyfleet.push.'+user.id
  let device,stored=false
  try{
    device=localStorage.getItem(deviceKey)||crypto.randomUUID()
    localStorage.setItem(deviceKey,device);stored=true
  }catch{}
  bell.id='activityBell'
  bell.innerHTML='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M18 8a6 6 0 0 0-12 0c0 6-2 7-2 9h16c0-2-2-3-2-9M10 20a2.5 2.5 0 0 0 4 0"/></svg><span hidden></span>'
  bell.title='会话提醒';bell.setAttribute('aria-label','会话提醒')
  $('#sync').after(bell)
  banner.id='activityBanner';banner.hidden=true;banner.setAttribute('aria-live','polite')
  panel.id='activityPanel';panel.setAttribute('aria-label','会话提醒')
  panel.innerHTML='<div class="activityHead"><h2>会话提醒</h2><button data-close-activity>关闭</button></div>'+
    '<div class="pushLine"><div><b>系统通知</b><small></small><button data-test hidden>发送测试通知</button></div><button data-push>开启</button></div>'+
    '<div class="activityFilters"><button data-activity-view="all">全部</button><button data-activity-view="unread">未读</button><button data-activity-view="failed">异常</button><button data-clear-activity>全部已读</button></div>'+
    '<div class="activityList"></div><div class="activityFoot"><span role="status"></span><button data-retry-activity>刷新</button></div>'
  document.body.append(panel,banner)
  const find=s=>panel.querySelector(s),pushBtn=find('[data-push]'),msg=find('[role=status]'),badge=bell.querySelector('span')
  const ios=/iPhone|iPad|iPod/.test(navigator.userAgent)||navigator.platform==='MacIntel'&&navigator.maxTouchPoints>1
  const install=ios&&!navigator.standalone&&!matchMedia('(display-mode: standalone)').matches
  const supported=stored&&isSecureContext&&'Notification' in window&&'PushManager' in window&&'serviceWorker' in navigator
  const request=(action,fields)=>call('/alerts',{action,device,...fields})
  let items=[],enabled=false,ready=false,filter='all',generation=0,scanKey='',timer,working=false
  const unread=id=>items.find(a=>!a.read&&rootOf(a.session)===id)
  const thread=a=>chat(rootOf(a.session))||chat(a.session)
  const title=a=>thread(a)?caption(thread(a)):'会话暂不可用'
  const label=a=>a.state==='failed'?'执行异常':'已完成'
  function show(){
    const count=items.filter(a=>!a.read).length
    badge.textContent=count>99?'99+':String(count);badge.hidden=!count
    bell.setAttribute('aria-label',count?'会话提醒，'+count+' 条未读':'会话提醒')
    if(ready&&navigator.setAppBadge&&(!count||enabled))navigator.setAppBadge(count).catch(()=>{})
    if(!panel.open)return
    const blocked=supported&&Notification.permission==='denied'
    const on=enabled&&supported&&Notification.permission==='granted'
    find('.pushLine small').textContent=install?'在 Safari 中分享 → 添加到主屏幕，从图标打开后开启。':
      !supported?'此环境仅支持站内提醒。':blocked?'请在系统设置中允许通知。':
      on?'已开启。锁屏仅显示状态，不显示标题或正文。':'开启后可在锁屏收到状态。通知经浏览器推送服务传递，不含会话标题和正文。'
    find('[data-test]').hidden=!on
    find('[data-test]').disabled=working
    pushBtn.textContent=enabled?'关闭通知':'开启'
    pushBtn.disabled=working||!ready||!enabled&&(blocked||install||!supported)
    find('[data-activity-view=unread]').textContent='未读 '+count
    for(const b of panel.querySelectorAll('[data-activity-view]'))b.setAttribute('aria-pressed',String(b.dataset.activityView===filter))
    find('[data-clear-activity]').disabled=!count
    const list=find('.activityList')
    const rows=items.filter(a=>filter==='unread'?!a.read:filter==='failed'?a.state==='failed':true)
    list.innerHTML=rows.map(a=>{
      const s=thread(a)
      return '<button class="activityItem '+(a.read?'seen':'fresh')+'" data-task="'+esc(a.task)+'"><span><b class="'+a.state+'">'+label(a)+'</b><time>'+esc(date(a.at*1000))+'</time></span><strong>'+esc(title(a))+'</strong><small>'+esc(s?projectName(s):'刷新后重试')+'</small></button>'
    }).join('')||'<p>'+(ready?filter==='unread'?'没有未读提醒':filter==='failed'?'暂无异常':'会话完成或执行异常后，会在这里显示。':'正在连接提醒服务…')+'</p>'
  }
  function receive(result){
    if(result?.owner!==user.id||!Array.isArray(result.items))throw Error('提醒暂不可用，请刷新')
    const known=new Set(items.map(a=>a.task))
    const fresh=result.items.filter(a=>!a.read&&!known.has(a.task)&&!visible(a))
    if(ready&&fresh.length&&!document.hidden&&!panel.open&&!result.enabled){
      const a=fresh[0]
      banner.textContent=fresh.length===1?label(a)+' · '+title(a):fresh.length+' 条新提醒，点击查看'
      banner.hidden=false;clearTimeout(timer)
      banner.onclick=()=>{banner.hidden=true;if(fresh.length===1)openItem(a);else bell.click()}
      timer=setTimeout(()=>banner.hidden=true,6000)
    }
    const before=items
    items=result.items;ready=true;enabled=result.enabled
    show()
    if(JSON.stringify(before)!==JSON.stringify(items))historyList()
  }
  async function update(action,fields){
    const seq=++generation
    try{
      const result=await request(action,fields)
      if(seq!==generation)return
      receive(result)
      msg.textContent='最近 150 个任务 · '+clock(new Date())
      if(action==='sync')viewed()
      return true
    }catch{
      if(seq!==generation)return
      msg.textContent='同步失败，请检查登录和网络后重试'
      if(!ready)find('.activityList').innerHTML='<p>暂时无法读取提醒</p>'
    }
  }
  async function sync(pending){
    if(document.hidden||working)return
    const key=pending?.map(t=>t.task_id||t.chat_session_id).sort().join(',')??scanKey
    if(await update('sync',{scan:!!key&&key!==scanKey}))scanKey=key
  }
  let marking=false
  async function mark(tasks){
    if(marking||!tasks.length)return
    marking=true
    try{await update('read',{tasks})}finally{marking=false}
  }
  function viewed(){
    if(!document.hidden&&!panel.open&&!document.querySelector('dialog[open]')&&document.hasFocus())
      mark(items.filter(a=>!a.read&&visible(a)).map(a=>a.task))
  }
  async function openItem(a){
    if(!thread(a))await refresh().catch(()=>{})
    if(!thread(a)){toast('会话已移除或暂时不可用');return}
    if(panel.open)panel.close();banner.hidden=true
    go('agent',rootOf(a.session))
    mark([a.task])
  }
  async function toggle(){
    if(working)return
    working=true;show()
    try{
      if(!enabled&&await Notification.requestPermission()!=='granted')throw Error('系统未授权，站内提醒仍然可用')
      const reg=await Promise.race([navigator.serviceWorker.ready,new Promise((_,fail)=>setTimeout(()=>fail(Error('请刷新后重试')),9000))])
      let sub=await reg.pushManager.getSubscription()
      if(enabled){
        if(await update('disable')){await sub?.unsubscribe();msg.textContent='已关闭本机系统通知'}
      }else{
        const {publicKey,owner}=await request('key')
        if(!publicKey||owner!==user.id)throw Error('请重新登录工作台')
        const bytes=Uint8Array.from(atob(publicKey.replaceAll('-','+').replaceAll('_','/')),c=>c.charCodeAt(0))
        if(sub&&String(new Uint8Array(sub.options.applicationServerKey))!==String(bytes)){
          await sub.unsubscribe();sub=null
        }
        sub??=await reg.pushManager.subscribe({userVisibleOnly:true,applicationServerKey:bytes})
        if(!await update('enable',{subscription:sub.toJSON()}))throw Error('订阅未确认，请重试')
        msg.textContent='已开启本机系统通知'
      }
    }catch(err){msg.textContent=err.name==='Error'?err.message:'系统通知暂不可用，请检查权限和网络'}
    finally{working=false;show()}
  }
  bell.onclick=()=>{banner.hidden=true;panel.showModal();show();sync()}
  find('[data-close-activity]').onclick=()=>panel.close()
  find('[data-clear-activity]').onclick=()=>mark(items.filter(a=>!a.read).map(a=>a.task))
  find('[data-retry-activity]').onclick=()=>sync()
  pushBtn.onclick=toggle
  find('[data-test]').onclick=async()=>{
    working=true;show();msg.textContent='正在测试…'
    try{
      const r=await request('test')
      msg.textContent=r?.accepted?'推送服务已接收，请检查本机通知。':'测试未确认'
    }catch(e){
      if(e.status===410)enabled=false
      msg.textContent=e.status===410?'订阅已过期，请重新开启。':e.status===429?'请稍候再试。':'未能发送测试通知，请检查网络或重新开启。'
    }finally{working=false;show()}
  }
  panel.onclick=e=>{
    const b=e.target.closest('button')
    if(b?.dataset.task){const row=items.find(a=>a.task===b.dataset.task);if(row)openItem(row)}
    if(b?.dataset.activityView){filter=b.dataset.activityView;show()}
  }
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)sync()})
  window.addEventListener('online',()=>sync())
  window.addEventListener('focus',viewed)
  navigator.serviceWorker?.addEventListener('message',e=>{if(e.data==='activity')sync()})
  return {sync,unread,viewed}
}
