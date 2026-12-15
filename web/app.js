'use strict'
const $=s=>document.querySelector(s), view=$('#view'), input=$('#input')
const icon=n=>'<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round">'+icons[n]+'</svg>'
const esc=v=>String(v??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;').replaceAll("'","&#39;")
const date=t=>new Date(t).toLocaleString('zh-CN',{month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit',hour12:false})
const clock=t=>new Date(t).toLocaleTimeString('zh-CN',{hour12:false})
let pages={overview:['工作台','layout-dashboard'],chat:['中央智能体','messages-square'],devices:['设备中心','monitor-smartphone'],tasks:['任务中心','list-checks']}
const tasks={running:'分析中',done:'已完成',failed:'未完成'}
const prompts=[['activity','帮我巡检所有设备，哪些需要关注？'],['chart-no-axes-combined','比较最近一小时的 CPU 和内存占用'],['hard-drive','哪台设备的剩余磁盘空间最多？']]
let snap=null,devices=[],jobs=[],scope='',filter='',page='',id='',sending=false,offline=true,reading=false,lastJobs='',chartID='',chart=null,timer
const online=()=>devices.filter(d=>d.Online),alerts=()=>snap?.Alerts?.filter(a=>a.State==='open')||[]
const device=k=>devices.find(d=>d.ID===k),name=k=>k?(device(k)?.Name||'历史设备'):'全部设备'
const os=d=>({linux:'Linux',android:'Android'}[d.OS]||d.OS)
const kind=d=>d.OS==='android'?'smartphone':d.OS==='macOS'?'laptop':'server'
const dot=b=>'<i class="dot '+(b?'on':'')+'"></i>'
const tile=n=>'<span class="tile">'+icon(n)+'</span>'
const gb=b=>(b/1073741824).toFixed(1)+' GiB'
function toast(s){clearTimeout(timer);$('#toast').textContent=s;$('#toast').hidden=false;timer=setTimeout(()=>$('#toast').hidden=true,3600)}
async function api(url,options){let r=await fetch('/api/'+url,options);if(!r.ok)throw Error((await r.text()).trim()||'请求失败');return r.json()}
function close(){document.body.className='';$('#picker').hidden=true}
function go(p,k=''){close();let h='#'+p+(k?'/'+k:'');if(location.hash===h)route();else location.hash=h}
function meter(label,v){
 const val=Math.round(v),ok=Number.isFinite(val)
 return '<div class="meter '+(ok&&val>=85?'warn':'')+'">'+label+'<b>'+(ok?val+'%':'—')+'</b><i><u style="width:'+(ok?Math.min(100,Math.max(0,val)):0)+'%"></u></i></div>'
}
function meters(d){
 let m=d.Metrics
 if(!m)return '<small>'+(!d.Online?'设备离线':d.Agent?.Stale?'采样过期':d.OS==='android'?'Android 暂无资源监控':'暂无资源采样')+'</small>'
 return '<div class="meters">'+meter('CPU',m.CPU)+meter('内存',100*m.Memory.Used/m.Memory.Total)+meter('磁盘',100*m.Disk.Used/m.Disk.Total)+'</div>'
}
function box(d){
 return '<button class="box" data-device="'+esc(d.ID)+'"><div class="title"><span class="tile">'+icon(kind(d))+dot(d.Online)+'</span><div><b class="truncate">'+esc(d.Name)+'</b><small>'+esc(os(d))+' · '+(d.Online?'在线':'离线')+(d.Self?' · 主机':'')+dispatch.badge(d)+'</small></div>'+icon('chevron-right')+'</div>'+meters(d)+'</button>'
}
function rail(){
 const open=$('aside details')?.open
 $('#sync').innerHTML=offline?'<i class="dot bad"></i>待同步':dot(true)+clock(snap.GeneratedAt)+' 更新'
 $('#rail').innerHTML='<div class="railhead"><strong>设备状态</strong><span>'+online().length+' / '+devices.length+' 在线</span><button data-refresh aria-label="刷新指标">'+icon('refresh-cw')+'</button></div><div class="railbody">'+(offline?'<p class="warning">数据连接中断，请刷新</p>':online().map(box).join(''))+(devices.some(d=>!d.Online)?'<details '+(open===false?'':'open')+'><summary>离线设备 · '+(devices.length-online().length)+'</summary>'+devices.filter(d=>!d.Online).map(d=>'<button class="off" data-device="'+esc(d.ID)+'">'+icon(kind(d))+'<span class="truncate">'+esc(d.Name)+'</span>'+dot(false)+'</button>').join('')+'</details>':'')+'<a href="/bield" target="_blank" rel="noopener noreferrer">'+icon('panels-top-left')+'打开 Bield 看板 '+icon('external-link')+'</a></div>'
}
function sidebar(){
 if(dispatch.enabled){
   $('.profile small').textContent=page==='chat'?'EasyAgent Core':'Multica · 私有空间'
   $('#fresh').innerHTML=icon('plus')+(page==='chat'?'新巡检':'新对话')
   $('.cap').textContent=page==='chat'?'最近巡检':'最近对话'
 }
 $('#nav').innerHTML=Object.entries(pages).map(([k,[n,i]])=>'<button class="'+(page===k?'active':'')+'" data-go="'+k+'">'+icon(i)+n+(k==='devices'?'<em>'+devices.length+'</em>':'')+'</button>').join('')
 if(dispatch.enabled && page!=='chat')return dispatch.history()
 const recent=new Map()
 for(const j of jobs){let q=recent.get(j.Thread)||j.Question;recent.delete(j.Thread);recent.set(j.Thread,q)}
 $('#recent').innerHTML=[...recent].reverse().map(([t,q])=>'<button data-thread="'+esc(t)+'" title="'+esc(q)+'"><span>'+esc(q)+'</span></button>').join('')||'<small style="padding:12px">暂无对话</small>'
}
function select(k){
 scope=k;$('#scope').innerHTML=icon('at-sign')+'<span class="truncate">'+esc(name(k))+'</span>'+icon('chevron-down')
 $('#picker').hidden=true
}
function welcome(){
 return '<div class="welcome"><div class="mark"><img src="/logo.svg" alt=""></div><h1>今天，想了解哪台设备？</h1><p>'+(offline?'等待 Bield 数据同步':'已连接 <b>'+online().length+'</b> 台设备，'+(alerts().length?'<b>'+alerts().length+'</b> 条提醒待关注':'暂无待处理提醒'))+'</p><div class="prompts">'+prompts.map(([i,text],n)=>'<button data-prompt="'+n+'">'+tile(i)+text+icon('arrow-up-right')+'</button>').join('')+'</div>'
}
function chat(){
 const thread=jobs.filter(j=>j.Thread===id)
 const busy=sending||thread.some(j=>j.State==='running')
 $('#send').disabled=busy||offline
 $('#send').innerHTML=icon(busy?'loader':'arrow-up')
 view.className=thread.length?'':'home'
 if(!thread.length){view.innerHTML=welcome();return}
 view.innerHTML='<div class="chat">'+thread.map(j=>'<div id="run-'+esc(j.ID)+'"><div class="question"><small>'+esc(name(j.Device))+' · '+date(j.Created)+'</small><span>'+esc(j.Question)+'</span></div><div class="reply"><h3><img src="/logo.svg" alt="">中央智能体</h3><div class="answer">'+(j.State==='running'?'正在分析本轮设备采样…':esc(j.Answer))+'</div><small>采样于 '+clock(j.Sample)+' · '+esc(name(j.Device))+(j.Done?' · 用时 '+Math.round((Date.parse(j.Done)-Date.parse(j.Created))/1000)+' 秒':'')+(j.State==='failed'?'<button data-retry="'+esc(j.ID)+'">重试</button>':'<button data-device="'+esc(j.Device)+'">查看设备 '+icon('arrow-up-right')+'</button>')+'</small></div></div>').join('')+'</div>'
}
function rows(list){
 return '<div class="list">'+(list.map(j=>'<button class="item" data-run="'+esc(j.ID)+'">'+tile(j.State==='running'?'loader':j.State==='failed'?'triangle-alert':'circle-check')+'<div><b class="truncate">'+esc(j.Question)+'</b><small>'+esc(name(j.Device))+' · '+date(j.Created)+'</small></div><span class="state">'+tasks[j.State]+'</span>'+icon('chevron-right')+'</button>').join('')||'<p class="blank">暂无分析任务</p>')+'</div>'
}
function taskpage(){
 view.innerHTML='<div class="section"><div><h1>分析任务</h1><p>每轮对话的执行状态与结果</p></div><button class="primary" data-new>发起对话</button></div><div class="tabs">'+Object.entries({'':'全部',...tasks}).map(([key,title])=>'<button data-filter="'+key+'" class="'+(filter===key?'active':'')+'">'+title+' '+jobs.filter(j=>!key||j.State===key).length+'</button>').join('')+'</div>'+rows([...jobs].reverse().filter(j=>!filter||j.State===filter))
}
function alertText(a){
 let d=device(a.DeviceID)
 if(/disk .*full/i.test(a.Title)&&d?.Metrics){let b=d.Metrics.Disk;return esc(d.Name)+' 磁盘占用 '+Math.round(b.Used*100/b.Total)+'%，剩余 '+gb(b.Total-b.Used)}
 if(/is offline/i.test(a.Title)&&d)return esc(d.Name)+' 已离线'
 return esc(a.Title)
}
function overview(){
 view.innerHTML='<div class="section"><div><h1>设备概览</h1><p>'+online().length+' 台在线 · '+(devices.length-online().length)+' 台离线</p></div><button class="primary" data-prompt="0">'+icon('scan-line')+'巡检全部设备</button></div><div class="grid">'+online().map(box).join('')+'</div><div class="section"><h2>待关注 · '+alerts().length+'</h2></div><div class="list">'+(alerts().map(a=>'<button class="item" data-device="'+esc(a.DeviceID)+'"><span class="warning">'+icon('triangle-alert')+'</span><div>'+alertText(a)+'</div>'+icon('chevron-right')+'</button>').join('')||'<p>暂无提醒</p>')+'</div><div class="section"><h2>最近任务</h2><button data-go="tasks">全部 '+icon('arrow-up-right')+'</button></div>'+rows(jobs.slice(-3).reverse())
}
function plot(label,ps){
 let data=(ps||[]).filter(p=>p.V!=null)
 if(!data.length)return '<p>'+label+' 暂无历史采样</p>'
 let end=Math.ceil(Date.now()/60000)*60000
 const x=p=>400*(1+(p.Ts-end)/3600000),y=p=>100-p.V
 const points=data.map((p,i)=>((i&&p.Ts-data[i-1].Ts<100000)?'L':'M')+x(p)+' '+y(p)).join(' ')
 return '<div class="box"><b>'+label+'</b><small>最高 '+Math.max(...data.map(p=>p.V)).toFixed(1)+'% · '+data.length+' 个采样点</small><svg class="plot" viewBox="0 -5 405 110" preserveAspectRatio="none" role="img" aria-label="'+label+'趋势"><path d="M0 0 H405 M0 50 H405 M0 100 H405" stroke="#dde8e3"/><path d="'+points+'" stroke="#0a9073" fill="none" stroke-width="2" vector-effect="non-scaling-stroke"/>'+data.map(p=>'<circle cx="'+x(p)+'" cy="'+y(p)+'" r="2" fill="#0a9073"><title>'+clock(p.Ts)+' · '+p.V.toFixed(1)+'%</title></circle>').join('')+'</svg><small>1 小时前 <span style="float:right">现在</span></small></div>'
}
function detail(d){
 const m=d.Metrics
 const stat=(k,v)=>'<div class="stat"><span>'+k+'</span><b>'+esc(v)+'</b></div>'
 const size=b=>b.Total?gb(b.Used)+' / '+gb(b.Total):'未知'
 view.innerHTML='<button data-go="devices">'+icon('arrow-left')+'所有设备</button><div class="section stats"><div><h1>'+esc(d.Name)+'</h1><p>'+dot(d.Online)+' '+(d.Online?'在线':'离线')+' · '+esc(d.Info.OSVersion||os(d))+'</p></div><button data-ask="'+esc(d.ID)+'" class="primary">'+icon('messages-square')+'询问这台设备</button></div><div class="box">'+meters(d)+(m?stat('内存已用 / 总量',size(m.Memory))+stat('磁盘已用 / 总量',size(m.Disk))+stat('剩余磁盘',gb(m.Disk.Total-m.Disk.Used))+stat('运行时间',Math.floor(m.Uptime/86400)+' 天 '+Math.floor(m.Uptime%86400/3600)+' 小时')+stat('采样时间',clock(m.At)):'')+'</div><div class="section"><h2>最近一小时</h2></div><div id="history" class="grid"></div>'
 if(chartID!==d.ID){chartID=d.ID;chart=null;getHistory(d.ID)}
 charts()
}
function charts(){if($('#history'))$('#history').innerHTML=chart?(plot('CPU',chart.CPU)+plot('内存',chart.Memory)):'正在获取采样…'}
async function getHistory(k){let h=await api('history/'+encodeURIComponent(k)).catch(()=>({}));if(k===chartID){chart=h;charts()}}
function display(){
 $('footer').hidden=page!=='chat';view.className=''
 if(page==='agent')return dispatch.open(id)
 if(page==='projects')return dispatch.projectPage()
 if(page==='chat')chat()
 else if(page==='tasks')taskpage()
 else if(offline)view.innerHTML='<button data-refresh>数据暂时不可用，点击重试</button>'
 else if(page==='overview')overview()
 else if(device(id))detail(device(id))
 else view.innerHTML='<div class="section"><h1>全部设备 · '+devices.length+'</h1></div><div class="grid">'+devices.map(box).join('')+'</div>'
}
let focusRun=''
function route(){
 const a=location.hash.slice(1).split('/')
 window.fleetMobile?.closeSheet();dispatch.leave();page=Object.hasOwn(pages,a[0])?a[0]:dispatch.enabled?'agent':'chat';id=a[1]||''
 document.title='EasyFleet · '+pages[page][0];$('#heading').textContent=pages[page][0]
 close();filter='';chartID='';rail();sidebar();select(page==='chat'&&id?jobs.filter(j=>j.Thread===id).at(-1)?.Device||'':'');display()
 window.fleetMobile?.render()
 view.scrollTop=page==='chat'?view.scrollHeight:0
 if(focusRun){document.getElementById('run-'+focusRun)?.scrollIntoView();focusRun=''}
}
async function refresh(){
 if(reading)return;reading=true
 try{snap=await api('status');devices=snap.Devices;offline=false}catch{offline=true;devices=[];snap=null}
 reading=false;rail();sidebar()
 if(!page||page==='agent'||page==='projects')return
 if(page!=='chat'||!id)display();else $('#send').disabled=offline||sending||jobs.some(j=>j.Thread===id&&j.State==='running')
 if(chartID)getHistory(chartID)
}
async function loadJobs(){
 const next=await api('jobs');const hash=JSON.stringify(next)
 if(hash===lastJobs)return
 const bottom=view.scrollHeight-view.scrollTop-view.clientHeight<100
 jobs=next;lastJobs=hash;sidebar()
 if(page&&page!=='devices'&&page!=='agent'&&page!=='projects'){display();if(bottom&&page==='chat')view.scrollTop=view.scrollHeight}
}
async function send(question,thread,deviceID){
 if(sending||offline){toast(offline?'等待数据恢复':'正在提交');return}
 if(!question.trim()){input.focus();return}
 sending=true;$('#send').disabled=true
 try{
 let job=await api('jobs',{method:'POST',headers:{'Content-Type':'application/json','X-Fleet':'1'},body:JSON.stringify({Question:question.trim(),Device:deviceID,Thread:thread})})
 input.value='';input.style.height='';if(!jobs.some(j=>j.ID===job.ID))jobs.push(job)
 go('chat',job.Thread)
 }catch(e){toast(e.message)}
 finally{sending=false;if(page==='chat')chat()}
}
function choose(){
 let p=$('#picker')
 p.innerHTML=['',...devices.map(d=>d.ID)].map(k=>'<button data-pick="'+esc(k)+'">'+icon(k?kind(device(k)):'network')+esc(name(k))+(scope===k?icon('check'):'')+'</button>').join('')
 p.hidden=!p.hidden
}
$('#menu').onclick=()=>document.body.classList.toggle('left')
$('#side').onclick=()=>document.body.classList.toggle('right')
$('#menu').innerHTML=icon('menu');$('#side').innerHTML=icon('panel-right');$('#fresh').innerHTML=icon('plus')+'新对话'
$('#shade').onclick=close;$('#scope').onclick=choose
$('#composer').onsubmit=e=>{e.preventDefault();if(!$('#send').disabled)send(input.value,id,scope)}
input.onkeydown=e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing&&e.keyCode!==229){e.preventDefault();if(e.repeat)return;$('#composer').requestSubmit()}}
input.oninput=()=>{if(input.value.endsWith('@')){input.value=input.value.slice(0,-1);$('#picker').hidden=true;choose()}input.style.height='auto';input.style.height=Math.min(150,Math.max(48,input.scrollHeight))+'px'}
document.onkeydown=e=>{if(e.key==='Escape')close()}
document.onclick=e=>{
 if(!e.target.closest('#scope,#picker'))$('#picker').hidden=true
 let btn=e.target.closest('button');if(!btn)return
 let a=btn.dataset
 if('go'in a)go(a.go)
 if('new'in a){if(dispatch.enabled && page!=='chat')go('agent');else{input.value='';go('chat');input.focus()}}
 if('device'in a)go('devices',a.device)
 if('thread'in a)go('chat',a.thread)
 if('filter'in a){filter=a.filter;taskpage()}
 if('run'in a){focusRun=a.run;go('chat',jobs.find(j=>j.ID===a.run).Thread)}
 if('ask'in a){history.pushState(null,'','#chat');route();select(a.ask);input.focus()}
 if('pick'in a){select(a.pick);input.focus()}
 if('prompt'in a)send(prompts[a.prompt][1],'',page==='chat'?scope:'')
 if('retry'in a){let j=jobs.find(j=>j.ID===a.retry);send(j.Question,j.Thread,j.Device)}
 if('refresh'in a)refresh()
}
window.onhashchange=route
async function poll(){try{await loadJobs()}catch{toast('任务记录暂时无法同步')}setTimeout(poll,jobs.some(j=>j.State==='running')?1700:8000)}
async function boot(){await Promise.all([dispatch.init(),refresh(),loadJobs().catch(()=>{})]);route();$('#launch')?.remove();document.body.removeAttribute('data-starting');poll();setInterval(refresh,15000)}
boot()
