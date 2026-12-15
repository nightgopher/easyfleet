// npm ci --ignore-scripts && node build.cjs (from tools/format)
const fs=require('node:fs'),path=require('node:path'),esbuild=require('esbuild')
const licenses=new Set()
for(const [entry,outfile,define] of [
  ['md.js','format.min.js',{}],
  // ELK must use its synchronous dispatcher inside our own worker.
  ['graph.js','diagram.min.js',{self:'undefined',global:'globalThis'}]
]){
  const result=esbuild.buildSync({entryPoints:[entry],bundle:true,minify:true,supported:{'template-literal':false},metafile:true,define,outfile:'../../web/'+outfile})
  for(const input of Object.keys(result.metafile.inputs)){
    if(!input.startsWith('node_modules/'))continue
    let dir=path.dirname(input)
    while(!fs.existsSync(dir+'/package.json'))dir=path.dirname(dir)
    const pkg=require('./'+dir+'/package.json')
    const file=fs.readdirSync(dir).find(x=>/^license/i.test(x))
    licenses.add(pkg.name+' '+pkg.version+' '+(file?fs.readFileSync(dir+'/'+file,'utf8'):pkg.license))
  }
}
fs.writeFileSync('../../web/format.LICENSE.txt',[...licenses].join('\n').trimEnd()+'\n')
