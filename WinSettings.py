"""Check the real settings window with UIA and compare the client's offline shot path."""
import os, json, shutil, subprocess as sp, tempfile, time, sys, zipfile
from pathlib import Path
import VerifyZip as check
assert os.environ["RUNNER_ENVIRONMENT"]=="github-hosted" and os.environ["GITHUB_REPOSITORY"]=="markovvii/telegram-macos"
assert sys.platform=="win32" and os.environ["RUNNER_OS"]=="Windows"
temp=Path(os.environ["RUNNER_TEMP"]).resolve()
source=temp/"native"
out=temp/"readiness"
out.mkdir()
original=check.validate_inputs(source)
assert original[0].startswith("9863f2b5c3c980ffb98717c6343f6c48c4d7550e6187b061740551e56b56f5c2 ")
raw=source/(check.NAME+".zip")
files=check.catalog(raw)
system=Path(os.environ["SystemRoot"])
restricted={k:v for k,v in os.environ.items() if k.upper() in {"USERPROFILE","APPDATA","LOCALAPPDATA","HOMEPATH","HOMEDRIVE","SYSTEMDRIVE","PROGRAMFILES","WINDIR","SYSTEMROOT","PROGRAMDATA","TEMP","TMP","OS","NUMBER_OF_PROCESSORS","COMSPEC","USERNAME","USERDOMAIN","COMPUTERNAME","PUBLIC","PROCESSOR_ARCHITECTURE","PROCESSOR_IDENTIFIER","ALLUSERSPROFILE","COMMONPROGRAMFILES"}}
restricted["PATH"]=str(system/"System32")+";"+str(system)
target_ids={"liteMode","spellWhileTyping","video","gif","chat_open_info","edit_message","toggle_camera","data","shortcuts","settings.general","emojiReplacements","callsTab","sending","contactsTab"}
target_words={"Power Saving Mode","Check Spelling While Typing","General Settings","Shortcuts","Toggle Camera","Edit Last Message","Open Info","GIFs","Videos","Show Calls Tab","Autoplay Videos","Keyboard Shortcuts"}
def read_frame(exe,mode,folder,name,wait,more=()):
    shot=folder.parent/(name+".png")
    tree=folder.parent/(name+".json")
    args=[str(exe),"--root",str(folder),"--day","--wait",str(wait),"--open","settings."+mode,*more,"--shot",str(shot),"--tree",str(tree)]
    start=time.monotonic()
    p=sp.run(args,env=restricted,cwd=exe.parent,capture_output=True,timeout=140)
    result={"exit":p.returncode,"seconds":round(time.monotonic()-start,2)}
    if p.returncode==0 and tree.exists() and shot.exists():
        nodes=json.loads(tree.read_text(encoding="utf-8-sig"))
        result.update(nodes=len(nodes), ids=sorted(set(n.get("id") for n in nodes)&target_ids), words=sorted(set(n.get("text") for n in nodes)&target_words))
        if result["words"] or result["ids"]:
            shutil.copyfile(shot,out/shot.name)
    return result
def run_window(exe,mode,folder):
    p=sp.Popen([str(exe),"--root",str(folder),"--open","settings."+mode,"--day"],env=restricted,cwd=exe.parent,stdin=sp.DEVNULL,stderr=sp.DEVNULL,stdout=sp.DEVNULL)
    program=r"""
$ErrorActionPreference='Stop'
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$proc=Get-Process -Id ([int]$env:WATCH_PID)
if ($proc.Path -ne $env:WATCH_EXE) { throw 'Unexpected application' }
$sw=[Diagnostics.Stopwatch]::StartNew()
for ($i=0;$i -lt 100;$i++){
  if($proc.HasExited){throw "Client exited $($proc.ExitCode)"}
  $proc.Refresh()
  if($proc.MainWindowHandle -ne 0){break}
  Start-Sleep -Milliseconds 250
}
if(!$proc.MainWindowHandle){throw 'Missing main window'}
$elapsed=$sw.Elapsed.TotalMilliseconds
foreach ($mark in @(1,3,10,20)){
    if($sw.Elapsed.TotalMilliseconds -lt ($elapsed + $mark*1000)){
        Start-Sleep -Milliseconds ([int]($elapsed + $mark*1000 - $sw.Elapsed.TotalMilliseconds))
    }
    $proc.Refresh()
    $win=[System.Windows.Automation.AutomationElement]::FromHandle($proc.MainWindowHandle)
    if($win.Current.ProcessId -ne $proc.Id){throw 'Wrong window'}
    $area=$win.Current.BoundingRectangle
    $visible=@()
    foreach ($node in $win.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)){
        try {
            $v=$node.Current
            if ($v.ProcessId -eq $proc.Id -and !$v.IsOffscreen -and $v.Name -and $v.BoundingRectangle.Width -gt 3 -and $v.BoundingRectangle.Height -gt 3 -and $area.IntersectsWith($v.BoundingRectangle)) {$visible += $v.Name}
        } catch [System.Windows.Automation.ElementNotAvailableException] {continue}
    }
    $labels = @($visible | Sort-Object -Unique)
    $known = @("Power Saving Mode","Check Spelling While Typing","General Settings","Shortcuts","Toggle Camera","Edit Last Message","Open Info","GIFs","Videos","Show Calls Tab","Autoplay Videos","Keyboard Shortcuts")
    $matched = @($known | Where-Object { $w=$_; ($labels | Where-Object { $_.Contains($w) }).Count -gt 0 })
    [ordered]@{seconds=[math]::Round(($sw.Elapsed.TotalMilliseconds-$elapsed)/1000,3);distinct=$labels.Count;known=$matched;responding=$proc.Responding} | ConvertTo-Json -Compress
}
$null=$proc.CloseMainWindow()
"""
    try:
        ai=dict(os.environ,WATCH_EXE=str(exe),WATCH_PID=str(p.pid))
        r=sp.run(["powershell.exe","-NoProfile","-NonInteractive","-Command",program],env=ai,capture_output=True,text=True,timeout=75)
        if r.returncode!=0: return {"exit":r.returncode,"error":r.stderr.splitlines()[:2]}
        return [json.loads(k) for k in r.stdout.splitlines() if k.startswith("{")]
    finally:
        try: p.wait(timeout=6)
        except sp.TimeoutExpired:
            p.terminate()
            p.wait(timeout=10)
run={}
def record(key,r):
    run[key]=r
    (out/"report.json").write_text(json.dumps(run,indent=2),encoding="ascii")
    print(key,r,flush=True)
with tempfile.TemporaryDirectory(dir=temp,prefix="Windows test ") as wd:
    cwd=Path(wd)
    with zipfile.ZipFile(raw) as z: z.extractall(cwd)
    app=cwd/check.NAME
    exe=app/"Telegram.exe"
    assert all(check.digest(app/f)==expected for f,expected in files.items())
    record("client",check.digest(exe))
    for mode in ("general","shortcuts","litemode"):
        record("window-"+mode,run_window(exe,mode,cwd/("interactive-"+mode)))
    for mode,seconds in [("general",3),("shortcuts",3),("litemode",3),("general",10),("general",30)]:
        label=mode+"-"+str(seconds)
        record(label,read_frame(exe,mode,cwd/("capture-"+label),label,seconds))
    record("warm",read_frame(exe,"general",cwd/"capture-general-3","warm",3))
    record("escape",read_frame(exe,"general",cwd/"capture-general-3","escape",3,("--key","escape","--wait","2")))
assert all(isinstance(run["window-"+mode],list) and len(run["window-"+mode])==4 for mode in ("general","shortcuts","litemode"))
assert "chat_open_info" in run["shortcuts-3"].get("ids",[])
assert {"Power Saving Mode","Check Spelling While Typing"}.issubset(run["general-3"].get("words",[]))
