"""Use only signed-out windows on a disposable runner. Report numbers, never screenshots."""
import os, json, shutil, subprocess as sp, tempfile, time, sys, zipfile
from pathlib import Path
import VerifyZip as check
assert os.environ["RUNNER_ENVIRONMENT"]=="github-hosted" and os.environ["GITHUB_REPOSITORY"]=="markovvii/telegram-macos"
assert sys.platform=="win32" and os.environ["RUNNER_OS"]=="Windows"
temp=Path(os.environ["RUNNER_TEMP"]).resolve()
source=temp/"native"
out=temp/"measurements"
out.mkdir()
original=check.validate_inputs(source)
assert original[0].startswith("9863f2b5c3c980ffb98717c6343f6c48c4d7550e6187b061740551e56b56f5c2 ")
raw=source/(check.NAME+".zip")
files=check.catalog(raw)
system=Path(os.environ["SystemRoot"])
restricted={k:v for k,v in os.environ.items() if k.upper() in {"USERPROFILE","APPDATA","LOCALAPPDATA","HOMEPATH","HOMEDRIVE","SYSTEMDRIVE","PROGRAMFILES","WINDIR","SYSTEMROOT","PROGRAMDATA","TEMP","TMP","OS","NUMBER_OF_PROCESSORS","COMSPEC","USERNAME","USERDOMAIN","COMPUTERNAME","PUBLIC","PROCESSOR_ARCHITECTURE","PROCESSOR_IDENTIFIER","ALLUSERSPROFILE","COMMONPROGRAMFILES"}}
restricted["PATH"]=str(system/"System32")+";"+str(system)
import LayerRoutes
import re

def firewall(only_exe,action):
    shell=system/"System32/WindowsPowerShell/v1.0/powershell.exe"
    rule="Isolated-Draw-Check-"+os.environ["GITHUB_RUN_ID"]
    start = """$ErrorActionPreference='Stop'
    New-NetFirewallRule -Name $env:ROUTE_RULE -DisplayName $env:ROUTE_RULE -Program $env:ROUTE_EXE -Action Block -Direction Outbound -Profile Any |Out-Null
    if ((Get-NetFirewallRule -Name $env:ROUTE_RULE).Action -ne 'Block') {exit 1}
    """
    end = "Remove-NetFirewallRule -Name $env:ROUTE_RULE -ErrorAction SilentlyContinue"
    try:
        job=sp.run([str(shell),'-NoLogo','-NonInteractive','-NoProfile','-Command',start if action=='block' else end],
              env=dict(os.environ,ROUTE_EXE=str(only_exe),ROUTE_RULE=rule),capture_output=True,timeout=40)
        return job.returncode==0
    except (OSError,sp.TimeoutExpired):
        return False

def summarize(rows):
    # width height buffers software supports-sparse empty presented-rects ready damage-size
    # changed strong white unstable dark max-channel-difference outside
    valid=[r for r in rows if r[7] and r[9]>=0]
    return dict(frames=len(rows),applied=sum(bool(r[7]) for r in rows),
                software=sum(bool(r[3]) for r in rows),bufferCount=sorted({r[2] for r in rows}),
                sparseSupport=sum(bool(r[4]) for r in rows),empty=sum(bool(r[5]) for r in rows),
                partial=sum(r[6]>0 for r in rows),sparse=sum(r[6]>1 for r in rows),
                compared=len(valid),anyDifference=sum(r[9]>0 for r in valid),
                strong=sum(r[10]>0 for r in valid), peakStrong=max((r[10] for r in valid),default=None),
                peakUnstable=max((r[12] for r in valid),default=None),
                peakOutside=max((r[15] for r in valid),default=None))

def test(exe,directory,route,tag,mode,triple,device,sparse,comp):
    d=directory/(tag+'-'+route)
    d.mkdir()
    stats=d/'stats.txt'
    env=restricted.copy()
    report=d/'show.txt'
    if mode!='stock':
        env.update(LOOM_DRAW_CHECK=mode,LOOM_DRAW_SUMMARY=str(stats),LOOM_SHOW_COUNTS=str(report))
    if triple:env["QA_THREE_BUFFERS"]="1"
    if device:env["QA_DEVICE_BRANCH"]="1"
    if tag.startswith("paint"):env["QA_EXPLICIT_PAINT"]="1"
    if tag.endswith("flat"):env["LOOM_HOST_EFFECTS"]="0"
    prep=d/'prepared.txt'
    env["QA_PREPARED"]=str(prep)
    if not sparse:env["QA_NO_SPARSE"]="1"
    if not comp:env["GPUI_DISABLE_DIRECT_COMPOSITION"]="1"
    result=LayerRoutes.run(exe,d,env,route,out)
    assert all(type(v) in (bool,int) for k,v in result.items() if k!='drawCuts')
    assert all(re.fullmatch(r'[a-zA-Z0-9]+',k) and type(v)==int for k,v in result['drawCuts'].items())
    sample=[]
    if stats.is_file():
        for ln in stats.read_text('ascii').splitlines():
            assert re.fullmatch(r'[-0-9 ]+',ln)
            x=[int(n) for n in ln.split()]
            assert len(x)==27
            sample.append(x)
    presentations=[]
    if report.is_file():
        for ln in report.read_text('ascii').splitlines():
            assert re.fullmatch(r'[-0-9 ]+',ln)
            x=[int(n) for n in ln.split()]
            assert len(x)==6
            presentations.append(x)
    staged=[]
    if prep.is_file():
        for ln in prep.read_text('ascii').splitlines():
            assert re.fullmatch(r'[0-9 ]+',ln)
            x=[int(n) for n in ln.split()]
            assert len(x)==3
            staged.append(x)
    body=dict(ui=result,renderer=summarize(sample),frames=sample, presents=presentations,prepared=staged)
    (out/(tag+'-'+route+'.json')).write_text(json.dumps(body))
    print(tag,route,body["renderer"], {k:v for k,v in result.items() if k in
        ('authFormSeen','routeReady','routeAtEnd','windowSeen','resized','readerFailed','proxyButtonInvokable','proxyOpened','proxyReturned')})
    return body

with tempfile.TemporaryDirectory(dir=temp,prefix='window-lab-') as name:
    folder=Path(name)
    with zipfile.ZipFile(raw) as z:z.extractall(folder)
    app=folder/check.NAME
    exe=app/"Telegram.exe"
    lib=app/"loom_gpui.dll"
    assert all(check.digest(app/f)==expected for f,expected in files.items())
    print('Original client',check.digest(exe),'Original library',check.digest(lib))
    assert check.digest(exe)=='53626e936c26eb89575b4f68ffb0ba608c84407ecb96da386b93ecfa78c4b966'
    tests=[]
    assert os.environ.get('QA_LIBRARY')=='compare'
    offline=firewall(exe,'block')
    print("Network block for the temporary executable:",offline)
    (out/'isolation.json').write_text(json.dumps(dict(blocked=offline)))
    assert offline, 'Temporary network isolation is required'
    if offline:
        variant=temp/'verified-draw'/'loom_gpui.dll'
        assert variant.is_file() and not variant.is_symlink() and variant.stat().st_size>10000000
        assert variant.resolve().is_relative_to(temp)
        print("Test build only",check.digest(variant))
    try:
        # Keep a clean-release control. All comparisons use a different, disposable copy of the renderer.
        original=test(exe,folder,"auth","stock","stock",False,False,True,True)
        shutil.copyfile(variant,lib)
        assert check.digest(lib)==check.digest(variant)
        for tag,mode,buffers3,path_gpu,sparse,direct in (
                ("retained","read",False,False,True,True),
                ("paint","read",False,False,True,True),
                ("paintflat","read",False,False,True,True),
                ("retainedflat","read",False,False,True,True)):
            for route in ["auth","general","shortcuts"]:
                body=test(exe,folder,route,tag,mode,buffers3,path_gpu,sparse,direct)
                tests.append((tag,route,mode,buffers3,sparse,direct,body))
    finally:
        if offline:firewall(exe,'unblock')
    assert original["ui"]["proxyReturned"]==3 and original["ui"]["routeAtEnd"]
    for tag,route,mode,triple,sparse,direct,b in tests:
        ui=b["ui"]
        assert ui["windowSeen"] and ui["routeReady"] and ui["routeAtEnd"], (tag,route)
        assert not ui["failedToDrain"] and not ui["timedOut"] and not ui["unexpectedExit"]
        if route=="auth":
            assert ui["proxyOpened"]==ui["proxyReturned"]==3 and ui["panelAfterSixSeconds"],tag
        assert b["frames"] and b["presents"] and all(row[2]==2+int(triple) and row[26]==int(direct) for row in b["frames"]),tag
        assert sparse or all(row[4]==0 for row in b["frames"])
        assert b['prepared'] and all(x[2]==int(not tag.startswith("paint")) for x in b['prepared'])
        print("Prepared",tag,route,len(b['prepared']),"retained possible",sum(x[1] for x in b['prepared']),
              "categories",[(k,v) for k,v in ui.items() if k.startswith("events") and v])
        print(tag, route, "presents",len(b["presents"]), "HRESULT",sorted({row[5] for row in b["presents"]}),
            "significant mismatches",b["renderer"]["strong"], "dropped", sum(v for k,v in ui.items() if k.startswith("events")))
