// A deliberately bounded, calendar-day subset. Reject unsupported scheduling
// directives rather than quietly showing the wrong delivery dates.
import {utcFormat,utcParse} from 'd3-time-format'
const day=86400000
const xml=s=>s.replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;')
const width=s=>Array.from(s).reduce((n,c)=>n+(c.charCodeAt(0)>255?15:9),0)

export function gantt(source){
  let title='',axis='',group='',last
  const rows=[],ends=new Map(),parse=utcParse('%Y-%m-%d'),iso=utcFormat('%Y-%m-%d')
  function date(s){
    const d=parse(s)
    if(!d||iso(d)!==s)throw Error()
    return +d
  }
  for(const raw of source.split('\n').slice(1)){
    const s=raw.trim()
    if(!s||s.startsWith('%%')||/^dateFormat\s+YYYY-MM-DD$/.test(s)||s==='todayMarker off')continue
    if(s.startsWith('title ')){title=s.slice(6);continue}
    if(s.startsWith('axisFormat ')){axis=s.slice(11);continue}
    if(s.startsWith('section ')){group=s.slice(8);continue}
    const sep=s.lastIndexOf(':')
    if(sep<1||rows.length>=150)throw Error()
    const label=s.slice(0,sep).trim(), parts=s.slice(sep+1).split(',').map(v=>v.trim()),flags=[]
    while(['active','crit','done','milestone'].includes(parts[0]))flags.push(parts.shift())
    const length=parts.pop(),from=parts.pop(),id=parts.pop()
    if(parts.length||id!==undefined&&(!id||ends.has(id)))throw Error()
    const start=from===undefined?last:from.startsWith('after ')?Math.max(...from.slice(6).trim().split(/\s+/).map(k=>ends.get(k))):date(from)
    const end=/^\d+[dw]$/.test(length)?start+parseInt(length,10)*day*(length.endsWith('w')?7:1):date(length)
    if(!Number.isFinite(start)||!Number.isFinite(end)||end<start||end-start>36525*day)throw Error()
    if(id)ends.set(id,end)
    last=end
    rows.push({label,group,start,end,flags})
  }
  if(!rows.length)throw Error()
  const lo=Math.min(...rows.map(t=>t.start)),hi=Math.max(lo+day,...rows.map(t=>t.end))
  if(hi-lo>36525*day)throw Error()
  const left=Math.max(150,...rows.map(t=>width(t.label)+40)),plot=Math.ceil(Math.max(680,width(title)*1.3-left+48))
  const w=left+plot+24,x=t=>left+plot*(t-lo)/(hi-lo)
  let y=title?78:42,prev='',body=''
  if(w>3000||width(axis)>150)throw Error()
  for(const r of rows){
    if(r.group!==prev){
      prev=r.group
      if(width(prev)>w-40)throw Error()
      body+='<rect y="'+y+'" width="100%" height="30" fill="#e2f1ed"/><text x="16" y="'+(y+20)+'" font-weight="600">'+xml(prev)+'</text>'
      y+=30
    }
    const a=x(r.start),b=x(r.end),mid=(a+b)/2
    const color=r.flags.includes('crit')?'#c65336':r.flags.includes('done')?'#647875':r.flags.includes('active')?'#3159ba':'#108474'
    body+='<text x="20" y="'+(y+21)+'">'+xml(r.label)+'</text><g fill="'+color+'">'+
      (r.flags.includes('milestone')?'<path d="M'+mid+' '+(y+7)+'l9 9 -9 9 -9 -9Z"/>':'<rect x="'+a+'" y="'+(y+8)+'" width="'+Math.max(2,b-a)+'" height="16" rx="4"/>')+'</g>'
    y+=32
  }
  const format=utcFormat(axis||((hi-lo)>365*day?'%Y-%m':'%m-%d'))
  let ticks='',edge=-Infinity,previous
  for(let t=lo;t<=hi;t+=day){
    const label=format(t)
    if(label===previous)continue
    previous=label
    const pos=Math.min(x(t),w-width(label)-8)
    if(pos<edge)continue
    edge=pos+width(label)+18
    ticks+='<path stroke="#d6e4e0" d="M'+x(t)+' '+(title?71:35)+'V'+y+'"/><text x="'+pos+'" y="'+(title?62:26)+'">'+xml(label)+'</text>'
  }
  return '<svg xmlns="http://www.w3.org/2000/svg" width="'+w+'" height="'+(y+12)+'" viewBox="0 0 '+w+' '+(y+12)+'" font-family="system-ui,sans-serif" font-size="14" fill="#18352e">'+
    (title?'<text x="16" y="30" font-size="17" font-weight="600">'+xml(title)+'</text>':'')+ticks+body+'</svg>'
}
