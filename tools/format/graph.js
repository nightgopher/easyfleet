import {renderMermaidSVG} from 'beautiful-mermaid'; globalThis.onmessage=({data})=>{try{ globalThis.postMessage(renderMermaidSVG(data,{fg:'#18352e',accent:'#087965',bg:'#f7fbfa',font:'system-ui'}).replace(/@import url\([^)]*\);/g,'')) }catch{ globalThis.postMessage(null) }}
globalThis.postMessage('ready')
