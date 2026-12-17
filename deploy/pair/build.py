"""Build a pinned Multica overlay. Never edit upstream files or embed live settings."""
from pathlib import Path
import json,os,subprocess as sp,sys,tempfile,shutil
src=Path(__file__).resolve().parent
root=Path(sys.argv[1]).resolve()
out=Path(sys.argv[2]).resolve()
rev='ad2c3d2f2bed6d0e07b7bb53973fab090d00680e'
def run(*cmd,env=None):
    sp.run(cmd,cwd=root,check=True,env=env)
if sp.check_output(['git','rev-parse','HEAD'],cwd=root,text=True).strip()!=rev:sys.exit('Review baseline')
run('git','diff','--exit-code','--quiet','HEAD','--','.')
with tempfile.TemporaryDirectory() as tmp:
    d=Path(tmp)
    files={}
    def add(rel,text):
        dest=d/Path(rel).name
        dest.write_text(text)
        run('gofmt','-w',dest)
        files[str(root/rel)]=str(dest)
    router='cmd/server/router.go'
    body=(root/router).read_text()
    for anchor,extra in [
        ('r.With(authRL).Post("/auth/send-code", h.SendCode)', """
        r.Get("/auth/fleet-device", h.FleetPage)
        r.Get("/auth/fleet-device.js", h.FleetPage)
        r.With(authRateLimiter(12,time.Minute)).Post("/auth/fleet-start",h.FleetStart)
        r.With(authRateLimiter(120,time.Minute)).Post("/auth/fleet-poll",h.FleetPoll)"""),
        ('r.With(handler.RequireHumanActor).Post("/api/cli-token", h.IssueCliToken)',"""
        r.With(handler.RequireHumanActor,authRateLimiter(20,time.Minute)).Post("/api/fleet-pair",h.FleetApprove)""")]:
        if body.count(anchor)!=1:sys.exit('Review routes')
        body=body.replace(anchor,anchor+extra)
    add(router,body)
    for name in ['pair.go','pair_test.go']:
        add('internal/handler/fleet_'+name,(src/(name+'.tmpl')).read_text())
    add('internal/handler/fleet_ui.go','package handler\n'+''.join('const '+key+'='+json.dumps((src/file).read_text(),ensure_ascii=False)+'\n' for key,file in [('fleetHTML','device.html'),('fleetJS','device.js')]))
    overlay=d/'overlay.json'
    overlay.write_text(json.dumps({'Replace':files}))
    for file in ['go.mod','go.sum']:shutil.copyfile(root/file,d/file)
    mod='-modfile='+str(d/'go.mod')
    qr='github.com/skip2/go-qrcode@v0.0.0-20200617195104-da1b6568686e'
    run('go','mod','edit',mod,'-require='+qr)
    run('go','mod','download',mod,qr)
    flags=['-p','5','-trimpath',mod,'-overlay='+str(overlay)]
    if '--test' in sys.argv:
        run('go','test','-race',*flags,'./internal/handler','-run','^TestFleetPair','-count=1')
    else:
        run('go','build',*flags,'-ldflags=-s -w -X main.version=0.15.1 -X main.commit='+rev[:9]+'-fleet','-o',str(out),'./cmd/server',env=dict(os.environ,CGO_ENABLED='0',GOOS='linux',GOARCH='amd64'))
