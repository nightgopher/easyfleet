const {chromium}=require('playwright')
const assert=require('node:assert/strict')
const http=require('node:http'),fs=require('node:fs')
;(async()=>{
  let loads=0
  const server=http.createServer((req,res)=>{
    res.setHeader('Cache-Control','no-store')
    if(req.url==='/')return res.end('<body><main></main><script src="/format.min.js"></script><script src="/rich.js"></script>')
    if(!['/diagram.min.js','/sw.js','/rich.js','/format.min.js'].includes(req.url))return res.writeHead(404).end()
    res.setHeader('Content-Type','text/javascript')
    if(req.url==='/diagram.min.js')loads++
    setTimeout(()=>res.end(fs.readFileSync(__dirname+'/../web'+req.url)),req.url==='/diagram.min.js'?300:0)
  })
  await new Promise(ok=>server.listen(0,'127.0.0.1',ok))
  const browser=await chromium.launch({channel:'chrome'})
  try{
    const p=await browser.newPage()
    await p.goto('http://127.0.0.1:'+server.address().port+'/#agent')
    await p.evaluate(()=>navigator.serviceWorker.register('/sw.js'))
    await p.waitForFunction(()=>navigator.serviceWorker.controller!==null)
    for(let i=0;i<2;i++){
      if(i)await p.reload()
      const result=await p.evaluate(async()=>{
        const pane=document.querySelector('main'),calls=[]
        const post=Worker.prototype.postMessage
        Worker.prototype.postMessage=function(data){calls.push(data.trim());return post.call(this,data)}
        function draw(){
          pane.innerHTML=fleetRich.render('~~~mermaid\ngraph LR\n A --> B\n~~~')+'<div style="height:2000px"></div>'+fleetRich.render('~~~mermaid\ngraph TD\n C --> D\n~~~')
          scrollTo(0,document.body.scrollHeight)
          return fleetRich.draw(pane)
        }
        const first=draw()
        await new Promise(ok=>setTimeout(ok,75))
        await Promise.all([first,draw()])
        await draw()
        return [calls,pane.querySelectorAll('img').length,(await (await caches.open('easyfleet-drawing-engine')).keys()).length]
      })
      assert.deepEqual(result,[['graph TD\n C --> D','graph LR\n A --> B'],2,1])
    }
    assert.equal(loads,1)
    console.log('PASS visible first, redraw during download, page reuse, worker cache after reload')
  }finally{await browser.close();server.close()}
})().catch(e=>{console.error(e);process.exit(1)})
