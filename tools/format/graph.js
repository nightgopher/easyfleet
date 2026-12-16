import {gantt} from './gantt.js'
import {renderMermaidSVG} from 'beautiful-mermaid'

globalThis.onmessage=({data})=>{
  try{
    const svg=data.startsWith('gantt')?gantt(data):renderMermaidSVG(data,{
      fg:'#18352e',accent:'#087965',bg:'#f7fbfa',font:'system-ui'
    }).replace(/@import url\([^)]*\);/g,'')
    globalThis.postMessage(svg)
  }catch{ globalThis.postMessage(null) }
}
globalThis.postMessage('ready')
