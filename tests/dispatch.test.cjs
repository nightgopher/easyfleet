const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const vm = require('node:vm')
const { execFileSync } = require('node:child_process')

async function setup({status=200,history=false,auto=false,background=false,onToast}={}){
  const nodes = new Map()
  function $(key) {
    if (!nodes.has(key)) nodes.set(key, {buttons:[],append(b){this.buttons.push(b.textContent)},setAttribute(){},getAttribute(){},focus(){},style:{},classList:{add(){},remove(){},toggle(){},contains(){return false}},value:'',firstChild:{append(){}},lastChild:{}})
    return nodes.get(key)
  }
  const runtimes = ['a','b','z'].map(id=>({
    id,workspace_id:'w',owner_id:'me',provider:id==='z'?'zcode':'codex',
    name:id==='a'?'Codex (one)':id==='b'?'Codex (two)':'ZCode (two)',
    daemon_id:id==='a'?'one':'two',status:'online'
  }))
  const agents = runtimes.map(r=>({
    id:'agent-'+r.id,runtime_id:r.id,workspace_id:'w',owner_id:'me',
    permission_mode:'private',model:r.id==='z'?'':'test-model'
  }))
  const fixtures = {
    '/me':{id:'me'},'/workspaces':[{slug:'easyfleet',id:'w'}],
    '/projects':{projects:[{id:'p',workspace_id:'w',title:'Unit'}]},
    '/projects/p/resources':{resources:[{resource_type:'local_directory',resource_ref:{daemon_id:'two',local_path:'/work/unit'}}]},
    '/threads':{},'/runtimes':runtimes,'/agents':agents,'/chat/sessions':history?[{id:'s',workspace_id:'w',status:'active',agent_id:'agent-a'}]:[],
    '/chat/sessions/s/pending-task':{},'/chat/sessions/s/messages':[]
  }
  if(auto)fixtures['/routing']={hosts:{one:{os:'linux'},two:{os:'mac'}},terms:['执行','xcrun','macos']}
  const writes=[]
  async function fetch(url,opts){
    const path=url.split('?')[0].slice('/dispatch'.length)
    if(status!==200||fixtures.fail===path)return {ok:false,status:fixtures.fail?502:status,json:async()=>({})}
    let data=fixtures[path]
    if(path==='/meetings'&&JSON.parse(opts.body).action==='expert-list')data={roles:[],contexts:background?[{id:'x',rev:1,name:'售前专家'}]:[]}
    else if(path==='/meetings'&&JSON.parse(opts.body).action==='expert-context'){
      assert.deepEqual(JSON.parse(opts.body),{action:'expert-context',id:'x',rev:1})
      data={name:'售前专家',context:'按条款整理'}
    }
    else if(path==='/folders'&&fixtures.inspect){
      const {daemon,parts}=JSON.parse(opts.body)
      data=parts.length?{path:'/work/unit',git:fixtures.inspect[daemon]}:{names:['work']}
    }else if(path==='/routing'&&opts.method==='POST'){
      fixtures.tags=JSON.parse(opts.body)
      data=fixtures.result||{platform:'mac',confidence:0.99}
    }else if(path.endsWith('/models'))data={status:'completed',models:path.includes('/z/')?[]:[{id:'test-model'}]}
    else if(opts.method==='POST'){
      writes.push([path,JSON.parse(opts.body)])
      data=path==='/chat/sessions'?{id:'session',agent_id:'agent-b'}:{task_id:'task'}
    }
    assert.ok(data,path)
    return {ok:true,status:200,json:async()=>data}
  }
  let tick,retry
  if(background)$('#expertPicker').isConnected=true
  const context=vm.createContext({$,fetch,TextEncoder,AbortSignal,File,Blob,Uint8Array,Uint32Array,DataView,CompressionStream,Response,window:{fleetApiOrigin:"https://scheduler.example",addEventListener(){}},date:String,tile:String,setTimeout(fn){retry=fn},view:{},pages:{},document:{createElement:()=>({firstChild:{},lastChild:{},setAttribute(){},prepend(){}}),cookie:'',body:{dataset:{}},addEventListener(){}},
    page:'agent',id:'',setInterval(fn){tick=fn},clearTimeout,online:()=>[],esc:String,icon:String,dot:String,go(){},toast:onToast||assert.fail})
  vm.runInContext(fs.readFileSync(__dirname+'/../web/dispatch.js','utf8')+';globalThis.app=dispatch',context)
  const app=context.app
  await app.init()
  app.open(history?'s':'')
  const ready=()=>new Promise(resolve=>setImmediate(resolve))
  await ready()
  const change=(id,value)=>$('#choices').onchange({target:{id,value}})
  return {$,app,context,retry:()=>retry(),writes,change,ready,fixtures,tick,nodes}
}
test('changing device binds the next session to that device and rejects an unconfigured tool', async () => {
  const {$,writes,change,ready}=await setup()
  change('machine','two')
  await ready()
  change('runtime','z')
  await ready()
  $('#prompt').value='test'
  $('#prompt').oninput()
  assert.equal($('#submitTask').disabled,true)
  assert.match($('#feedback').textContent,/ZCode/)
  change('runtime','b')
  await ready()
  assert.equal($('#submitTask').disabled,false)
  $('#compose').onsubmit({preventDefault(){}})
  await ready()
  assert.deepEqual(writes,[
    ['/chat/sessions',{agent_id:'agent-b',title:'test'}],
    ['/chat/sessions/session/messages',{content:'test',steer:false}]
  ])
})

test('only supported runtimes appear and a removed runtime cannot receive tasks', async()=>{
  const {$,tick,fixtures,nodes}=await setup()
  nodes.set('#choices :focus',null)
  const rs=fixtures['/runtimes']
  rs.push({...rs[0],name:'Example CLI (one)',provider:'unseen',id:'new'})
  await tick()
  assert.doesNotMatch($('#choices').innerHTML,/Example CLI/)
  rs.shift()
  await tick()
  $('#prompt').value='test'
  $('#prompt').oninput()
  assert.equal($('#submitTask').disabled,true)
  assert.match($('#feedback').textContent,/不在线/)
})
test('project directory requires matching daemon and project ID is sent on session creation', async()=>{
  const {$,change,ready,writes}=await setup()
  change('project','p')
  await ready()
  $('#prompt').value='test'
  $('#prompt').oninput()
  assert.equal($('#submitTask').disabled,true)
  assert.match($('#feedback').textContent,/one 尚未关联/)
  assert.ok($('#feedback').buttons.includes('切到 two'))
  change('machine','two')
  await ready()
  assert.match($('#feedback').textContent,/work.unit/)
  $('#compose').onsubmit({preventDefault(){}})
  await ready()
  assert.deepEqual(writes[0],['/chat/sessions',{agent_id:'agent-b',project_id:'p',title:'test'}])
})

test('signed out visitors can reach the scheduler login',async()=>{
  const {context,writes}=await setup({status:401})
  assert.match(context.view.innerHTML,/打开 Multica 登录/)
  assert.match(context.view.innerHTML,/https:\/\/scheduler\.example\//)
  assert.deepEqual(writes,[])
})

test('lost session sync preserves drafts and blocks sends until recovery',async()=>{
  const {$,fixtures,retry,writes}=await setup({history:true})
  $('#prompt').value='draft'
  $('#prompt').oninput()
  assert.equal($('#submitTask').disabled,false)
  fixtures.fail='/chat/sessions/s/messages'
  await retry()
  assert.match($('#feedback').textContent,/连接中断/)
  assert.equal($('#submitTask').disabled,true)
  $('#compose').onsubmit({preventDefault(){}})
  delete fixtures.fail
  await retry()
  assert.equal($('#prompt').value,'draft')
  assert.equal($('#submitTask').disabled,false)
  assert.deepEqual(writes,[])
})

async function preview(text,mode){
  const env=await setup({auto:true})
  const {$,ready,change}=env
  if(mode)change('machine','@'+mode)
  const submit=async()=>{$('#compose').onsubmit({preventDefault(){}});await ready()}
  const enter=async text=>{$('#prompt').value=text;$('#prompt').oninput();await submit()}
  await enter(text)
  return {...env,submit,enter}
}
test('hybrid sends only term IDs, then dispatches once after explicit confirmation',async()=>{
  const {$,fixtures,writes,submit}=await preview('执行 xcrun /private/example')
  assert.deepEqual(fixtures.tags,{tags:[0,1]})
  assert.match($('#recommendation').innerHTML,/推荐 two/)
  assert.equal(writes.length,0)
  await Promise.all([submit(),submit()])
  assert.equal(writes.length,2)
  assert.equal(writes[0][1].agent_id,'agent-b')
})
test('fast path and rules mode skip inference, edited drafts require another recommendation',async()=>{
  for(const mode of ['rules','hybrid']){
    const {$,fixtures,writes,enter}=await preview('执行 macOS 应用',mode)
    assert.equal(fixtures.tags,undefined)
    await enter('执行 Linux 检查')
    assert.match($('#recommendation').innerHTML,/推荐 one/)
    assert.equal(writes.length,0)
  }
})
test('offline recommendation cannot silently migrate',async()=>{
  const {$,fixtures,writes,submit}=await preview('执行 xcrun')
  fixtures['/runtimes'][1].status='offline'
  await submit()
  assert.match($('#recommendation').innerHTML,/失效/)
  assert.equal(writes.length,0)
})
test('project scope and bound machines take precedence over inference',async()=>{
  const {$,fixtures,writes,change,ready,enter}=await preview('执行 xcrun')
  fixtures['/routing'].hosts.two.bound=true
  await enter('执行 xcrun')
  assert.match($('#recommendation').innerHTML,/没有同时/)
  change('project','p');await ready()
  await enter('执行 Linux')
  assert.match($('#recommendation').innerHTML,/没有同时/)
  await enter('执行 xcrun')
  assert.match($('#recommendation').innerHTML,/推荐 two/)
  assert.equal(writes.length,0)
})
test('Jev failure is visible and manual selection bypasses inference',async()=>{
  const {$,fixtures,writes,change,enter,ready}=await preview('执行 macOS','jev')
  assert.ok(fixtures.tags)
  delete fixtures.tags
  fixtures.fail='/routing'
  await enter('执行 macOS')
  assert.match($('#recommendation').innerHTML,/使用规则/)
  change('machine','one');await ready()
  await enter('执行 xcrun')
  assert.equal(writes[0][1].agent_id,'agent-a')
  assert.equal(fixtures.tags,undefined)
})

test('a changed path on the same device invalidates the original recommendation',async()=>{
  const {$,change,ready,enter,fixtures,submit,writes}=await preview('执行 xcrun')
  change('project','p');await ready()
  await enter('执行 xcrun')
  fixtures['/projects/p/resources'].resources[0].resource_ref.local_path='/work/other'
  await submit()
  assert.match($('#recommendation').innerHTML,/目录已变化/)
  assert.equal(writes.length,0)
})
test('existing chats stay bound even when routing is available',async()=>{
  const {$,fixtures,writes,ready}=await setup({history:true,auto:true})
  $('#prompt').value='执行 xcrun'
  $('#prompt').oninput()
  $('#compose').onsubmit({preventDefault(){}})
  await ready()
  assert.equal(fixtures.tags,undefined)
  assert.equal(writes.length,1)
  assert.equal(writes[0][0],'/chat/sessions/s/messages')
})

test('automatic dispatch compares project copies and rechecks revision before sending',async()=>{
  const {$,change,ready,enter,fixtures,submit,writes}=await preview('执行 xcrun')
  fixtures['/projects/p/resources'].resources.push({resource_type:'local_directory',resource_ref:{daemon_id:'one',local_path:'/work/unit'}})
  const clean={kind:'git',repo:'demo',head:'base',branch:'main',dirty:false}
  fixtures.inspect={one:{...clean},two:{...clean,dirty:true}}
  change('project','p');await ready()
  await enter('执行 xcrun')
  assert.match($('#recommendation').innerHTML,/未提交/)
  assert.match($('#recommendation').innerHTML,/two 有改动/)
  assert.ok($('#feedback').buttons.includes('切到 one'))
  assert.ok($('#feedback').buttons.includes('切到 two'))
  fixtures.inspect.two.dirty=false
  await enter('执行 xcrun')
  assert.match($('#recommendation').innerHTML,/推荐 two/)
  fixtures.inspect.two.head=fixtures.inspect.one.head='updated'
  await submit()
  assert.match($('#recommendation').innerHTML,/版本已变化/)
  assert.equal(writes.length,0)
})

test('manual discovery failure keeps only the current device catalog',async()=>{
  const {$,fixtures,ready,change,context}=await setup()
  const fetch=context.fetch
  let timeout=false
  context.fetch=(url,opts)=>url.startsWith('/dispatch/runtimes/a/models')?
    Promise.resolve({ok:true,status:200,json:async()=>timeout?{status:'timeout'}:
      {status:'completed',models:[{id:'test-model'},{id:'alice-only'}],cached:true,cached_at:'2020-01-01T00:00:00Z'}}):fetch(url,opts)
  await $('#reloadModels').onclick()
  assert.match($('#feedback').textContent,/分钟前的模型列表/)
  timeout=true
  await $('#reloadModels').onclick()
  assert.match($('#choices').innerHTML,/alice-only/)
  assert.match($('#feedback').textContent,/刷新超时.*保留上次列表/)
  change('machine','two')
  await ready()
  assert.doesNotMatch($('#choices').innerHTML,/alice-only/)
})

test('business context keeps the selected execution tool and task title',async()=>{
  for(const provider of ['codex','zcode','antigravity','pi']){
    const {$,writes,ready,fixtures,change,tick,nodes}=await setup({background:true})
    nodes.set('#choices :focus',null)
    fixtures['/runtimes'][1].provider=provider
    await tick()
    change('machine','two')
    await ready()
    change('runtime','b')
    await ready()
    const picker=$('#expertPicker')
    picker.value='context:x'
    picker.onchange()
    $('#prompt').value='核对需求'
    $('#prompt').oninput()
    await $('#compose').onsubmit({preventDefault(){}})
    await ready()
    assert.equal(writes[0][1].agent_id,'agent-b',provider)
    assert.equal(writes[0][1].title,'核对需求')
    assert.match(writes[1][1].content,/核对需求[\s\S]*售前专家\n按条款整理/)
  }
})

test('dropping a folder zips nested files with UTF-8 paths and ignores OS junk',async()=>{
  const toasts=[]
  const {$,ready}=await setup({onToast:m=>toasts.push(m)})
  const fileEntry=(name,content)=>({
    isFile:true,isDirectory:false,name,
    file(ok){ok(new File([content],name,{lastModified:Date.UTC(2026,5,1,12,0,0)}))}
  })
  const dirEntry=(name,batches)=>({
    isFile:false,isDirectory:true,name,
    createReader(){
      let i=0
      return {readEntries(ok){ok(i<batches.length?batches[i++]:[])}}
    }
  })
  const longText='EasyFleet 文件夹打包测试\n'.repeat(20)
  const subDir=dirEntry('子目录',[[fileEntry('说明.md',longText)]])
  const rootDir=dirEntry('项目资料',[
    [fileEntry('.DS_Store','junk'),fileEntry('a.txt','hello')],
    [subDir]
  ])
  const looseFile=fileEntry('note.txt','single')
  let prevented=false
  $('#compose').ondrop({
    preventDefault(){prevented=true},
    dataTransfer:{
      files:[],
      items:[
        {kind:'file',webkitGetAsEntry:()=>rootDir},
        {kind:'file',webkitGetAsEntry:()=>looseFile}
      ]
    }
  })
  assert.equal(prevented,true)
  for(let i=0;i<20&&($('#fileTray')._files?.length||0)<2;i++)await new Promise(r=>setTimeout(r,15))
  const attached=$('#fileTray')._files
  assert.equal(attached.length,2)
  assert.equal(attached[0].file.name,'项目资料.zip')
  assert.equal(attached[0].file.type,'application/zip')
  assert.equal(attached[1].file.name,'note.txt')
  assert.ok(toasts.some(t=>/已将文件夹「项目资料」打包为 项目资料\.zip（2 个文件）/.test(t)))

  const zipBuf=Buffer.from(await attached[0].file.arrayBuffer())
  const inspected=JSON.parse(execFileSync('python3',['-c',
    'import io,json,sys,zipfile; z=zipfile.ZipFile(io.BytesIO(sys.stdin.buffer.read())); assert z.testzip() is None; print(json.dumps({n:z.read(n).decode() for n in z.namelist()}))'
  ],{input:zipBuf,encoding:'utf8'}))
  assert.deepEqual(inspected,{
    '项目资料/a.txt':'hello',
    '项目资料/子目录/说明.md':longText
  })

  // Empty folder shows toast and does not add an attachment
  const emptyDir=dirEntry('空目录',[[fileEntry('.DS_Store','junk')]])
  $('#compose').ondrop({
    preventDefault(){},
    dataTransfer:{files:[],items:[{kind:'file',webkitGetAsEntry:()=>emptyDir}]}
  })
  await ready()
  await new Promise(r=>setTimeout(r,20))
  assert.equal($('#fileTray')._files.length,2)
  assert.ok(toasts.some(t=>/文件夹「空目录」为空，未添加/.test(t)))
})

test('large screenshots auto-compress to webp and citePath is available for online runtimes',async()=>{
  const {$,context,ready}=await setup({onToast:()=>{}})
  assert.equal($('#citePath').hidden,false)
  let drew=false
  context.createImageBitmap=async()=>({width:3200,height:2000,close(){}})
  context.FileReader=class{readAsDataURL(){setImmediate(()=>{this.result='data:image/webp;base64,AA==';this.onload?.()})}}
  const origCreate=context.document.createElement
  context.document.createElement=tag=>{
    if(tag==='canvas'){
      return {
        width:0,height:0,
        getContext(){return {drawImage(){drew=true}}},
        toBlob(cb,type){cb(new Blob([new Uint8Array(1024)],{type}))}
      }
    }
    return origCreate(tag)
  }
  const bigPng=new File([new Uint8Array(700*1024)],'screenshot.png',{type:'image/png'})
  $('#compose').ondrop({preventDefault(){},dataTransfer:{files:[bigPng],items:[]}})
  for(let i=0;i<20&&!($('#fileTray')._files?.length);i++)await new Promise(r=>setTimeout(r,15))
  await ready()
  assert.equal(drew,true)
  assert.equal($('#fileTray')._files.length,1)
  assert.equal($('#fileTray')._files[0].file.name,'screenshot.webp')
  assert.equal($('#fileTray')._files[0].file.type,'image/webp')
  assert.equal($('#fileTray')._files[0].file.size,1024)
})
