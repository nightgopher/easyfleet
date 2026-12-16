const {chromium}=require('playwright')
const assert=require('node:assert/strict')
const path=require('node:path')
;(async()=>{
  const browser=await chromium.launch({channel:'chrome'})
  try{
    const p=await browser.newPage({viewport:{width:390,height:810}})
    let loads=0
    await p.route('**/*',r=>{
      const url=new URL(r.request().url())
      if(url.host!=='preview.test')return r.abort()
      if(url.pathname==='/diagram.min.js')loads++
      if(url.pathname==='/')return r.fulfill({contentType:'text/html',body:'<meta charset="utf-8"><script src="/format.min.js"></script><script src="/rich.js"></script><main></main>'})
      return r.fulfill({path:path.join(__dirname,'../web',url.pathname)})
    })
    await p.goto('http://preview.test/')
    const schedule='%% 中文排期\ngantt\n title 研发排期\n dateFormat YYYY-MM-DD\n axisFormat %m月\n section 前期准备\n 需求 & 验收 :a1, 2027-01-04, 21d\n 技术验证 :a2, 2027-01-04, 28d\n section 交付\n 发布 :crit, after a1 a2, 2w'
    const run=charts=>p.evaluate(async charts=>{
      const pane=document.querySelector('main')
      pane.innerHTML=fleetRich.render(charts.map(s=>'~~~mermaid\n'+s+'\n~~~').join('\n\n'))
      await Promise.all([fleetRich.draw(pane),fleetRich.draw(pane)])
      return [...pane.querySelectorAll('.graph')].map(b=>b.querySelector('img')?.naturalWidth||b.innerText)
    },charts)
    const widths=await run([...Array(9).fill('flowchart LR\n A --> B'),schedule])
    assert.ok(widths.length===10&&widths.every(w=>w>0),String(widths))
    assert.equal(loads,1)
    const svg=decodeURIComponent(await p.locator('img').last().getAttribute('src'))
    assert.match(svg,/02月/)
    assert.match(svg,/需求 &amp; 验收/)
    const fallback=await run(['gantt\n错误 :2027-02-31, 3d','unknown',schedule])
    assert.match(fallback[0],/排期/)
    assert.match(fallback[1],/类型/)
    assert.ok(fallback[2]>0)
    assert.equal(await p.locator('details[open]').count(),2)
    console.log('PASS mixed diagrams, shared worker, calendar dates, dependencies and recovery')
  }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
