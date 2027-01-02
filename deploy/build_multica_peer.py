"""Build a device-specific Multica daemon without changing the upstream checkout."""
import ipaddress
import re
import json
from pathlib import Path
import subprocess
import sys
import tempfile

if len(sys.argv) not in (3,5):
    raise SystemExit("Usage: build_multica_peer.py SERVER_DIR OUTPUT [HOSTNAME PRIVATE_IP]")
peer = len(sys.argv)==5
host = sys.argv[3].lower() if peer else ''
address = ipaddress.ip_address(sys.argv[4]) if peer else None
if peer and (not re.fullmatch(r"[a-z0-9.-]+", host)
        or address not in ipaddress.ip_network("100.64.0.0/10")):
    raise SystemExit("Expected DNS name and private peer address")
server = Path(sys.argv[1]).resolve()
output = Path(sys.argv[2]).resolve()
source = server / 'internal/daemon'
revision = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=server, text=True).strip()
if revision != 'ad2c3d2f2bed6d0e07b7bb53973fab090d00680e':
    raise SystemExit('Recheck the overlay against this Multica revision before deploying')

# Only the dedicated Mini HTTPS endpoint gets a private route. The TLS hostname
# and certificate verification are unchanged. No DNS changes for Git, Codex or macOS.
dial = '''
package daemon

import (
    "context"
    "net"
    "time"
)

func fleetPeer(addr string) string {
    if addr == "@HOST@:17443" {
        return "@ADDRESS@:17443"
    }
    return addr
}

func fleetDial(next func(context.Context,string,string)(net.Conn,error)) func(context.Context,string,string)(net.Conn,error) {
    if next == nil {
        next = (&net.Dialer{Timeout:30*time.Second,KeepAlive:30*time.Second}).DialContext
    }
    return func(ctx context.Context, network, addr string)(net.Conn,error){
        return next(ctx, network, fleetPeer(addr))
    }
}
'''
test = '''
package daemon

import "testing"

func TestFleetPeerRoute(t *testing.T) {
    for in, want := range map[string]string{
        "@HOST@:17443":"@ADDRESS@:17443",
        "@HOST@:443":"@HOST@:443",
        "example.org:17443":"example.org:17443",
        "127.0.0.1:7890":"127.0.0.1:7890",
    } {
        if got:=fleetPeer(in); got!=want { t.Fatalf("%s became %s",in,got) }
    }
    if newAPITransport()==nil { t.Fatal("missing HTTP transport") }
}
'''
with tempfile.TemporaryDirectory() as tmp:
    directory = Path(tmp)
    replacements = {}
    def overlay(name, body):
        dst = directory / name
        dst.write_text(body.replace('@HOST@', host).replace('@ADDRESS@', str(address)))
        subprocess.run(['gofmt','-w',dst],check=True)
        replacements[str(source/name)] = str(dst)
    # EasyFleet in-place chat takes the same path mutex as issue writers.
    # The upstream prompt already omits the shared-directory warning for locked tasks.
    lock = (source/'local_directory.go').read_text()
    token = 'func localDirectoryLockExempt(task Task) bool {\n\treturn task.ChatSessionID != ""'
    if lock.count(token)!=1: raise SystemExit('Unexpected path mutex code')
    overlay('local_directory.go',lock.replace(token,token+' && (task.WorkspaceSlug != "easyfleet" || task.fleetReadOnly || task.fleetLayer)'))
    overlay('fleet_lock_test.go', """package daemon
import "testing"
func TestFleetChatLock(t *testing.T) {
 if localDirectoryLockExempt(Task{ChatSessionID:"s",WorkspaceSlug:"easyfleet"}) {t.Fatal("unlocked")}
 if !localDirectoryLockExempt(Task{ChatSessionID:"s",WorkspaceSlug:"other"}) {t.Fatal("unexpected scope")}
}
""")
    if peer:
        cli = source.parent/'cli'
        body = (cli/'client.go').read_text()
        skip='if httptransport.RootCAs() == nil {\n\t\treturn nil\n\t}'
        token='httptransport.ApplyRootCAs(t)'
        if body.count(skip)!=1 or body.count(token)!=1: raise SystemExit('Unexpected CLI transport')
        def cli_overlay(name,body):
            overlay('cli_'+name,body)
            replacements[str(cli/name)] = replacements.pop(str(source/('cli_'+name)))
        cli_overlay('client.go',body.replace(skip,'').replace(token,token+'\n t.DialContext = fleetDial(t.DialContext)'))
        cli_overlay('fleet_peer.go',dial.replace('package daemon','package cli'))
        cli_overlay('fleet_peer_test.go',test.replace('package daemon','package cli').replace('newAPITransport()','DefaultTransport()'))
    if peer: overlay('fleet_peer.go', dial)
    if peer: overlay('fleet_peer_test.go', test)
    for name, token, code in [
        ('client.go','httptransport.ApplyRootCAs(t)', 't.DialContext = fleetDial(t.DialContext)'),
        ('wakeup.go','dialer := websocket.Dialer{','NetDialContext: fleetDial(nil),'),
    ] if peer else []:
        body = (source/name).read_text()
        if body.count(token) != 1:
            raise SystemExit('Unexpected upstream code in '+name)
        overlay(name,body.replace(token,token+'\n'+code))
    # Advertise on both transports, preserving the optional private route.
    client = replacements.get(str(source/'client.go'), source/'client.go')
    body = Path(client).read_text()
    caps = 'func daemonCommonCapabilities() []string {\n\treturn []string{'
    if body.count(caps)!=1: raise SystemExit('Unexpected daemon capabilities')
    end_caps = 'protocol.DaemonCapabilityDocCommentV1,\n\t}\n}'
    if body.count(end_caps)!=1: raise SystemExit('Unexpected end of daemon capabilities')
    body = body.replace(end_caps, 'protocol.DaemonCapabilityDocCommentV1,\n\t})\n}')
    overlay('client.go', body.replace(caps, caps.replace('return []string{','return fleetLayerCapabilities([]string{')+'\n "easyfleet-chat-effort-v1","easyfleet-directory-v1",'))
    # Deliver original images directly to supported runtimes, including on resume.
    def patch(name, edits, package=source):
        body = (package/name).read_text()
        for before, after in edits:
            if body.count(before)!=1: raise SystemExit('Unexpected overlay target in '+name)
            body = body.replace(before, after)
        overlay(name, body)
        if package!=source:
            replacements[str(package/name)] = replacements.pop(str(source/name))
    templates=Path(__file__).parent/'multica'
    # Compile the same Go sources in the upstream daemon package without
    # modifying its module, checkout or dependency graph.
    shared = Path(__file__).resolve().parents[1] / 'internal/layerfs'
    for name in ('workspace.go', 'mount.go'):
        body = (shared / name).read_text()
        if not body.startswith('package layerfs\n'):
            raise SystemExit('Unexpected LayerFS package')
        overlay('fleet_layerfs_' + name, body.replace('package layerfs','package daemon',1))
    for name in ('schedule.go','schedule_test.go','layerfs.go','layerfs_test.go','layerfs_mount_test.go','images.go','images_test.go','thinking.go','thinking_test.go','recovery.go','recovery_test.go','magpie.go','magpie_test.go'):
        overlay('fleet_'+name,(templates/(name+'.tmpl')).read_text())
    start='prompt, skillInvocation := buildRuntimePrompt(task, provider, env.SkillDirectories, promptOptions...)'
    opts='execOpts := agent.ExecOptions{'
    selection='selection := resolveTaskModelSelection(ctx, provider,'
    fresh='freshPrompt, freshSkills := buildRuntimePrompt(task, provider, env.SkillDirectories, promptOptions...)'
    annotate='errMsg = annotateCodexRetiredCompaction(errMsg, provider)'
    patch('types.go',[('type Task struct {','type Task struct {\n fleetReadOnly bool\n fleetLayer bool\n fleetLayerBound bool')])
    park='if waitErr := d.client.MarkTaskWaitingLocalDirectory(ctx, task.ID, reason); waitErr != nil {'
    # Both the regular and the snapshot lock may be contended.
    if (source/'daemon.go').read_text().count(park)!=2: raise SystemExit('Unexpected wait paths')
    patch('daemon.go',[
        ('func antigravitySupplementHookCommand(env *execenv.Environment) ([]string, bool) {\n\treturn workdirSupplementHookCommand(env, agent.AntigravityHooksInstallable, agent.AntigravityHookHelperArg)\n}', '''func antigravitySupplementHookCommand(env *execenv.Environment) ([]string, bool) {
	return workdirSupplementHookCommand(env, agent.AntigravityHooksInstallable, agent.AntigravityHookHelperArg)
}

func fleetAntigravitySupplementHookCommand(task Task, env *execenv.Environment) ([]string, bool) {
	if task.WorkspaceSlug == "easyfleet" && env != nil && env.LocalDirectory && runtime.GOOS != "windows" {
		if agent.AntigravityHooksInstallable(env.WorkDir) != nil {
			return nil, false
		}
		executable, err := resolveSelfExecutable()
		if err != nil {
			return nil, false
		}
		return []string{executable, agent.AntigravityHookHelperArg}, true
	}
	return antigravitySupplementHookCommand(env)
}'''),
        ('supplementHookCommand, supplementSupported = antigravitySupplementHookCommand(env)',
         'supplementHookCommand, supplementSupported = fleetAntigravitySupplementHookCommand(task, env)'),
        ('d.beginActiveTaskSummary(task, provider)', '''task = fleetPlan(task,provider,d.cfg.DaemonID,rt.ProfileID=="")
        d.beginActiveTaskSummary(task, provider)'''),
        ('taskLog.Info("local_directory: waiting on path mutex", "holder", holder)',
         'reason=d.fleetWaitReason(task,holder,reason)\n taskLog.Info("local_directory: waiting on path mutex", "holder", holder)'),
        ('reason := fmt.Sprintf("local_directory %s", localAssignment.AbsPath)','reason := localAssignment.DisplayName()'),
        ('taskLog.Info("local_directory: worktree snapshot waiting for holder",',
         'reason=d.fleetWaitReason(task,holder,reason)\n taskLog.Info("local_directory: worktree snapshot waiting for holder",'),
        ('localAssignment, _ := localDirectoryAssignmentForTask(task, d.cfg.DaemonID)', '''localAssignment, _ := localDirectoryAssignmentForTask(task, d.cfg.DaemonID)
        var layer *fleetLayerWorkspace
        var layerHome,readSource,expectedDir string
        layerClean := false
        if task.fleetLayer {
            var planErr error
            layer,planErr=fleetLayerPlan(task,provider,usesCustomProfileCommand,localAssignment)
            if planErr!=nil{return TaskResult{},planErr}
            layerHome=layer.config.Projects[task.ProjectID].ParallelHomes[provider]
            taskCtx.ProjectResources=nil
        } else if task.fleetReadOnly && provider!="codex" {
            plan,planErr:=fleetParallelPlan(task,provider,usesCustomProfileCommand,localAssignment,true)
            if planErr!=nil{return TaskResult{},planErr}
            layerHome=plan.config.Projects[task.ProjectID].ParallelHomes[provider]
            readSource=localAssignment.RealPath
            taskCtx.ProjectResources=nil
        }'''),
        ('if cleanupErr != nil && env.LocalWorktree != nil {', '''layerClean = cleanupErr == nil
        if cleanupErr != nil && env.LocalWorktree != nil {'''),
        ('if localAssignment != nil && !localAssignment.UsesWorktree() && localDirectoryLockExempt(task) {',
         'if !task.fleetLayer && localAssignment != nil && !localAssignment.UsesWorktree() && localDirectoryLockExempt(task) {'),
        ('if localAssignment.UsesWorktree() {', 'if fleetUseWorktree(task, localAssignment) {'),
        ('prepParams.LocalWorkDir = localAssignment.AbsPath','''if layer!=nil {
            if openErr:=layer.open(prepareCtx);openErr!=nil{return TaskResult{},openErr}
            defer func(){
                taskResult.SessionID=""
                taskResult.WorkDir=""
                checkpoint,saveErr:=layer.finish(layerClean)
                if saveErr!=nil{
                    taskLog.Error("LayerFS finalize incomplete","error",saveErr)
                    returnErr=errors.Join(returnErr,&worktreePreservedError{err:saveErr})
                    return
                }
                taskResult.Comment += fmt.Sprintf("\\n\\nLayerFS 分支 %s · 检查点 %s（未发布） · %s · 本轮变更 %d 项",layer.branch,checkpoint,layer.backend,layer.changedPaths)
            }()
            expectedDir=layer.path
            prepParams.LocalWorkDir=layer.path
        } else if task.fleetReadOnly {
          dir,cleanup,readErr:=fleetReadDir()
          if readErr!=nil{return TaskResult{},readErr}
          defer cleanup()
          expectedDir=dir
          prepParams.LocalWorkDir=dir
        } else {prepParams.LocalWorkDir=localAssignment.AbsPath}'''),
        ('if supplementSupported {\n\t\ttaskCapabilities', 'if supplementSupported && !task.fleetReadOnly {\n\t\ttaskCapabilities'),
        ('stopPrepareLease := d.startTaskPrepareLeaseExtender(prepareCtx, task, taskLog)', '''if strings.HasPrefix(fleetRequest(task),"/ask ") && (!task.fleetReadOnly || usesCustomProfileCommand) {
          return TaskResult{},fmt.Errorf("只读提问需要已启用此能力的内置工具")
        }
        if task.fleetReadOnly && usesCustomProfileCommand {return TaskResult{},fmt.Errorf("自定义命令无法保证只读执行")}
        stopPrepareLease := d.startTaskPrepareLeaseExtender(prepareCtx, task, taskLog)'''),
        (annotate,annotate+'\n errMsg = fleetMagpieFailure(task, provider, execOpts.Model, result.SessionID, fleetTurnStart, errMsg)'),
        (fresh,fresh+'\n freshPrompt += fleetRecovery(ctx,task,agentEnv)+fleetBrief(task,localAssignment)+fleetAntigravityImagesPrompt(provider,fleetImages)'),
        (selection,'thinkingLevel = fleetThinkingLevel(task, provider, thinkingLevel)\n'+selection),
        (start,'''imageProvider:=provider
        if usesCustomProfileCommand && (provider=="pi" || provider=="claude") {
            switch filepath.Base(entry.Path) {
            case "pi","fleet-product","easyagent-multica","claude":
            default: imageProvider=""
            }
        }
        fleetImages, imageErr := d.client.fleetImages(ctx, &task, imageProvider, taskTempDir)
        if imageErr!=nil {return TaskResult{},imageErr}
        '''+start),
        (opts,'prompt += fleetRecovery(ctx,task,agentEnv)+fleetBrief(task,localAssignment)+fleetAntigravityImagesPrompt(provider,fleetImages)\n fleetTurnStart := time.Now()\n'+opts+'\nFleetImages: fleetImages, FleetReadOnly: task.fleetReadOnly, FleetLayer: task.fleetLayer, FleetLayerHome: layerHome, FleetReadSource: readSource, FleetExpectedDir: expectedDir,'),
    ])
    agent=server/'pkg/agent'
    field='type ExecOptions struct {'
    patch('agent.go',[(field,field+'\n FleetImages []string\n FleetReadOnly bool\n FleetLayer bool\n FleetLayerHome string\n FleetReadSource string\n FleetExpectedDir string')],agent)
    marker='turnParams := map[string]any{'
    turn='codexTurnInput(turnPrompt, opts.ResumeExpected, resumed, opts.ResumeContinuityNotice)'
    patch('codex.go',[
        ('defaultCodexHandshakeTimeout           = 30 * time.Second', 'defaultCodexHandshakeTimeout           = 60 * time.Second'),
        (turn,'fleetInput'),
        ('applyCodexReasoningEffort(turnParams, opts.ThinkingLevel)', '''fleetReadPolicy(turnParams,opts)
        applyCodexReasoningEffort(turnParams, opts.ThinkingLevel)'''),(marker,'fleetInput := '+turn+'''
        for _, path := range opts.FleetImages {
            fleetInput = append(fleetInput,map[string]any{"type":"localImage","path":path})
        }
        '''+marker)],agent)
    for name in ('agent_read.go','agent_read_test.go','agent_images.go','agent_images_test.go','agent_effort_test.go'):
        overlay(name,(templates/(name+'.tmpl')).read_text())
        replacements[str(agent/name)] = replacements.pop(str(source/name))
    patch('claude.go',[('writeClaudeInput(proc.inputWriter, turn.commandUUID, blocks...)',
        'fleetClaudeInput(proc.inputWriter, turn.commandUUID, opts.FleetImages, blocks...)')],agent)
    rpc='rpcMode := label == "pi" && opts.EnableTaskSupplement'
    overlay('fleet_writes.go',(shared.parent/'agent/writes.go').read_text())
    replacements[str(agent/'fleet_writes.go')]=replacements.pop(str(source/'fleet_writes.go'))
    patch('antigravity.go',[
        ('if opts.Model != "" {\n\t\targs = append(args, "--model", opts.Model)', '''if opts.FleetLayer || opts.FleetReadOnly {
            mode:="accept-edits"
            if opts.FleetReadOnly {mode="plan"}
            args=[]string{"-p",prompt,"--no-server","--sandbox","--mode",mode,"--disable-slash-commands","--output-format","stream-json"}
        }
        if opts.Model != "" {
            args = append(args, "--model", opts.Model)'''),
        ('args = append(args, filterCustomArgs(opts.ExtraArgs, antigravityBlockedArgs, logger)...)',
         'if opts.FleetReadOnly {return append(args,"--add-dir",opts.FleetReadSource)}\n if opts.FleetLayer {return args}\n args = append(args, filterCustomArgs(opts.ExtraArgs, antigravityBlockedArgs, logger)...)'),
        ('cmd.Env = buildEnv(b.cfg.Env)', '''cmd.Env = buildEnv(b.cfg.Env)
        if opts.FleetLayer || opts.FleetReadOnly {
            if opts.FleetReadOnly {cmd.Env=[]string{"PATH="+os.Getenv("PATH"),"LANG=en_US.UTF-8"}}
            if err:=fleetCheckWrites(cmd,opts.FleetExpectedDir,"antigravity",opts.FleetLayerHome,logPath);err!=nil{
                cancel()
                _=os.Remove(logPath)
                return nil,err
            }
        }'''),
    ],agent)
    patch('pi.go',[
        ('args = buildPiArgs(sessionPath, opts, b.cfg.Logger)', '''if opts.FleetReadOnly {
                opts.PiSkillPaths=nil
                opts.piMcpExtensionPath=""
                opts.CustomArgs=nil
                opts.ExtraArgs=nil
            }
            args = buildPiArgs(sessionPath, opts, b.cfg.Logger)
            if opts.FleetReadOnly {args=append(args,"--tools","read,grep,find,ls")}
            if opts.FleetLayer || opts.FleetReadOnly {args=append(args,"--no-approve","--no-extensions","--no-skills","--no-prompt-templates","--no-themes","--offline")}'''),
        ('stdout, err := cmd.StdoutPipe()', '''if opts.FleetLayer || opts.FleetReadOnly {
            if opts.FleetReadOnly {cmd.Env=[]string{"PATH="+os.Getenv("PATH"),"LANG=en_US.UTF-8"}}
            if err:=fleetCheckWrites(cmd,opts.FleetExpectedDir,"pi",opts.FleetLayerHome,sessionPath);err!=nil{
                releaseSession()
                cancelProcess()
                cancel()
                return nil,err
            }
        }
        stdout, err := cmd.StdoutPipe()'''),
        ('cmd.Env = buildEnv(b.cfg.Env)', 'cmd.Env = buildEnv(b.cfg.Env)\nif label=="pi" && len(opts.FleetImages)>0 {cmd.Env=fleetPiEnv(cmd.Env)}'),
        (rpc,'if label=="pi" && len(opts.FleetImages)>0 { opts.EnableTaskSupplement=true }\n'+rpc),
        ('err = supplements.write(processCtx, map[string]string{"id": "initial-prompt", "type": "prompt", "message": prompt})',
         'var command map[string]any; command,err=fleetPiPrompt(prompt,opts.FleetImages);if err==nil{err=supplements.write(processCtx,command)}'),
    ],agent)
    manifest = directory / 'overlay.json'
    manifest.write_text(json.dumps({'Replace':replacements}))
    def run(*args):
        subprocess.run(args,cwd=server,check=True)
    run('go','test','-overlay',manifest,'-run','TestFleet|Test.*LocalDirectoryLock|TestLocalPathLocker|TestIssueTasksStillSerialise|Test.*APITransport','./internal/daemon','./internal/cli','./pkg/agent')
    # The idle reload watcher compares main.version, not the commit or file hash.
    flags = '-s -w -X main.version=0.15.1+fleet.layerfs.4 -X main.commit='+revision[:9]+'-fleet -X main.buildCommit='+revision
    import os
    env=dict(os.environ)
    if env.get('FLEET_TARGET_LINUX')=='1':env.update(GOOS='linux',GOARCH='amd64',CGO_ENABLED='0')
    subprocess.run(['go','build','-overlay',str(manifest),'-trimpath','-ldflags',flags,'-o',output,'./cmd/multica'],cwd=server,check=True,env=env)
