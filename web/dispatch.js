'use strict'
// The preview gateway exposes a narrow, same-origin subset of Multica.
const dispatch = (() => {
  let enabled=false, user, workspace, runtimes=[], agents=[], sessions=[]
  let selected, model='', effort='', catalog=[], discovery='', current='', busy=false
  let turn=0, request=0, pollTimer, pending, previous='', syncing=false
  const drafts=new Map()
  const tool=r=>r.custom_name?.trim()||r.name?.replace(/\s*\([^()]*\)$/, '').trim()||r.provider
  const host=r=>r.name.match(/\(([^()]*)\)$/)?.[1]||r.device_info||r.name
  const machine=r=>r.daemon_id||host(r)
  const live=r=>r?.status==='online'
  const bound=s=>agents.find(a=>a.id===s?.agent_id)
  const target=a=>runtimes.find(r=>r.id===a?.runtime_id)
  const match=()=>agents.find(a=>a.runtime_id===selected?.id && a.owner_id===user.id &&
    a.permission_mode==='private' && !a.archived_at && (a.model||'')===model && (a.thinking_level||'')===effort)
  const sessionPath=()=>'/chat/sessions/'+encodeURIComponent(current)
  const pause=ms=>new Promise(resolve=>setTimeout(resolve,ms))
  const option=(k,v,active,disabled=false)=>'<option value="'+esc(k)+'"'+(active?' selected':'')+(disabled?' disabled':'')+'>'+esc(v)+'</option>'
  async function call(path,data){
    const csrf=name=>document.cookie.split('; ').find(c=>c.startsWith(name+'='))?.slice(name.length+1)
    const response=typeof window!=='undefined'&&window.fleetRequest?await window.fleetRequest(path,data):await fetch('/dispatch'+path,{
      method:data===undefined?'GET':'POST',headers:{'X-Fleet':'1','X-CSRF-Token':csrf('multica_csrf_session')||csrf('multica_csrf')||'','Content-Type':'application/json'},
      body:JSON.stringify(data),cache:'no-store',signal:AbortSignal.timeout(18000)
    })
    if(!response.ok){
      const err=new Error(({401:'请登录 Multica，再刷新工作台',403:'当前账号没有操作权限',409:'任务状态已变化，请刷新',502:'调度服务暂时不可用，请稍后重试'})[response.status]||'调度请求失败（'+response.status+'）')
      err.status=response.status
      throw err
    }
    return response.status===204?{}:response.json()
  }
  const modes={hybrid:'智能调度',rules:'极速调度',jev:'Jev 调度'}
  let policy,mode='',plan=null,routeError='',checking=false,routeSeq=0
  const auto=()=>!current&&!!mode
  const recordKey=()=> 'easyfleet.routes.'+workspace.id+'.'+user.id
  function records(){
    try{return JSON.parse(localStorage.getItem(recordKey())||'[]').slice(0,30)}catch{return []}
  }
  function record(label,reason){
    try{
      const rows=[{time:new Date().toISOString(),label,reason},...records()].slice(0,30)
      localStorage.setItem(recordKey(),JSON.stringify(rows))
    }catch{}
    showRecords()
  }
  function showRecords(){
    const history=$('#routeHistory')
    if(!history)return
    history.innerHTML=records().map(r=>'<div><time>'+esc(date(r.time))+'</time> '+esc(r.label)+' · '+esc(r.reason)+'</div>').join('')||'暂无记录'
  }
  function resetRoute(){
    routeSeq++;plan=null;routeError='';checking=false
  }
  function showRoute(){
    const area=$('#recommendation')
    if(!area)return
    area.hidden=!auto()
    if(!auto())return
    area.innerHTML=checking?'正在核对设备、模型和项目…':routeError?esc(routeError):plan?
      '<b>推荐 '+esc(plan.name)+'</b> · '+esc(plan.reason):
      '先推荐，再确认发送'+(mode==='rules'?' · 仅使用本地规则':' · Jev 仅接收预设关键词')
  }
  function tagsFor(text){
    const s=text.toLowerCase()
    return policy.terms.map((term,id)=>({id,pos:s.indexOf(term)})).filter(x=>x.pos>=0)
      .sort((a,b)=>a.pos-b.pos).slice(0,24).map(x=>x.id)
  }
  async function infer(text){
    const explain=/总结|解释|文档|教程|讲讲|写注释|翻译|起草|介绍|博客|对比|无需运行|不要执行/.test(text)
    const mac=/macos|xcode|iphone|\bios\b|launchctl|codesign|访达|钥匙串|sw_vers/i.test(text)
    const linux=/linux|systemd|systemctl|journalctl|\/proc\/|\bapt\b|lsmod|cgroup|ebpf/i.test(text)
    if(!explain&&mac&&linux)throw Error('任务涉及多个系统，请拆分或指定设备')
    const rule=explain?'any':mac?'mac':linux?'linux':'any'
    if(mode==='rules'||(mode==='hybrid'&&(explain||mac||linux)))return [rule,'规则']
    const tags=tagsFor(text)
    if(!tags.length)return [rule,'无匹配关键词，使用规则']
    let answer
    try{answer=await call('/routing',{tags})}catch(e){if(e.status===401||e.status===403)throw e}
    if(!answer?.platform){
      const fallback=rule!=='any'||explain?rule:/xcrun|instruments|osascript|spotlight|safari|苹果|快捷指令/i.test(text)?'mac':/modprobe|dpkg|\/sys\//i.test(text)?'linux':'any'
      return [fallback,answer?.fallback==='uncertain'?'Jev 置信度低，使用规则':'Jev 暂不可用，使用规则']
    }
    if((rule!=='any'&&answer.platform!==rule)||(explain&&answer.platform!=='any'))return [rule,'Jev 与明确要求冲突，使用规则']
    return [answer.platform,'Jev '+Math.round(answer.confidence*100)+'%']
  }
  function cost(r){
    const d=online().find(d=>onDevice(r,d))
    const m=d?.Metrics
    const load=m&&!d.Agent?.Stale&&m.Memory?.Total?(m.CPU+100*m.Memory.Used/m.Memory.Total)/2:50
    return load+(policy.hosts[r.daemon_id].os==='linux'?0:15)
  }
  function pool(platform){
    const pinned=dirs()
    return runtimes.filter(r=>{
      const h=policy.hosts[r.daemon_id]
      return h&&live(r)&&r.provider===selected.provider&&
        (pinned.length?pinned.some(d=>d?.daemon_id===r.daemon_id):!h.bound)&&
        (platform==='any'||h.os===platform)
    }).sort((a,b)=>cost(a)-cost(b)||a.id.localeCompare(b.id))
  }
  async function supports(r,seq){
    if(!model&&!effort)return r.provider!=='zcode'
    const path='/runtimes/'+encodeURIComponent(r.id)+'/models'
    let data=await call(path,{})
    for(let n=0;n<10&&['pending','running','queued'].includes(data.status);n++){
      await pause(750);if(seq!==routeSeq)return false
      data=await call(path+'/'+encodeURIComponent(data.id))
    }
    const found=data.status==='completed'&&data.models?.find(m=>m.id===model)
    return !!found&&(!effort||found.thinking?.supported_levels?.some(l=>l.value===effort))
  }
  async function recommend(text,confirming){
    const seq=++routeSeq,old=plan
    checking=true;routeError='';controls()
    try{
      if(!projectID&&/alice[- ]?mbp|\balice\b|公司电脑|公司项目|这台电脑|我的电脑|我的\s*mac|\bmini\b/i.test(text))
        throw Error('任务指定了设备或工作范围，请在设备菜单中直接选择')
      await Promise.all([inventory(),loadProjects()])
      if(seq!==routeSeq)return
      await loadResources()
      if(seq!==routeSeq)return
      if(projectID&&(!projectByID(projectID)||resourceError||!dirs().length))
        throw Error('项目没有可核对的设备绑定，请手动指定设备')
      const binding=JSON.stringify(dirs().map(d=>[d.daemon_id,d.local_path,d.execution_mode]))
      if(confirming&&binding!==old.binding)throw Error('项目目录已变化，请重新推荐')
      const [platform,origin]=confirming?[old.platform,old.origin]:await infer(text)
      if(seq!==routeSeq)return
      const choices=pool(platform)
      let chosen
      for(const r of choices){
        if(confirming&&r.id!==old.id)continue
        if(await supports(r,seq)){chosen=r;break}
        if(seq!==routeSeq)return
      }
      if(seq!==routeSeq)return
      if(!chosen)throw Error(confirming?'原推荐已失效，请重新推荐或手动指定':'没有同时满足系统、项目和模型要求的在线设备，请手动核对')
      const reason=[origin,({any:'通用任务',mac:'需要 macOS',linux:'需要 Linux'})[platform],projectID?'项目已绑定':choices.length>1?'按负载和主机偏好排序':'设备可用'].join(' · ')
      plan={id:chosen.id,binding,platform,origin,name:host(chosen),reason,text,projectID,model,effort}
      if(!confirming)record(modes[mode]+' → '+host(chosen),reason)
      return chosen
    }catch(e){
      if(seq===routeSeq){plan=null;routeError=e.message;record(modes[mode]+' · 暂缓',routeError)}
    }finally{
      if(seq===routeSeq){checking=false;controls()}
    }
  }
  let projects=[], projectID='', projectIssue='', resources=[], resourceSeq=0, resourceError=''
  const projectByID=key=>projects.find(p=>p.id===key)
  const recentAgents=()=>[...sessions].sort((a,b)=>(b.updated_at||'').localeCompare(a.updated_at||'')).map(bound).filter(a=>a&&!a.archived_at&&a.owner_id===user.id&&a.permission_mode==='private')
  function chooseRuntime(group=runtimes){
    const choices=group.filter(live)
    for(const a of recentAgents()){
      const r=choices.find(r=>r.id===a.runtime_id)
      if(r)return r
    }
    return choices[0]||group[0]
  }
  async function loadProjects(){
    try{
      const data=await call('/projects')
      projects=(data.projects||[]).filter(p=>p.workspace_id===workspace.id&&!p.archived_at)
      projectIssue=''
    }catch{projectIssue='项目列表加载失败，请刷新'}
  }
  async function loadResources(){
    const seq=++resourceSeq
    resources=[];resourceError=''
    if(!projectID)return
    resourceError='正在核对项目资源…'
    try{
      const data=await call('/projects/'+encodeURIComponent(projectID)+'/resources')
      if(seq!==resourceSeq)return
      resources=data.resources||[]
      resourceError=''
    }catch{if(seq===resourceSeq)resourceError='项目资源读取失败，请刷新'}
    if(seq===resourceSeq&&page==='agent')controls()
  }
  const dirs=()=>resources.filter(r=>r.resource_type==='local_directory').map(r=>r.resource_ref)
  const localDir=()=>dirs().find(d=>d.daemon_id&&d.daemon_id===selected?.daemon_id)
  function projectWarning(){
    if(!projectID)return ''
    if(!projectByID(projectID))return '项目不可用，请检查项目访问权限'
    if(resourceError)return resourceError
    if(dirs().length&&!localDir())return '该项目的本地目录属于其他设备，请切换设备或项目'
    return ''
  }
  function contextLabel(){
    if(!projectID)return ''
    const dir=localDir()
    if(dir)return (dir.execution_mode==='worktree'?'独立工作树':'原目录执行')+' · '+dir.local_path
    const repo=resources.find(r=>r.resource_type==='github_repo')
    return repo?'关联仓库 · '+repo.resource_ref.url:'仅关联项目，未绑定目录'
  }
  function projectList(){return '<div id="projectList">'+projects.map(p=>{
        const chats=visibleSessions().filter(s=>s.project_id===p.id)
        return '<section class="box"><div class="section"><b>'+esc(p.title)+'</b><button data-startproject="'+esc(p.id)+'">'+icon('plus')+'新对话</button></div><small>'+(p.visibility==='private'?'私有项目':'工作区项目')+' · '+chats.length+' 个对话</small>'+chats.map(s=>'<button class="projectChat" data-session="'+esc(s.id)+'">'+icon('messages-square')+esc(s.title||'新对话')+'</button>').join('')+'</section>'
      }).join('')+'</div>'}
  let projectDraft=null,saveProjectDraft=null
  function loginLink(){
    return window.fleetApiOrigin?'<a class="primary" href="'+esc(window.fleetApiOrigin)+'/" target="_blank" rel="noopener noreferrer">打开 Multica 登录</a> ':''
  }
  function projectPage(){
    if(problem){view.innerHTML='<div class="blank"><h2>'+esc(problem)+'</h2>'+loginLink()+'<button data-reload>重新加载</button></div>';return}
    const issue=problem||projectIssue
    const machines=[...new Map(runtimes.filter(r=>live(r)&&r.daemon_id).map(r=>[r.daemon_id,r])).values()]
    view.innerHTML='<div class="section"><h1>我的项目</h1><button id="syncProjects">'+icon('refresh-cw')+'刷新</button></div>'+
      (issue?'<p class="warning">'+esc(issue)+'</p>':'')+
      projectList()+
      '<form id="projectForm"><h2>新建私有项目</h2>'+
      '<label>关联设备<select name="daemon">'+option('','暂不绑定目录',true)+machines.map(r=>option(r.daemon_id,host(r),false)).join('')+'</select></label>'+
      '<div id="folders" hidden></div>'+
      '<label>项目名称<input required name="title" maxlength="100" placeholder="输入名称，或选择文件夹自动填写"></label>'+
      '<small>保存在 Multica 私有项目中</small><button class="primary" type="submit">创建私有项目</button></form>'
    const form=$('#projectForm'),daemon=form.elements.daemon,titleBox=form.elements.namedItem('title')
    const pane=$('#folders'),submit=form.querySelector('[type=submit]')
    let seq=0,chosen=null,auto='',saving=false
    saveProjectDraft=()=>{projectDraft={name:titleBox.value,daemon:daemon.value,chosen,auto}}
    const fill=name=>{
      if(!titleBox.value||titleBox.value===auto){auto=name.slice(0,100);titleBox.value=auto}
    }
    function update(){
      submit.disabled=saving||!!daemon.value&&!chosen||!titleBox.value.trim()
      daemon.disabled=titleBox.disabled=$('#syncProjects').disabled=saving
      for(const b of pane.querySelectorAll('button'))b.disabled=saving
    }
    titleBox.oninput=update
    $('#syncProjects').onclick=async()=>{
      if(problem)return location.reload()
      const button=$('#syncProjects')
      button.disabled=true
      try{
        await Promise.all([loadProjects(),inventory()])
        if(page==='projects'&&form.isConnected&&!saving&&!dialog.open){
          saveProjectDraft()
          projectPage()
          historyList()
        }
      }catch{toast('无法刷新，请重试')}finally{button.disabled=false}
    }
    const fetchDir=parts=>call('/folders',{daemon:daemon.value,parts:parts||[],initial:!parts})
    const deviceLabel=()=>daemon.selectedOptions[0].text
    const show=(root,parts)=>[root,...parts].map(esc).join(' / ')
    const dialog=document.createElement('dialog')
    dialog.id='browseDialog'
    dialog.setAttribute('aria-labelledby','browseTitle')
    form.after(dialog)
    function summary(){
      pane.hidden=!daemon.value
      pane.innerHTML=chosen?'<div class="picked">'+icon('circle-check')+'<strong>'+show('~',chosen.parts)+'</strong><button type="button">更换</button></div><small>任务会在这个文件夹中运行，可能修改文件。</small>':
        '<button type="button" class="browseButton">'+icon('folder')+'选择项目文件夹'+icon('chevron-right')+'</button>'
      pane.querySelector('button').onclick=startBrowse
      update()
    }
    function startBrowse(){
      if(saving||!daemon.value)return
      const cache=new Map()
      let active=0,parts=null,root='',data,filtered=[],loading=false
      dialog.innerHTML='<div class="dirHead"><div><strong id="browseTitle">选择项目文件夹</strong><small>'+icon('monitor')+esc(deviceLabel())+'</small></div><button aria-label="关闭" data-cancel>'+icon('x')+'</button></div>'+
        '<div class="dirNav"><button aria-label="返回上一级" data-up>'+icon('arrow-up')+'</button><div class="crumbs"></div><button aria-label="刷新文件夹" data-refreshdir>'+icon('refresh-cw')+'</button></div>'+
        '<label class="dirSearch">'+icon('search')+'<input type="search" placeholder="搜索当前层级" aria-label="搜索当前层级" autocomplete="off"></label>'+
        '<div class="dirRows"></div><div class="dirActions"><small role="status"></small><button data-cancel>取消</button><button class="primary" data-use>选择当前文件夹</button></div>'
      const el=s=>dialog.querySelector(s)
      const search=el('input'),rows=el('.dirRows'),use=el('[data-use]'),up=el('[data-up]'),status=el('[role=status]')
      function commit(pathParts,path){
        if(loading||!pathParts.length||data.virtual)return
        chosen={parts:pathParts,path,root,daemon:daemon.value}
        fill(pathParts.at(-1))
        dialog.close()
        summary()
        titleBox.focus()
      }
      function filter(){
        const query=search.value.trim().toLocaleLowerCase()
        filtered=data.names.filter(n=>n.toLocaleLowerCase().includes(query))
        rows.innerHTML=filtered.map((n,i)=>'<div><button data-open="'+i+'" aria-label="打开 '+esc(n)+'">'+icon('folder')+'<span>'+esc(n)+'</span>'+icon('chevron-right')+'</button>'+(data.virtual?'':'<button aria-label="选用 '+esc(n)+'" data-pickdir="'+i+'">选用</button>')+'</div>').join('')||
          '<small>'+(query?'没有匹配的文件夹':'没有可浏览的子文件夹')+'</small>'
        status.textContent=filtered.length+(data.virtual?' 个已授权位置':' 个文件夹')
        use.hidden=!!data.virtual;use.disabled=!parts.length||!!query
      }
      function remember(){
        if(!loading&&parts&&data)cache.set(JSON.stringify(parts),{q:search.value,scroll:rows.scrollTop,focus:dialog.querySelector(':focus')?.dataset.open})
      }
      async function load(next){
        remember()
        const ticket=++seq
        loading=true;data=null;parts=next
        use.disabled=true;up.disabled=!parts?.length
        search.disabled=true;search.value=''
        rows.innerHTML='';status.textContent='正在读取文件夹…'
        const crumbs=()=>{
          el('.crumbs').innerHTML=root&&parts?[root,...parts].map((n,i)=>'<button data-depth="'+i+'" '+(i===parts.length?'aria-current="location"':'')+'>'+esc(n)+'</button>').join('<span>/</span>'):''
        }
        crumbs()
        try{
          const result=await fetchDir(next)
          if(ticket!==seq||!dialog.open)return
          data=result;parts=data.parts;root=data.root;loading=false
          up.disabled=!parts.length
          crumbs()
          const saved=cache.get(JSON.stringify(parts))
          search.disabled=false;search.value=saved?.q||''
          filter()
          rows.scrollTop=saved?.scroll||0
          const previous=saved?.focus&&el('[data-open="'+saved.focus+'"]')
          if(previous)previous.focus({preventScroll:true})
          else if(!matchMedia('(pointer:coarse)').matches&&innerWidth>540)search.focus()
        }catch(e){
          if(ticket!==seq||!dialog.open)return
          status.textContent='读取失败'
          if(!parts){up.disabled=false}
          rows.innerHTML='<small>'+(e.status===404?'此设备尚未接入文件夹浏览。':e.status===403?'设备离线或没有访问权限。':'无法打开此文件夹，请检查设备连接和目录权限。')+'</small><button data-refreshdir>重试</button>'
        }
      }
      search.oninput=filter
      dialog.onkeydown=e=>{
        if(e.isComposing||e.keyCode===229||loading)return
        if(e.key==='Escape'&&search.value){e.preventDefault();search.value='';filter();search.focus();return}
        if((e.altKey&&e.key==='ArrowLeft')||(e.key==='Backspace'&&e.target===search&&!search.value)){
          if(parts.length&&!e.repeat){e.preventDefault();load(parts.slice(0,-1))}
          return
        }
        if(e.target===search&&e.key==='Enter'){
          e.preventDefault()
          if(!e.repeat&&filtered.length)load([...parts,filtered[0]])
          return
        }
        if(['ArrowDown','ArrowUp'].includes(e.key)){
          e.preventDefault()
          active=Number(e.target.dataset.open??e.target.dataset.pickdir??-1)+(e.key==='ArrowDown'?1:-1)
          if(active<0)search.focus()
          else el('[data-open="'+Math.min(active,filtered.length-1)+'"]')?.focus()
        }
      }
      dialog.onclick=e=>{
        const b=e.target.closest('button')
        if(!b)return
        const d=b.dataset
        if('cancel'in d){dialog.close();return}
        if('depth'in d)return load(parts.slice(0,+d.depth))
        if('up'in d)return load((parts||[]).slice(0,-1))
        if('refreshdir'in d)return load(parts)
        if(loading)return
        if('open'in d)return load([...parts,filtered[d.open]])
        if('pickdir'in d)return commit([...parts,filtered[d.pickdir]],data.path+'/'+filtered[d.pickdir])
        if('use'in d)commit(parts,data.path)
      }
      dialog.onclose=()=>{seq++;if(!chosen)pane.querySelector('button').focus()}
      dialog.showModal()
      root=chosen?.root||'可访问的位置'
      load(chosen?.parts.slice(0,-1))
    }
    daemon.onchange=()=>{
      seq++;chosen=null;fill('');summary()
      if(daemon.value)startBrowse()
    }
    if(projectDraft){
      titleBox.value=projectDraft.name
      auto=projectDraft.auto
      if(projectDraft.daemon){
        daemon.value=projectDraft.daemon
        if(daemon.value)chosen=projectDraft.chosen
        else{
          daemon.add(new Option('原设备离线，请重新选择',projectDraft.daemon,true,true))
          daemon.selectedOptions[0].disabled=true
          toast('原设备已离线，请重新选择设备')
        }
      }
      summary()
    }
    update()
    form.onsubmit=async e=>{
      e.preventDefault()
      if(submit.disabled)return
      const payload={title:titleBox.value.trim(),visibility:'private'}
      saving=true;update()
      try{
        if(daemon.value){
          const dir=chosen
          const check=await fetchDir(dir.parts).catch(()=>null)
          if(!check||check.path!==dir.path||daemon.value!==dir.daemon){
            toast('文件夹不可用，请重新选择');chosen=null;summary();return
          }
          payload.resources=[{resource_type:'local_directory',resource_ref:{daemon_id:dir.daemon,local_path:check.path,execution_mode:'in_place'}}]
        }
        if(!form.isConnected)return
        const created=await call('/projects',payload)
        if(!created.id||created.workspace_id!==workspace.id)throw Error('请刷新检查项目')
        await loadProjects()
        if(form.isConnected){projectDraft=null;projectPage()}
        toast('已创建项目 · '+payload.title)
      }catch(e){toast(e.message)}finally{saving=false;if(form.isConnected)update()}
    }
  }
  async function inventory(){
    const q='?workspace_id='+encodeURIComponent(workspace.id)
    const [rs,as,ss]=await Promise.all([call('/runtimes'+q+'&owner=me'),call('/agents'+q),call('/chat/sessions?status=active')])
    runtimes=(rs||[]).filter(r=>r.workspace_id===workspace.id && r.owner_id===user.id)
    agents=(as||[]).filter(a=>a.workspace_id===workspace.id)
    sessions=(ss||[]).filter(s=>s.workspace_id===workspace.id && s.status==='active')
    if(selected)selected=runtimes.find(r=>r.id===selected.id)||{...selected,status:'offline'}

  }
  let problem=''
  async function init(){
    try{user=await call('/me')}catch(e){if(e.status===404&&!window.fleetApiOrigin)return;problem=e.message}
    enabled=true
    pages={overview:pages.overview,agent:['智能对话','messages-square'],projects:['项目空间','database'],chat:['只读巡检','scan-line'],devices:pages.devices,tasks:['巡检记录','list-checks']}
    if(problem)return
    try{
      workspace=(await call('/workspaces')).find(w=>w.slug==='easyfleet')
      if(!workspace)throw Error('当前账号未加入 EasyFleet 工作区')
      await Promise.all([inventory(),loadProjects(),loadLinks(),call('/routing').then(v=>{
        if(v?.hosts&&Object.keys(v.hosts).length&&Array.isArray(v.terms))policy=v
      }).catch(()=>{})])
      selected=chooseRuntime()
      setDefault()
      setInterval(async()=>{
        if(syncing||busy||checking||document.hidden||page!=='agent')return
        syncing=true
        try{
          await Promise.all([inventory(),loadProjects()])
          if(page==='agent'&&!busy){
            historyList()
            if(!selected&&!current&&runtimes.length){selected=chooseRuntime();setDefault();discover()}
            else if(!$('#choices :focus'))controls()
          }
        }
        catch(e){if(page==='agent')toast(e.message)}
        finally{syncing=false}
      },20000)
    }catch(e){problem=e.message}
  }
  function setDefault(){
    const a=recentAgents().find(a=>a.runtime_id===selected?.id)||agents.find(a=>a.runtime_id===selected?.id&&a.owner_id===user.id&&a.permission_mode==='private'&&!a.archived_at&&a.model)
    model=a?.model||'';effort=a?.thinking_level||'';catalog=[];discovery=''
  }
  // Hostname matching is display-only. Dispatch always uses runtime IDs.
  const onDevice=(r,d)=>host(r).toLowerCase()===d.Name.toLowerCase()
  function badge(d){
    if(!enabled||problem||!d.Online||!workspace)return ''
    const matches=runtimes.filter(r=>onDevice(r,d))
    return matches.some(live)?' · <span class="connected">已接入调度</span>':matches.length?' · 工具离线':' · 仅监控'
  }
  // A thread owns a stable URL. Each private Multica agent retains its native session.
  let links={},threadReady=false,timeline=[],handoffDialog,activeTasks=[]
  const chat=k=>sessions.find(s=>s.id===k)
  const groupOf=k=>Object.values(links).find(g=>g.members.includes(k))
  const rootOf=k=>groupOf(k)?.root||k
  const members=k=>groupOf(k)?.members||[k]
  const primary=k=>groupOf(k)?.default||k
  const labelFor=k=>{
    const a=bound(chat(k)),r=target(a)
    return r?host(r)+' · '+tool(r):a?.name||'执行端不可用'
  }
  const visibleSessions=()=>sessions.filter(s=>rootOf(s.id)===s.id||!chat(rootOf(s.id)))
  const projectName=s=>projectByID(s.project_id)?.title||'临时对话'
  async function loadLinks(){
    try{const data=await call('/threads');if(!data||Array.isArray(data))throw Error()
      links=data;threadReady=true
    }catch{threadReady=false}
  }
  async function gather(key){
    const list=members(key)
    const rows=await Promise.all(list.map(async k=>{
      const path='/chat/sessions/'+encodeURIComponent(k)
      const task=await call(path+'/pending-task')
      const messages=await call(path+'/messages')||[]
      return {k,task,messages:messages.map(m=>({...m,source:k}))}
    }))
    return {tasks:rows.filter(r=>r.task?.task_id).map(r=>({...r.task,source:r.k})),
      messages:rows.flatMap(r=>r.messages).sort((a,b)=>Date.parse(a.created_at)-Date.parse(b.created_at))}
  }
  function excerpt(text){
    return String(text||'').split(/\x60\x60\x60/).filter((_,i)=>i%2===0).join('\n')
      .split('\n').map(l=>l.trim()).filter(l=>l&&!/(?:^[$>#]|\x60|https?:|[/\\]|@|token|secret|password|密钥|密码|Bearer |sk-|api.?key|[A-Za-z0-9_-]{28}|\b\d{7,}\b|工具调用)/i.test(l))
      .filter(l=>!/[：:]$/.test(l)).slice(0,2).join(' ').slice(0,260)
  }
  function summaryFor(dest){
    const last=timeline.map(m=>m.source).lastIndexOf(dest)
    const delta=timeline.slice(last+1).filter(m=>!m.failure_reason)
    const goal=delta.find(m=>m.role==='user')
    const recent=delta.filter(m=>m.role==='user').at(-1)
    const progress=delta.filter(m=>m.role==='assistant').at(-1)
    return [goal&&excerpt((goal.content||"").split('\n\n---\n')[0])?'## 任务\n'+excerpt((goal.content||"").split('\n\n---\n')[0]):'',
      recent&&recent!==goal&&excerpt(recent.content?.split('\n\n---\n')[0])?'## 最近要求\n'+excerpt(recent.content.split('\n\n---\n')[0]):'',
      progress&&excerpt(progress.content)?'## 最近进展（摘录，待核对）\n'+excerpt(progress.content):progress?'## 环境\n请在目标设备重新核对工作目录和运行环境。':''].filter(Boolean).join('\n\n')
  }
  function handoff(once=false){
    if(!current||busy||pending?.task_id||readingSession||readError||!threadReady)return
    window.fleetMobile?.closeSheet()
    const root=rootOf(current),origin=current
    const box=$('#prompt'),d=document.createElement('dialog')
    handoffDialog=d;d.className='sheet transfer';d.setAttribute('aria-label','跨设备交接')
    document.body.append(d)
    d.onclose=()=>{d.remove();if(handoffDialog===d)handoffDialog=null}
    const candidates=runtimes.filter(live).sort((a,b)=>Number(b.provider===selected?.provider)-Number(a.provider===selected?.provider))
    const devices=[...new Set(candidates.map(machine))]
    const permitted=r=>!resourceError&&(!dirs().length||dirs().some(dir=>dir.daemon_id===r.daemon_id))
    const binding=JSON.stringify(dirs()),before=JSON.stringify(members(root)),version=JSON.stringify(timeline)
    const picked=new Map()
    let edited=false
    d.innerHTML='<div class="sheetTop"><strong>接着这段对话工作</strong><button id="dismiss">取消</button></div>'+
      '<small>'+esc(projectName(chat(root)))+'　·　当前 '+esc(labelFor(origin))+'</small>'+
      '<div class="scopeTabs"><button id="stay">切换后续设备</button><button id="temporary">仅本条 · 可多选</button></div>'+
      '<div id="devicesForTurn"></div><p id="handoffInfo"></p>'+
      '<label for="nextTask">下一条消息</label><textarea id="nextTask" maxlength="16000" rows="2" placeholder="告诉接手的设备要做什么"></textarea>'+
      '<details id="brief"><summary>预览交接摘要 · Markdown</summary><small>从可见对话摘录，可编辑。请检查敏感内容，不同步文件或工具记录。</small><textarea id="note" maxlength="3000" rows="6"></textarea></details>'+
      '<label id="includeRow"><input type="checkbox" id="include"> 附上已核对的摘要</label>'+
      '<p id="handoffError" role="alert"></p><button class="primary" id="transferSend"></button>'
    const q=s=>d.querySelector('#'+s)
    q('nextTask').value=box.value
    q('dismiss').onclick=()=>d.close()
    let sent=false
    d.addEventListener('close',()=>{if(!sent&&box.isConnected&&!busy){box.value=q('nextTask').value;box.oninput();box.focus()}})
    d.oncancel=e=>{if(busy)e.preventDefault()}
    function configs(r){
      const opts=agents.filter(a=>a.runtime_id===r.id&&a.owner_id===user.id&&a.permission_mode==='private'&&!a.archived_at&&(a.model||r.provider!=='zcode'))
      const linked=members(root).map(k=>chat(k)?.agent_id)
      opts.sort((a,b)=>Number(linked.includes(b.id))-Number(linked.includes(a.id)))
      return opts
    }
    const existing=a=>members(root).find(k=>chat(k)?.agent_id===a?.id)
    function update(){
      const items=[...picked.values()]
      const dest=items.map(x=>existing(x.a))
      const restricted=[...items.map(x=>x.r),...members(root).map(k=>target(bound(chat(k))))].some(r=>!r||policy?.hosts?.[r.daemon_id]?.bound!==false)
      const allow=items.length===1&&!restricted
      q('brief').hidden=q('includeRow').hidden=!allow
      if(!edited)q('note').value=allow?summaryFor(dest[0]):''
      if(!allow)q('include').checked=false
      if(!allow)q('brief').open=false
      q('handoffInfo').textContent=(once?'本轮结束后仍由 '+labelFor(origin)+' 接收下一条。':'发送后设为默认设备，可随时切回。')+
        (restricted?' 含受限或未分类设备，仅发送本条消息。':items.length>1?' 并行发送同一条消息，不带历史。':'')+
        (items.some(x=>!x.a)?' 将创建私有智能体，使用工具默认权限。':'')
      q('transferSend').textContent=items.length?(once?'仅本条发给 ':'交接给 ')+items.map(x=>host(x.r)).join('、'):'请选择设备'
      q('transferSend').disabled=!items.length||!q('nextTask').value.trim()||items.some(x=>x.a?.id===undefined&&x.r.provider==='zcode')||(!once&&dest[0]===origin)
    }
    function draw(){
      q('stay').setAttribute('aria-pressed',String(!once));q('temporary').setAttribute('aria-pressed',String(once))
      q('devicesForTurn').innerHTML=devices.map((key,i)=>{
        const rs=candidates.filter(r=>machine(r)===key),item=picked.get(key),r=item?.r||rs[0],opts=configs(r)
        return '<div class="handoffDevice'+(item?' selected':'')+'"><button data-pick="'+i+'" aria-pressed="'+!!item+'" '+(!permitted(r)?'disabled':'')+'>'+icon('monitor')+esc(host(r))+'<small>'+(!permitted(r)?'项目目录未匹配':key===machine(selected||{})?'当前设备':'在线')+'</small>'+icon(item?'circle-check':'plus')+'</button>'+
        (item?'<div><select aria-label="接手工具" data-tool="'+i+'">'+rs.map(x=>option(x.id,tool(x),x.id===r.id)).join('')+'</select><select aria-label="私有模型配置" data-config="'+i+'">'+(opts.length?opts.map(a=>option(a.id,[a.model||'默认模型',a.thinking_level,existing(a)?'续聊':'新会话'].filter(Boolean).join(' · '),a.id===item.a?.id)).join(''):option('',r.provider==='zcode'?'未配置模型':'默认模型 · 新会话',true))+'</select></div>':'')+'</div>'
      }).join('')
      update()
    }
    const reset=flag=>{once=flag;picked.clear();edited=false;q('include').checked=false;draw()}
    q('stay').onclick=()=>reset(false);q('temporary').onclick=()=>reset(true)
    q('devicesForTurn').onclick=e=>{
      const b=e.target.closest('[data-pick]');if(!b)return
      const key=devices[b.dataset.pick],r=candidates.find(x=>machine(x)===key)
      if(picked.has(key))picked.delete(key)
      else{if(!once)picked.clear();picked.set(key,{r,a:configs(r)[0]})}
      q('include').checked=false;edited=false;draw()
    }
    q('devicesForTurn').onchange=e=>{
      const el=e.target,item=picked.get(devices[el.dataset.tool??el.dataset.config])
      if(el.hasAttribute('data-tool')){item.r=candidates.find(x=>x.id===el.value);item.a=configs(item.r)[0]}
      else item.a=configs(item.r).find(a=>a.id===el.value)
      edited=false;q('include').checked=false;draw()
    }
    q('note').oninput=()=>{edited=true;q('include').checked=false}
    q('include').onchange=()=>{if(q('include').checked)q('brief').open=true}
    q('nextTask').oninput=update
    q('transferSend').onclick=async()=>{
      if(busy||origin!==current||pending?.task_id||readError||readingSession)return
      const items=[...picked.values()],text=q('nextTask').value.trim()
      const note=q('include').checked&&!q('brief').hidden?q('note').value.trim():''
      const content=text+(note?'\n\n---\n## 交接背景（仅供参考，以当前任务为准）\n'+note:'')
      const error=q('handoffError')
      if(!text||!items.length||content.length>16000){error.textContent='请检查消息与摘要长度';return}
      const epoch=++turn
      busy=true;clearTimeout(pollTimer);state()
      const lock=flag=>d.querySelectorAll('button,input,textarea,select').forEach(el=>el.disabled=flag)
      lock(true);error.textContent='正在核对目标设备与项目…'
      let submitted=false
      try{
        await Promise.all([inventory(),loadProjects(),loadLinks()])
        if(epoch!==turn)return
        await loadResources()
        if(epoch!==turn)return
        if(!threadReady||primary(root)!==origin||!chat(root)||resourceError||binding!==JSON.stringify(dirs())||(projectID&&!projectByID(projectID)))throw Error('会话或目录已变化，请关闭后刷新')
        const fresh=await gather(root)
        if(before!==JSON.stringify(members(root))||version!==JSON.stringify(fresh.messages))throw Error('对话已更新，请关闭后重新交接')
        if(fresh.tasks.length)throw Error('还有任务运行中，请稍后再交接')
        for(const item of items){
          const r=runtimes.find(r=>r.id===item.r.id)
          if(!live(r)||r.daemon_id!==item.r.daemon_id||!permitted(r))throw Error('目标设备或目录不可用')
          if(note&&(!policy?.hosts?.[r.daemon_id]||policy.hosts[r.daemon_id].bound))throw Error('目标设备不允许接收摘要')
          if(item.a&&!configs(r).some(a=>a.id===item.a.id&&a.model===item.a.model))throw Error('模型配置已变化，请重新选择')
          if(epoch!==turn)return
          if(!item.a){
            if(r.provider==='zcode')throw Error('请先配置 ZCode 模型')
            item.a=await call('/agents',{name:r.name.slice(0,80),runtime_id:r.id,model:'',thinking_level:'',permission_mode:'private'})
            agents.push(item.a)
          }
          item.key=existing(item.a)
          if(!item.key){
            if(epoch!==turn)return
            const s=await call('/chat/sessions',{agent_id:item.a.id,title:('交接 · '+host(item.r)+' · '+tool(item.r)).slice(0,48),...(projectID?{project_id:projectID}:{})})
            sessions.unshift(s);item.key=s.id
          }
        }
        if(epoch!==turn)return
        links=await call('/threads',{root,members:items.map(x=>x.key),default:origin})
        if(epoch!==turn)return
        submitted=true
        const results=await Promise.allSettled(items.map(x=>call('/chat/sessions/'+encodeURIComponent(x.key)+'/messages',{content,steer:false})))
        if(epoch!==turn)return
        const failed=items.filter((_,i)=>results[i].status==='rejected')
        let defaultError=false
        if(!once&&!failed.length){
          try{links=await call('/threads',{root,members:[],default:items[0].key})}
          catch{defaultError=true}
        }
        if(epoch!==turn)return
        sent=true;box.value=failed.length?text:''
        d.close()
        record((once?'临时委派':'切换设备')+' → '+items.map(x=>host(x.r)).join('、'),failed.length?'有未确认的发送':'已提交')
        go('agent',root)
        if(defaultError)toast('本条已发送，默认设备未确认，请刷新核对')
        if(failed.length)toast(failed.map(x=>host(x.r)).join('、')+' 未确认，请先核对记录，不要重复发送')
      }catch(e){error.textContent=e.message+'。请核对会话后再试。'}
      finally{busy=false;if(epoch===turn&&!submitted){lock(false);draw();controls();read(epoch)}}
    }
    draw();d.showModal()
  }
  function historyList(){
    $('#recent').innerHTML=visibleSessions().map(s=>{
      const a=bound(chat(primary(s.id))),r=target(a)
      return '<button class="thread '+(page==='agent'&&s.id===id?'chosen':'')+'" data-session="'+esc(s.id)+'"><span>'+esc(s.title||'新对话')+'</span><small>'+esc((s.project_id?projectName(s)+' · ':'')+(r?host(r)+' · '+tool(r):a?.name||'不可用')+(members(s.id).length>1?' · '+members(s.id).length+' 个会话':''))+'</small></button>'
    }).join('')||'<small class="zero">暂无智能对话</small>'
  }
  function leave(){
    handoffDialog?.close()
    resetRoute()
    if(saveProjectDraft){saveProjectDraft();saveProjectDraft=null}
    if($('#prompt'))drafts.set(draftKey(),$('#prompt').value)
    turn++;request++;clearTimeout(pollTimer)
    document.body.removeAttribute('data-agent')
  }
  let nextProject=''
  const draftKey=()=>rootOf(current)||'new:'+projectID
  function open(key){
    document.body.dataset.agent='true'
    resetRoute()
    mode=policy&&!key?'hybrid':''
    timeline=[];activeTasks=[];current=primary(key);readingSession=!!key;readError='';pending=null;previous=''
    const s=chat(current)
    if(problem || (key&&!s)){
      view.innerHTML='<div class="blank">'+tile('triangle-alert')+'<h2>'+esc(problem||'没有找到这个会话')+'</h2>'+loginLink()+'<button data-reload>重新加载</button></div>';return
    }
    projectID=key?s.project_id||'':nextProject
    nextProject=''
    loadResources()
    if(key){
      const a=bound(s);selected=target(a);model=a?.model||'';effort=a?.thinking_level||'';catalog=[];discovery=''
    }else if(mode){
      const personal=runtimes.filter(r=>live(r)&&policy.hosts[r.daemon_id]&&!policy.hosts[r.daemon_id].bound)
      selected=chooseRuntime(personal.filter(r=>r.provider==='codex'))||chooseRuntime(personal)||chooseRuntime()
      setDefault()
    }else if(!selected){selected=chooseRuntime();setDefault()}
    $('#heading').textContent=(s?.project_id?projectName(s)+' · ':'')+(chat(rootOf(key))?.title||s?.title||'智能对话')
    view.className='desk'+(key?' conversation':'')
    view.innerHTML=(key?'<div id="messages" aria-live="polite">正在同步对话…</div>':
      '<div class="greeting"><img src="/logo.svg" alt=""><h1>今天，想完成什么？</h1><p id="availability"></p></div>')+
      '<div class="writer"><form id="compose"><textarea id="prompt" rows="3" maxlength="16000" placeholder="描述任务，或直接提问…" aria-label="给选定设备发送任务"></textarea><div id="recommendation" role="status" hidden></div><div class="controlbar"><button id="mobileSettings" type="button" aria-label="执行设置" aria-haspopup="dialog"></button><div id="choices"></div><button id="submitTask" aria-label="发送任务">'+icon('arrow-up')+'</button></div></form><div class="under"><span id="feedback" role="status"></span><small><span id="keyHint">Enter 发送 · Shift + Enter 换行</span></small></div><details class="routeLog"><summary>调度记录 · 本机最近 30 条</summary><div id="routeHistory"></div></details></div>'+
      (key?'':'<div class="examples">'+[['monitor','查看运行环境','只读查看当前主机名、系统版本和工作目录，不修改文件。'],['database','梳理项目结构','只读列出当前目录的一级子目录并说明项目结构，不修改文件。'],['list-checks','检查代码变更','查看当前项目的 Git 状态，总结未提交的变更，不修改文件。']].map(([i,n,q])=>'<button data-suggest="'+esc(q)+'">'+icon(i)+n+'</button>').join('')+'</div>')
    const box=$('#prompt')
    box.value=drafts.get(draftKey())||''
    showRecords()
    box.oninput=e=>{
      if(current&&threadReady&&!pending?.task_id&&!readingSession&&!readError&&!busy&&!e?.isComposing&&e?.data==='@'&&/(^|\s)@$/.test(box.value)){
        box.value=box.value.slice(0,-1);handoff(true)
      }
      resetRoute();box.style.height='auto';box.style.height=Math.min(180,Math.max(72,box.scrollHeight))+'px';state()}
    box.onkeydown=e=>{
      if(typeof window!=='undefined'&&window.fleetMobile?.touchEnter(e))return
      if(e.key!=='Enter'||e.isComposing||e.keyCode===229||e.shiftKey||e.altKey)return
      e.preventDefault()
      if(!e.repeat&&!pending?.task_id){
        if(current&&box.value.trim()==='/handoff'&&threadReady&&!busy&&!readingSession&&!readError){box.value='';handoff();return}
        $('#compose').requestSubmit()
      }
    }
    $('#compose').onsubmit=e=>{e.preventDefault();if(!$('#submitTask').disabled)pending?.task_id?stop():send()}
    controls()
    if(key)read(turn,true)
    else discover()
  }
  async function discover(force=false){
    const seq=++request
    catalog=[]
    if(!live(selected)){discovery='';controls();return}
    discovery='正在读取模型…';controls()
    const path='/runtimes/'+encodeURIComponent(selected.id)+'/models'
    try{
      let result=await call(path+(force?'?force=true':''),{})
      for(let n=0;n<100&&['pending','running','queued'].includes(result.status);n++){
        await pause(950);if(seq!==request)return
        result=await call(path+'/'+encodeURIComponent(result.id))
      }
      if(seq!==request)return
      if(result.status!=='completed')throw Error()
      catalog=result.models||[]
      discovery=catalog.length?'':result.supported===false?'使用工具默认模型':'未返回模型列表'
    }catch(e){if(seq!==request)return;discovery=e.status?e.message:'无法获取模型列表'}
    controls()
  }
  const levels=()=>catalog.find(m=>m.id===model)?.thinking?.supported_levels||[]
  const picker=(key,label,items,i)=>'<label class="choice" data-caption="'+esc(label)+'" title="'+esc(label)+'">'+icon(i)+'<select aria-label="'+esc(label)+'" id="'+key+'"'+(current||busy?' disabled':'')+'>'+items+'</select>'+(!current?icon('chevron-down'):'')+'</label>'
  function controls(){
    if(!$('#choices'))return
    const group=new Map()
    for(const r of runtimes)if(!group.has(machine(r))||live(r))group.set(machine(r),r)
    if(selected&&!group.has(machine(selected)))group.set(machine(selected),selected)
    const machines=[...group.values()]
    if($('#availability'))$('#availability').innerHTML=dot(live(selected))+esc(machines.filter(live).length)+' 台执行设备在线 · '+runtimes.filter(live).length+' 个工具已连接'
    if(!selected&&current){$('#choices').innerHTML='<button type="button" id="changeTarget">交接到在线设备</button>';$('#changeTarget').onclick=()=>handoff(false);window.fleetMobile?.sync();state();return}
    if(!selected){if($('#mobileSettings'))$('#mobileSettings').textContent='暂无设备';$('#choices').textContent='没有可用的执行设备';state();return}
    const monitorOnly=online().filter(d=>!runtimes.some(r=>onDevice(r,d)))
      .map(d=>option('',d.Name+' · 仅监控',false,true)).join('')
    const list=auto()?[...new Map([selected,...runtimes].filter(r=>live(r)&&policy.hosts[r.daemon_id]).reverse().map(r=>[r.provider,r])).values()]:runtimes.filter(r=>machine(r)===machine(selected))
    if(!list.includes(selected))list.unshift(selected)
    const models=[...catalog]
    if(model&&!models.some(m=>m.id===model))models.unshift({id:model,label:model})
    const options=levels()
    const levelNames={low:'低',medium:'中',high:'高',xhigh:'极高',minimal:'最小'}
    $('#choices').innerHTML=picker('machine','执行设备',(!current&&policy?Object.entries(modes).map(([v,label])=>option('@'+v,label,mode===v)).join(''):'')+machines.map(r=>option(machine(r),host(r)+(live(r)?'':' · 离线'),!auto()&&machine(r)===machine(selected),!live(r))).join('')+monitorOnly,'monitor')+
      picker('runtime','执行工具',list.map(r=>option(r.id,tool(r)+(live(r)?'':' · 离线'),r===selected,!live(r))).join(''),'panels-top-left')+
      picker('model','模型',(selected.provider==='zcode'?option('','请选择模型',!model,true):option('','默认模型',!model))+models.map(m=>option(m.id,m.id,m.id===model)).join(''),'cpu')+
      (options.length||effort?picker('effort','思考强度',option('','默认强度',!effort)+(!options.some(l=>l.value===effort)&&effort?option(effort,levelNames[effort]||effort,true):'')+options.map(l=>option(l.value,levelNames[l.value]||l.label,l.value===effort)).join(''),'sparkles'):'')+
      picker('project','关联项目',option('','无项目',!projectID)+projects.map(p=>option(p.id,p.title,p.id===projectID)).join('')+(projectID&&!projectByID(projectID)?option(projectID,'项目不可用',true,true):'')+(!current?option('new','＋ 新建项目',false):''),'database')+
      (current?'<button type="button" id="changeTarget" title="换设备或工具继续本次对话">交接</button><button type="button" id="delegate" title="临时指定一台或多台设备">@ 仅本条</button>':'<button type="button" aria-label="刷新模型" title="刷新模型" id="reloadModels">'+icon('refresh-cw')+'</button>')
    $('#choices').onchange=e=>{
      if(current||busy)return
      const {id:key,value}=e.target
      resetRoute()
      if(key==='machine'){
        mode=value.startsWith('@')?value.slice(1):''
        if(mode){controls();return}
      }
      if(key==='project'){
        if(value==='new'){go('projects');return}
        drafts.delete(draftKey());projectID=value;loadResources();controls();return
      }
      if(key==='machine'||key==='runtime'){
        selected=key==='machine'?chooseRuntime(runtimes.filter(r=>machine(r)===value)):list.find(r=>r.id===value)
        setDefault();discover()
      }else{
        if(key==='model'){model=value;effort=''}else effort=value
        controls()
      }
    }
    if($('#project')?.parentElement)$('#choices').prepend($('#project').parentElement)
    if($('#reloadModels'))$('#reloadModels').onclick=()=>discover(true)
    if(typeof window!=='undefined')window.fleetMobile?.sync()
    if($('#changeTarget'))$('#changeTarget').onclick=()=>handoff(false)
    if($('#delegate'))$('#delegate').onclick=()=>handoff(true)
    state()
  }
  let readingSession=false,readError=''
  function blocked(){
    if(readError)return readError
    if(auto()){
      if(!selected)return '没有可用工具'
      if(resourceError)return resourceError
      if(selected.provider==='zcode'&&!model)return '请先选择可用的 ZCode 模型'
      if(discovery==='正在读取模型…')return discovery
      return ''
    }
    if(projectWarning())return projectWarning()
    if(!live(selected))return '执行工具不在线，请选择其他设备或工具'
    if(!current&&discovery==='正在读取模型…')return discovery
    if(selected.provider==='zcode'&&!model)return catalog.length?'请先选择 ZCode 模型':'ZCode 缺少模型，请在设备上配置后刷新，或切换到 Codex'
    if(selected.provider==='zcode'&&levels().length&&!effort)return '请选择思考强度'
    if(!current&&selected.provider==='zcode'&&!catalog.length)return '请刷新并确认 ZCode 模型可用'
    if(!current&&catalog.length&&model&&!catalog.some(m=>m.id===model))return '该模型已不可用，请重新选择'
    return ''
  }
  function state(){
    const btn=$('#submitTask')
    if(!btn)return
    const stop=!!pending?.task_id
    for(const el of [$('#changeTarget'),$('#delegate')])if(el){
      el.disabled=busy||stop||readingSession||!!readError||!threadReady
      if(el.disabled)el.title=stop?'本轮结束后可以切换':'等待会话同步'
    }
    const reason=blocked()
    showRoute()
    if($('#keyHint'))$('#keyHint').textContent=(auto()&&!plan?'Enter 推荐':'Enter 发送')+' · Shift + Enter 换行'
    btn.disabled=checking||busy||!!readError||(!stop&&(readingSession||!!reason||!$('#prompt').value.trim()))
    btn.classList.toggle('routing',auto())
    btn.innerHTML=auto()?(checking?'核对中':plan?'确认发送':'推荐设备'):busy?icon('loader'):stop?'<span class="square"></span>':icon('arrow-up')
    btn.setAttribute('aria-label',auto()?btn.innerHTML:stop?'停止本轮所有任务':'发送任务')
    btn.title=btn.getAttribute('aria-label')
    $('#feedback').textContent=readError|| (busy?'正在提交…':stop?activeTasks.length>1?activeTasks.length+' 台设备执行中 · 可停止本轮':({queued:'排队中',waiting_local_directory:'等待目录空闲',dispatched:'已派发'}[pending.status]||'执行中')+' · '+(pending.source?labelFor(pending.source):selected?host(selected):'远端'):readingSession?'正在同步会话…':reason||(auto()?'':[contextLabel(),discovery||projectIssue,!current&&!match()?'首次发送将创建私有智能体':''].filter(Boolean).join(' · ')))
    $('#feedback').classList.toggle('warning',!!reason)
  }
  async function read(epoch,initial=false){
    if(epoch!==turn)return
    try{
      const {tasks,messages:rows}=await gather(current)
      if(epoch!==turn)return
      timeline=rows;activeTasks=tasks
      const task=tasks[0]||{}
      if(epoch!==turn)return
      if(busy){pollTimer=setTimeout(()=>read(epoch),1500);return}
      const pane=$('#messages')
      const bottom=pane.scrollHeight-pane.clientHeight-pane.scrollTop<75
      const hash=JSON.stringify(rows)
      if(previous!==hash){
        previous=hash
        pane.innerHTML=rows.map((m,i)=>'<article class="'+(m.role==='user'?'mine':'reply')+'">'+
          (m.role==='user'?'':'<div class="by"><img alt="" src="/logo.svg">'+esc(labelFor(m.source))+'</div>')+
          '<div class="bubble">'+esc(m.content|| (m.failure_reason?'任务未完成':'（无文本回复）'))+'</div>'+
          (m.failure_reason?'<small class="warning">执行失败 · '+esc(m.failure_reason).slice(0,300)+'</small>':'')+
          '<div class="meta">'+(m.role==='user'?'发往 '+esc(labelFor(m.source))+' · ':'')+esc(date(m.created_at))+'<button aria-label="复制消息" data-copy="'+i+'">'+icon('copy')+'</button></div></article>').join('')||'<small>等待第一条消息</small>'
        if(bottom||initial)pane.scrollTop=pane.scrollHeight
      }
      pending=task;readingSession=false;readError='';state()
      pollTimer=setTimeout(()=>read(epoch),task.task_id?1400:8500)
    }catch(e){
      if(epoch!==turn)return
      readError=e.status===401?e.message:'连接中断，正在重新同步…'
      state()
      if(e.status===401){
        $('#feedback').innerHTML=loginLink()+' 登录后自动恢复'
      }
      pollTimer=setTimeout(()=>read(epoch),e.status===401?15000:4500)
    }
  }
  async function stop(){
    const keys=activeTasks.length?activeTasks.map(t=>t.task_id):[pending.task_id],epoch=++turn
    busy=true;clearTimeout(pollTimer);controls()
    try{await Promise.all(keys.map(key=>call('/tasks/'+encodeURIComponent(key)+'/cancel',{})))}catch(e){toast(e.message)}
    finally{busy=false;controls();if(epoch===turn)read(epoch)}
  }
  async function send(){
    const content=$('#prompt').value.trim()
    if(current&&content==='/handoff'){if(threadReady){$('#prompt').value='';handoff()}return}
    if(!content||busy||checking||blocked()||readingSession||pending?.task_id)return
    if(auto()){
      const confirming=!!plan&&plan.text===content&&plan.projectID===projectID&&plan.model===model&&plan.effort===effort
      const chosen=await recommend(content,confirming)
      if(!chosen||!confirming||!auto()||plan?.id!==chosen.id||$('#prompt').value.trim()!==content)return
      selected=chosen
      if(projectWarning()||!live(selected)){resetRoute();controls();return}
    }
    let agent=match()
    if(!current&&!agent&&!confirm('将为 '+host(selected)+' 上的 '+tool(selected)+' 创建私有智能体，使用所选模型和工具默认权限。继续发送？'))return
    const epoch=++turn,original=current,sourceDraft=draftKey(),box=$('#prompt')
    const preset={name:[selected.name,model,effort].filter(Boolean).join(' · ').slice(0,80),runtime_id:selected.id,model,thinking_level:effort,permission_mode:'private'}
    let session
    clearTimeout(pollTimer);busy=true;box.readOnly=true;controls()
    try{
      if(!original){
        if(!agent){
          agent=await call('/agents',preset)
          agents.push(agent)
        }
        if(epoch!==turn)return
        session=await call('/chat/sessions',{agent_id:agent.id,title:content.slice(0,48),...(projectID?{project_id:projectID}:{})})
        sessions.unshift(session);historyList()
      }
      if(epoch!==turn)return
      const key=original||session.id
      const sent=await call('/chat/sessions/'+encodeURIComponent(key)+'/messages',{content,steer:false})
      if(!original)record((mode?modes[mode]:'手动指定')+' · 已提交 → '+host(selected),tool(selected)+' · '+(model||'默认模型'))
      drafts.delete(sourceDraft)
      if(epoch!==turn)return
      pending={task_id:sent.task_id,status:sent.queued?'queued':'running'}
      box.value='';box.style.height=''
      if(session)go('agent',key)
    }catch(e){
      toast(e.message+'，请先核对会话再重试')
      if(session&&epoch===turn){drafts.set(session.id,content);box.value='';go('agent',session.id)}
    }finally{
      busy=false;box.readOnly=false;controls()
      if(original&&epoch===turn)read(epoch,true)
    }
  }
  function resume(){
    if(document.hidden||busy||page!=='agent'||!current||!$('#messages'))return
    clearTimeout(pollTimer)
    read(++turn)
  }
  document.addEventListener('visibilitychange',resume)
  if(typeof window!=='undefined')window.addEventListener('online',resume)
  document.addEventListener('click',async e=>{
    const btn=e.target.closest('button')
    if(!btn)return
    if(btn.dataset.startproject){nextProject=btn.dataset.startproject;go('agent')}
    if(btn.dataset.session)go('agent',btn.dataset.session)
    if(btn.dataset.suggest){const box=$('#prompt');box.value=btn.dataset.suggest;box.oninput();box.focus()}
    if(btn.hasAttribute('data-reload'))location.reload()
    if(btn.hasAttribute('data-copy')){
      try{await navigator.clipboard.writeText(btn.closest('article').querySelector('.bubble').textContent);toast('已复制')}catch{toast('请手动复制')}
    }
  })
  return {init,open,leave,projectPage,badge,history:historyList,get enabled(){return enabled}}
})()
