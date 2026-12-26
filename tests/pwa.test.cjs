const test=require('node:test')
const assert=require('node:assert/strict')
const fs=require('node:fs')
const vm=require('node:vm')
const read=name=>fs.readFileSync(__dirname+'/../web/'+name)
test('manifest and launcher icons have matching dimensions',()=>{
 const manifest=JSON.parse(read('manifest.webmanifest'))
 assert.equal(manifest.display,'standalone')
 assert.equal(manifest.scope,'/')
 assert.equal(manifest.start_url,'/#agent')
 for(const {src,sizes} of [...manifest.icons,{src:'/icon-180.png',sizes:'180x180'}]){
   const data=read(src.slice(1))
   assert.equal(data.toString('ascii',1,4),'PNG')
   assert.equal(data.readUInt32BE(16)+'x'+data.readUInt32BE(20),sizes)
 }
})
test('worker only handles same-origin entry navigation and never saves or queues data',async()=>{
 const handlers={},origin='https://example.test'
 const self={location:{origin},addEventListener:(name,fn)=>handlers[name]=fn}
 const context={self,URL,Response,fetch:async()=>{throw Error('offline')}}
 vm.runInNewContext(read('sw.js').toString(),context)
 const request=(url,method='GET',mode='navigate')=>{
   let result
   handlers.fetch({request:{url,method,mode},respondWith:r=>{result=r}})
   return result
 }
 assert.equal(request(origin+'/api/status'),undefined)
 assert.equal(request(origin+'/','POST'),undefined)
 assert.equal(request(origin+'/','GET','cors'),undefined)
 assert.equal(request('https://other.example/'),undefined)
 const res=await request(origin+'/?retry=1')
 assert.match(await res.text(),/重新连接/)
 assert.equal(res.headers.get('Cache-Control'),'no-store')
 context.fetch=async()=>new Response('fresh')
 assert.equal(await (await request(origin+'/')).text(),'fresh')
})
test('private push shows status only and opens the correct session',async()=>{
 const handlers={},shown=[],opened=[],origin='https://example.test'
 const self={location:{origin},addEventListener:(k,f)=>handlers[k]=f,registration:{showNotification:(title,o)=>shown.push([title,o])},
  clients:{matchAll:async()=>[],openWindow:url=>opened.push(url)}}
 vm.runInNewContext(read('sw.js').toString(),{self,URL})
 const session='11111111-1234-1234-1234-111111111111',task='22222222-1234-1234-1234-111111111111'
 async function fire(name,extra){let promise;handlers[name]({...extra,waitUntil:p=>promise=p});await promise}
 await fire('push',{data:{json:()=>({state:'done',session,task,title:'private title',url:'https://invalid.example'})}})
 assert.equal(shown.length,1)
 assert.doesNotMatch(JSON.stringify(shown),/private title|invalid.example/)
 await fire('notificationclick',{notification:{close(){},...shown[0][1]}})
 assert.deepEqual(opened,[origin+'/#agent/'+session])
 await fire('push',{data:{json:()=>({state:'failed',session:'../other',task})}})
 assert.equal(shown.length,1)
 await fire('push',{data:{json:()=>({state:'test'})}})
 assert.match(shown[1][0],/测试通知/)
})
