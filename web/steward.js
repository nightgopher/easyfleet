'use strict'
// One plan per confirmation. Project scope and ownership are rechecked by the gateway.
window.fleetSteward=async function({key,owner,space,request,recent,open}){
  const root=document.createElement('div')
  root.className='steward'
  view.replaceChildren(root)
  const q=s=>root.querySelector(s)
  root.addEventListener('click',e=>{
    const batch=e.target.closest('[data-batch]')?.dataset.batch
    if(batch)go('steward',batch)
  })
  const storeKey='fleet.steward.'+space+'.'+owner
  let prefs={groups:[],agents:{}}
  try{prefs=JSON.parse(localStorage.getItem(storeKey))||prefs}catch{}
  const savePrefs=()=>{try{localStorage.setItem(storeKey,JSON.stringify(prefs))}catch{toast('无法保存本机偏好')}}
  const modes={research:'只做调研',develop:'开发并验证',pr:'开发并提 PR'}
  const scopes={research:'汇报建议和依据，不改代码',develop:'保留本地改动，不推送',pr:'创建分支并提交审核，不合并、不部署'}
  const states={waiting:'待派发',running:'执行中',done:'已完成',failed:'执行异常',unknown:'提交待核对',blocked:'未派发',checking:'结果待核对',unavailable:'会话或权限不可用'}
  const ticket=key.startsWith('draft-')?key.slice(6):''
  root.innerHTML='<p role="status">正在核对项目成员和在线 Agent…</p>'
  let data
  try{
    data=await request({action:'catalog',ticket})
    if(!Array.isArray(data?.projects))throw Error('管家暂时不可用')
  }catch(e){
    root.innerHTML='<p>'+esc(e.message)+'</p><button data-go="steward">重新加载</button>'
    return
  }
  if(!root.isConnected)return
  const projects=data.projects,project=id=>projects.find(p=>p.id===id)
  const title=id=>project(id)?.title||'项目已不可用'
  const choice=new Map()
  let text=data.draft||'',mode='research',parent='',locked=false,selected=new Set(),review
  const current=p=>p.options.find(a=>a.agent===choice.get(p.id))
  const eligible=p=>current(p)&&(mode==='research'||['项目目录','项目仓库'].includes(p.context))
  const picked=()=>projects.filter(p=>selected.has(p.id)&&eligible(p))
  for(const p of projects){
    const prefer=[prefs.agents[p.id],recent(p.id)]
    choice.set(p.id,prefer.find(id=>p.options.some(a=>a.agent===id))||p.options[0]?.agent)
    if(eligible(p)&&(!prefs.agents[p.id]||choice.get(p.id)===prefs.agents[p.id]))selected.add(p.id)
  }
  function top(){
    return '<div class="stTop"><h1>项目管家</h1><button data-go="steward">'+icon('plus')+'新任务</button></div>'
  }
  function history(){
    return '<section class="stHistory"><h2>最近任务</h2>'+(data.history?.map(b=>'<button data-batch="'+esc(b.id)+'"><span>'+esc(b.text)+'</span><small>'+esc(date(b.at*1000))+'</small>'+icon('chevron-right')+'</button>').join('')||'<small>派发后，你可以在这里查看各个项目的进度和结果。</small>')+'</section>'
  }
  function counts(){
    const n=picked().length
    q('.stCount').textContent='已选 '+n+' / '+projects.length
    q('[data-review]').disabled=!n||!text.trim()||n>100
    q('[data-review]').textContent=n>100?'每批最多 100 个项目':'预览任务'+(n?' · '+n:'')
  }
  function rows(){
    const visible=parent?projects.filter(p=>choice.has(p.id)):projects
    q('.stRows').innerHTML=visible.map(p=>{
      const ok=eligible(p)
      const hint=p.options.length?ok?prefs.agents[p.id]&&!p.options.some(a=>a.agent===prefs.agents[p.id])?'上次的 Agent 不可用，请确认新选择':p.context:'未关联代码，仅支持调研':!p.version?p.context:'没有匹配的在线私人 Agent'
      return '<div class="stRow"><label><input type="checkbox" data-pick="'+esc(p.id)+'" '+(ok?selected.has(p.id)?'checked':'':'disabled')+'><span><b>'+esc(p.title)+'</b><small>'+(p.joined?'已加入':'我创建的')+' · '+esc(hint)+'</small></span></label>'+
        (p.options.length?'<select aria-label="'+esc(p.title)+' 执行 Agent" data-target="'+esc(p.id)+'" '+(parent?'disabled':'')+'>'+p.options.map(a=>'<option value="'+esc(a.agent)+'" '+(choice.get(p.id)===a.agent?'selected':'')+'>'+esc(a.name)+'</option>').join('')+'</select>':'<button data-go="projects">查看项目</button>')+'</div>'
    }).join('')||'<p>暂无符合条件的项目。<button data-go="projects">前往项目空间</button></p>'
    counts()
  }
  function editor(){
    root.innerHTML='<div class="stTop"><h1>'+(parent?'继续跟进':'给项目安排任务')+'</h1><button data-history>'+icon('history')+'最近任务</button></div>'+
      (ticket&&!data.draft?'<p class="stWarn">飞书草稿已过期或账号不匹配，请重新发起。</p>':'')+
      '<section class="stCompose"><textarea maxlength="3000" aria-label="任务目标" placeholder="例如，调研同类产品的新思路，结合各自的产品现状，提出三项值得做的改进。">'+esc(text)+'</textarea>'+
      '<div class="stBar"><select aria-label="执行范围" data-mode>'+Object.entries(modes).map(([v,n])=>'<option value="'+v+'" '+(mode===v?'selected':'')+'>'+n+'</option>').join('')+'</select><button class="primary" data-review>预览任务</button></div></section>'+
      '<small class="stHint">'+esc(scopes[mode])+'。执行范围作为指令交给 Agent，实际权限沿用设备配置。</small>'+
      '<div class="stTop"><h2>'+(parent?'沿用原会话':'我的产品')+'</h2><small class="stCount"></small></div>'+
      (data.misses?'<p class="stWarn">'+data.misses+' 个项目未能核实成员身份，已跳过。<button data-go="steward">刷新</button></p>':'')+
      '<div class="stBar stTools"><button data-all>全选可用</button><button data-none>清空</button>'+
      (parent?'':'<select aria-label="常用项目组" data-group><option value="">常用组</option>'+prefs.groups.map((g,i)=>'<option value="'+i+'">'+esc(g.name)+'</option>').join('')+'</select><button data-save>存为组</button><button data-remove hidden>删除组</button>')+
      '</div><div class="stRows"></div>'+history()
    rows()
    q('textarea').oninput=e=>{text=e.target.value;review=null;counts()}
    q('[data-mode]').onchange=e=>{mode=e.target.value;editor()}
    q('[data-history]').onclick=()=>q('.stHistory').scrollIntoView({block:'start'})
    q('[data-all]').onclick=()=>{selected=new Set(projects.filter(eligible).map(p=>p.id));rows()}
    q('[data-none]').onclick=()=>{selected.clear();rows()}
    q('.stRows').onchange=e=>{
      const {pick,target}=e.target.dataset
      if(pick)e.target.checked?selected.add(pick):selected.delete(pick)
      if(target)choice.set(target,e.target.value)
      counts()
    }
    if(!parent){
      const group=q('[data-group]')
      group.onchange=()=>{
        q('[data-remove]').hidden=!group.value
        if(group.value!==''){selected=new Set(prefs.groups[+group.value].ids);rows()}
      }
      q('[data-remove]').onclick=()=>{if(group.value!==''&&confirm('删除此常用组？项目本身会保留。')){prefs.groups.splice(+group.value,1);savePrefs();editor()}}
      q('[data-save]').onclick=()=>{
        const ids=picked().map(p=>p.id)
        if(!ids.length)return toast('请先选择项目')
        const name=prompt('在本机保存这组项目，输入组名')?.trim()
        if(!name)return
        if(prefs.groups.some(g=>g.name===name))return toast('已有同名组')
        prefs.groups.push({name,ids});savePrefs();editor()
      }
    }
    q('[data-review]').onclick=preview
  }
  function preview(){
    const list=picked()
    if(!list.length||!text.trim())return
    review={id:ticket&&data.draft&&!parent?ticket:crypto.randomUUID(),text:text.trim(),mode,parent,lines:list.map(p=>({project:p.id,agent:current(p).agent,pin:current(p).pin,version:p.version}))}
    root.innerHTML='<div class="stTop"><h1>确认派发</h1><button data-edit>'+icon('arrow-left')+'返回修改</button></div>'+
      '<div class="stSummary"><b>'+modes[mode]+' · '+list.length+' 个项目</b><p>'+esc(text)+'</p><small>'+scopes[mode]+'。'+(parent?'继续各自的原会话。':'每个项目创建独立会话，不共享其他项目的回复。')+'</small></div>'+
      list.map(p=>'<div class="stReview"><b>'+esc(p.title)+'</b><small>'+esc(current(p).name)+'</small></div>').join('')+
      (projects.length>list.length&&!parent?'<p class="stHint">其余 '+(projects.length-list.length)+' 个项目不会收到本次任务。</p>':'')+
      '<p role="status"></p><button class="primary stSubmit" data-confirm>确认派发给 '+list.length+' 个项目</button>'
    view.scrollTop=0
    q('[data-edit]').onclick=editor
    q('[data-confirm]').onclick=async()=>{
      if(locked)return
      locked=true
      q('[data-edit]').disabled=q('[data-confirm]').disabled=true
      q('[role=status]').textContent='正在提交，请勿重复派发…'
      try{
        await request({action:'start',batch:review})
        for(const l of review.lines)prefs.agents[l.project]=l.agent
        savePrefs()
        if(root.isConnected)go('steward',review.id)
      }catch(e){
        if(!root.isConnected)return
        if(e.status===409){toast('此批次已提交，正在打开原任务');return go('steward',review.id)}
        q('[role=status]').textContent='提交未确认，先查看进度。重试会沿用同一批次。'
        q('[data-confirm]').disabled=false
        q('[data-confirm]').textContent='重试本次提交'
        const btn=document.createElement('button')
        btn.textContent='核对进度';btn.onclick=()=>go('steward',review.id)
        q('[role=status]').append(btn)
        locked=false
      }
    }
  }
  const done=new Set()
  let first=true,loading=false,timer
  async function refresh(){
    if(!root.isConnected||loading||parent)return
    clearTimeout(timer)
    if(document.hidden){timer=setTimeout(refresh,8000);return}
    loading=true
    try{
      const b=await request({action:'status',batch:{id:key}})
      if(!root.isConnected||parent)return
      const finished=b.lines.filter(l=>l.state==='done')
      const active=b.lines.filter(l=>['waiting','running','checking'].includes(l.state)).length
      const issues=b.lines.length-active-finished.length
      if(first){
        root.innerHTML=top()+'<section class="stSummary"><b>'+modes[b.mode]+' · '+esc(date(b.at*1000))+'</b><p>'+esc(b.text)+'</p><div class="stProgress"></div></section><div class="stTop"><h2>项目结果</h2><button data-refresh>刷新</button></div><div class="stResults"></div><p role="status"></p><button class="primary stSubmit" data-next>继续跟进</button>'+history()
        q('[data-refresh]').onclick=refresh
        first=false
      }
      q('.stProgress').innerHTML='<progress value="'+finished.length+'" max="'+b.lines.length+'"></progress><small>'+finished.length+' / '+b.lines.length+' 已完成 · '+active+' 进行中 · '+issues+' 待关注</small>'
      q('.stResults').innerHTML=b.lines.map(l=>{
        const follow=l.state==='done'&&project(l.project)?.version===l.version&&project(l.project)?.options.some(a=>a.agent===l.agent&&a.pin===l.pin)
        if(!follow)done.delete(l.project)
        return '<article><div class="stTop"><label>'+(follow?'<input aria-label="继续跟进 '+esc(title(l.project))+'" type="checkbox" data-follow="'+esc(l.project)+'" '+(done.has(l.project)?'checked':'')+'>':'')+'<b>'+esc(title(l.project))+'</b></label><small class="'+(l.state==='done'?'stGood':'stWarn')+'">'+esc(states[l.state])+'</small></div>'+
          (l.result?'<p>'+esc(l.result)+'</p>':'')+(l.state==='blocked'?'<small>请核对成员、设备、目录或会话忙碌状态后重新安排。</small>':'')+
          (l.state==='unknown'?'<small>未能确认送达，请先核对会话，避免重复派发。</small>':'')+
          (l.session?'<button data-open="'+esc(l.session)+'">查看会话 '+icon('chevron-right')+'</button>':'')+'</article>'
      }).join('')
      q('[role=status]').textContent=finished.length?'勾选已完成的项目，继续在原会话跟进。':''
      q('[data-next]').disabled=!done.size
      q('.stResults').onchange=e=>{
        const pid=e.target.dataset.follow
        e.target.checked?done.add(pid):done.delete(pid)
        q('[data-next]').disabled=!done.size
      }
      q('.stResults').onclick=e=>{
        const sid=e.target.closest('[data-open]')?.dataset.open
        if(sid)open(sid).catch(e=>toast(e.message))
      }
      q('[data-next]').onclick=()=>{
        clearTimeout(timer);parent=b.id;selected=new Set(done);choice.clear()
        for(const l of finished)if(done.has(l.project))choice.set(l.project,l.agent)
        editor();view.scrollTop=0;q('textarea').focus()
      }
      if(active&&Date.now()/1000-b.at<86400)timer=setTimeout(refresh,10000)
    }catch(e){
      if(!root.isConnected||parent)return
      if(first)root.innerHTML=top()+'<p role="status"></p><button data-refresh>重新核对</button>'+history()
      q('[role=status]').textContent='进度暂不可用，请核对登录和网络。'
      q('[data-refresh]').onclick=refresh
    }finally{loading=false}
  }
  if(key&&!ticket)refresh()
  else editor()
}
