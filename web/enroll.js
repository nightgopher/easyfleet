'use strict'
;(()=>{
 const kinds={mac:'我的 Mac',team:'同事的 Mac',phone:'手机或平板',linux:'Linux 工作站',windows:'Windows 工作站'}
 const states={pending:'待审批',active:'已接入',invite:'待使用'}
 async function manage(){
  const dialog=document.createElement('dialog')
  dialog.className='inviteBox'
  dialog.setAttribute('aria-label','邀请与审批')
  dialog.innerHTML='<header><h2>邀请与审批</h2><button id="exitEntry">关闭</button></header><p>邀请只开通本设备的工作台访问。请让使用者登录自己的账号。</p>'+
   '<form><label>设备类型<select name="kind">'+Object.entries(kinds).map(([k,v])=>'<option value="'+k+'">'+v+'</option>').join('')+'</select></label>'+
   '<label>设备名称<input name="name" maxlength="36" placeholder="例如 新 MacBook" required></label><button class="primary">生成邀请链接</button></form>'+
   '<div class="inviteResult" hidden><input aria-label="邀请链接" readonly><button class="primary">复制链接</button><p>15 分钟内有效，仅限一台设备使用。请在目标设备上打开。</p></div>'+
   '<p role="status"></p><header><h3>设备与申请</h3><button id="reloadEntry">刷新</button></header><div class="requests"></div><small>批准前请核对私网 IP。撤销会阻止后续访问，不会删除设备上的数据或撤销独立的服务授权。</small>'
  const find=s=>dialog.querySelector(s)
  const msg=find('[role=status]'),res=find('.inviteResult'),rows=find('.requests')
  document.body.append(dialog);dialog.onclose=()=>dialog.remove();find('#exitEntry').onclick=()=>dialog.close()
  dialog.showModal()
  let busy=false,issued=''
  async function send(body){
   if(busy)return
   busy=true;msg.textContent='正在核对…'
   try{
    const response=await window.fleetRequest('/enroll',body)
    if(!response.ok)throw Error(({401:'请先登录 Multica。',403:'仅工作台管理员能管理邀请。',404:'申请已过期，请刷新。',409:'设备状态已更新，请刷新。'})[response.status]||'请求未完成，请刷新核对。')
    const data=await response.json()
    msg.textContent=''
    if(data.token){
     issued=data.entries.at(-1).id
     find('.inviteResult input').value=location.origin+'/join#'+data.token;res.hidden=false
    }
    if(!data.entries.some(x=>x.id===issued&&x.state==='invite')){res.hidden=true;find('.inviteResult input').value=''}
    rows.replaceChildren()
    if(!data.entries.length)rows.textContent='暂无新设备'
    for(const item of data.entries.slice().reverse()){
     const row=document.createElement('section'),desc=document.createElement('span'),sub=document.createElement('small')
     desc.textContent=item.name
     sub.textContent=[kinds[item.kind],states[item.state],item.ip,item.until?new Date(item.until*1000).toLocaleTimeString()+' 到期':''].filter(Boolean).join(' · ')
     desc.append(sub);row.append(desc);rows.append(row)
     function add(action,text){
      const b=document.createElement('button');b.textContent=text
      if(action==='approve')b.className='primary'
      b.onclick=()=>{if(confirm(text+'「'+item.name+'」'+(item.ip?'（'+item.ip+'）':'')+'？'))send({action,id:item.id})}
      row.append(b)
     }
     if(item.state==='pending')add('approve','批准')
     add('revoke',item.state==='pending'?'拒绝':'撤销')
    }
   }catch(e){msg.textContent=e.message}finally{busy=false}
  }
  find('.inviteResult button').onclick=async()=>{
   const field=find('.inviteResult input')
   try{await navigator.clipboard.writeText(field.value);msg.textContent='邀请链接已复制'}catch{field.select();msg.textContent='请长按复制选中的链接'}
  }
  find('form').onsubmit=e=>{e.preventDefault();send({action:'invite',...Object.fromEntries(new FormData(e.currentTarget))})}
  find('#reloadEntry').onclick=()=>send({action:'list'})
  await send({action:'list'})
 }
 document.addEventListener('click',e=>{if(e.target.closest('[data-enroll]'))manage()})
})()

;(()=>{
 function review(code=''){
  const box=document.createElement('dialog')
  box.className='inviteBox'
  box.setAttribute('aria-label','确认新设备登录')
  box.innerHTML='<header><h2>确认新设备登录</h2><button id="pairClose">关闭</button></header><form><label>电脑显示的配对码<input required autocomplete="off" autocapitalize="characters" maxlength="12" placeholder="ABCDE-FG234"></label><button class="primary">核对设备</button></form><p role="status"></p><div hidden><strong></strong><p></p><button id="denyPair">拒绝</button> <button id="allowPair" class="primary">核对一致，允许登录</button></div>'
  const find=s=>box.querySelector(s)
  document.body.append(box);box.onclose=()=>box.remove()
  find('#pairClose').onclick=()=>box.close();box.showModal()
  const input=find('input'),details=find('div'),status=find('[role=status]')
  input.value=code
  let busy=false,info
  async function send(action){
   if(busy)return
   if(action==='review')code=input.value.toUpperCase().replace(/[\s-]/g,'')
   if(!/^[A-Z2-7]{10}$/.test(code)){status.textContent='请输入电脑显示的 10 位配对码。';return}
   busy=true;status.textContent='正在核对…'
   const buttons=box.querySelectorAll('button:not(#pairClose)')
   buttons.forEach(b=>b.disabled=true)
   try{
    const r=await window.fleetRequest('/pair',{action,code,compare:info?.compare,account:info?.account})
    if(!r.ok)throw Error(({401:'当前浏览器未登录。请在已登录的 EasyFleet 打开「设备 → 确认新设备登录」，输入电脑显示的配对码。',403:'需要使用另一台已登录的工作区成员设备确认。',409:'申请或当前账号已变更，请重新配对。',410:'申请不存在、已失效或已使用。',429:'请求过于频繁，请稍后重试。'})[r.status]||'配对未完成，请重试。')
    find('form').hidden=true
    if(action!=='review'){
     details.hidden=true;status.textContent=action==='approve'?'已确认。请回到电脑，按提示完成本机授权。':'已拒绝登录。'
     return
    }
    info=await r.json()
    details.hidden=false
    const deviceType={mac:'个人 Mac',team:'同事的 Mac',windows:'Windows 工作站'}[info.type]||'电脑'
    status.textContent=info.name+' · '+info.ip+' · '+deviceType
    find('strong').textContent='核对码　'+info.compare
    find('div p').textContent='将以 '+info.account+' 登录这台电脑，允许使用该账号的工作区权限。仅在电脑由你本人使用、核对码一致时确认。请勿代同事授权。'
   }catch(e){status.textContent=e.message}
   finally{buttons.forEach(b=>b.disabled=false);busy=false}
  }
  find('form').onsubmit=e=>{e.preventDefault();send('review')}
  find('#denyPair').onclick=()=>send('reject')
  find('#allowPair').onclick=()=>send('approve')
  if(code)send('review')
 }
 window.reviewFleetPair=review
 document.addEventListener('click',e=>{if(e.target.closest('[data-pair]'))review()})
})()
