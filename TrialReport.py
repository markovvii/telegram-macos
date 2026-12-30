from pathlib import Path
import tempfile,hashlib,zipfile,sys,json,subprocess as sp,os,plistlib,time
import VerifyZip


def smoke(temp, client, out):
    import Buttons,ctypes as ct,ctypes.wintypes as wt,shutil
    test=temp/'Проверка Telegram'
    starter=test/'Start.exe'
    exe=test/VerifyZip.NAME/'Telegram.exe'
    launch=test/'StartWithReport.exe'
    assert starter.exists() and exe.exists()
    shutil.copyfile(client,launch)
    assert VerifyZip.digest(client)==VerifyZip.digest(launch)
    with tempfile.TemporaryDirectory(dir=temp) as td:
        probe=Path(td)/launch.name
        shutil.copyfile(client,probe)
        (probe.parent/VerifyZip.NAME).mkdir()
        (probe.parent/"Start.exe").write_bytes(b"wrong version")
        assert sp.run([probe,'--short'],stdin=sp.DEVNULL,timeout=10).returncode==2
        assert not list(probe.parent.glob("*.json"))
    def pid(path):
        cmd='$q=@(Get-Process -Name $env:QA_NAME -ErrorAction SilentlyContinue|Where-Object { $_.Path -eq $env:QA_PATH }); if($q.Count -eq 1){ $q[0].Id }'
        s=sp.check_output(["powershell.exe","-NoProfile","-NonInteractive","-Command",cmd],
            env=dict(os.environ,QA_PATH=str(path),QA_NAME=path.stem),timeout=10)
        return int(s.strip() or 0)
    if pid(exe):
        assert os.environ["GITHUB_ACTIONS"]=="true" and os.environ["RUNNER_ENVIRONMENT"]=="github-hosted"
        print("Previous clean profile stayed in tray after WM_CLOSE. Finish only this specific fixture on this disposable runner.")
        cleanup=r"""$ErrorActionPreference='Stop'
$q=@(Get-Process -Name Telegram -ErrorAction SilentlyContinue|Where-Object { $_.Path -eq $env:QA_PATH })
if($q.Count -ne 1 -or $q[0].MainWindowHandle -ne 0){throw 'Unexpected active window'}
$q[0].Kill()
if(-not $q[0].WaitForExit(5000)){throw 'Tray process did not finish'}"""
        sp.run(["powershell.exe","-NoProfile","-NonInteractive","-Command",cleanup],
               env=dict(os.environ,QA_PATH=str(exe)),timeout=15,check=True)
    assert not pid(exe)
    print("Starting the verified copy from a different directory")
    proc=sp.Popen([launch,'--short'],cwd=temp,stdin=sp.DEVNULL,stdout=sp.DEVNULL,stderr=sp.DEVNULL)
    pidapp=0
    try:
        until=time.monotonic()+44
        parent=0
        clicked=False
        while time.monotonic()<until:
            assert proc.poll() is None
            if not parent: parent=pid(starter)
            if parent:
                for win in Buttons.members(parent):
                    for h in Buttons.members(parent,win):
                        kind=ct.create_unicode_buffer(250)
                        Buttons.classname(h,kind,len(kind))
                        if 'BUTTON' not in kind.value.upper(): continue
                        label=ct.create_unicode_buffer(250)
                        Buttons.send(h,parent,13,len(label),label)
                        if label.value=="Сочетания клавиш без входа":
                            assert Buttons.own(h,parent) and Buttons.post(h,245,0,0)
                            clicked=True
                            break
                    if clicked: break
            if clicked:break
            time.sleep(.18)
        assert clicked,'No signed out test button'
        until=time.monotonic()+32
        while time.monotonic()<until:
            if not pidapp:pidapp=pid(exe)
            if pidapp and Buttons.members(pidapp): break
            time.sleep(.35)
        assert pidapp and Buttons.members(pidapp)
        def area(w):
            rc=wt.RECT()
            return (rc.right-rc.left)*(rc.bottom-rc.top) if Buttons.bounds(w,ct.byref(rc)) else 0
        main=max(Buttons.members(pidapp),key=area)
        show=Buttons.sig("ShowWindowAsync",wt.HWND,ct.c_int)
        time.sleep(6)
        for action in (3,9,6,9,3,9):
            assert Buttons.own(main,pidapp)
            show(main,action)
            time.sleep(.82)
        time.sleep(1.3)
        assert proc.poll() is None
        assert Buttons.own(main,pidapp) and Buttons.post(main,0x10,0,0)
        proc.wait(timeout=44)
        print('Launcher code',proc.returncode)
        assert proc.returncode==0
        f,=test.glob('Loom-*.json')
        info=json.loads(f.read_bytes())
        assert info['format']==4 and info['variant']=='B'
        obs=info['observations']
        print('Events',obs['windowHookMask'],len(obs['windowChanges']),obs['markerAvailable'],obs['desktopResult'],info['processEnded'],obs['exitCode'])
        shutil.copyfile(f,out/'Blaunch.json')
        print("Window events seen and filtered",obs['received'],obs['rejected'], "sizes",sorted(set((v[3],v[4],v[7]) for v in info["pings"])))
        assert not obs["callbackErrors"] and not obs["droppedChanges"]
        assert obs['windowHookMask']==15 and any(e[1]==32779 for e in obs["windowChanges"])
        assert len(set((p[3],p[4]) for p in info['pings'] if p[1]))>1
        assert len(obs['samples'])>=6
        assert not info['processEnded'] or obs['exitCode']==0
        assert not (Path(os.environ["LOCALAPPDATA"])/"TelegramLoomTest"/"1ab8929f").exists()
        assert f.read_bytes()==(out/'Blaunch.json').read_bytes()
    finally:
        if proc.poll() is None:
            proc.terminate();proc.wait(timeout=10)

def tests():
    assert sys.platform=='win32' and os.environ['RUNNER_ENVIRONMENT']=='github-hosted'
    assert os.environ['GITHUB_REPOSITORY']=='markovvii/telegram-macos'
    temp=Path(os.environ['RUNNER_TEMP']).resolve()
    origin=temp/'native'
    client=temp/'observer'/'FrameCheck.exe'
    out=temp/'check-data'
    out.mkdir()
    from shutil import copyfile
    import Compile
    engine='loom_gpui.dll'
    digest=VerifyZip.digest(temp/"new"/engine)
    assert digest==json.loads((temp/"checks"/"changes.json").read_bytes())["dll"]
    metadata=json.loads((temp/"checks"/"changes.json").read_bytes())
    file=Path("RecordWindow.cs").read_text(encoding="utf-8")
    assert file.count("RENDERERHASH")==1
    val=temp/"FrameCheck.cs"
    val.write_text(file.replace("RENDERERHASH",digest).replace("STARTCHECKSUM",metadata["start"]),encoding="utf-8")
    client.parent.mkdir()
    sp.run([str(Compile.csc),"/nologo","/optimize+","/codepage:65001","/target:exe","/platform:x64",
            "/reference:System.Web.Extensions.dll","/reference:System.Management.dll","/out:"+str(client),
            str(val),"WindowFacts.cs","Presents.cs","Counters.cs"],check=True,timeout=60)
    assert client.exists()
    dry=sp.run([client,'--quick'],stdin=sp.DEVNULL,stdout=sp.PIPE,timeout=18)
    print("No window",dry.returncode)
    if dry.returncode!=2: print(dry.stdout.decode('utf-8','replace')[:800])
    assert dry.returncode==2 and not list(client.parent.glob("*.json"))
    original = VerifyZip.validate_inputs(origin)
    assert original[0].split()[0] == "9863f2b5c3c980ffb98717c6343f6c48c4d7550e6187b061740551e56b56f5c2"
    source = origin / (VerifyZip.NAME + ".zip")
    hashes = VerifyZip.catalog(source)
    system = Path(os.environ["SystemRoot"])
    env = {k: v for k, v in os.environ.items() if k.upper() in {
        "USERPROFILE", "APPDATA", "LOCALAPPDATA", "HOMEPATH", "HOMEDRIVE", "SYSTEMDRIVE",
        "PROGRAMFILES", "WINDIR", "SYSTEMROOT", "PROGRAMDATA", "TEMP", "TMP", "OS",
        "NUMBER_OF_PROCESSORS", "COMSPEC", "USERNAME", "USERDOMAIN", "COMPUTERNAME",
        "PUBLIC", "PROCESSOR_ARCHITECTURE", "PROCESSOR_IDENTIFIER", "ALLUSERSPROFILE",
        "COMMONPROGRAMFILES",
    }}
    env["PATH"] = str(system / "System32") + ";" + str(system)
    initial=hashes.copy()
    for variant in ["B","A"]:
      hashes=initial.copy()
      with tempfile.TemporaryDirectory(dir=temp) as name:
        base = Path(name)
        with zipfile.ZipFile(source) as bundle:
            bundle.extractall(base)
        app = base / VerifyZip.NAME
        if variant=="B":
            copyfile(temp/"new"/engine,app/engine)
            hashes[engine]=digest
        exe = app / "Telegram.exe"
        assert all(VerifyZip.digest(app / f) == h for f, h in hashes.items())
        assert VerifyZip.digest(exe) == "53626e936c26eb89575b4f68ffb0ba608c84407ecb96da386b93ecfa78c4b966"
        with (app / "Info.plist").open("rb") as f:
            assert "DataFolder" not in plistlib.load(f)
        with tempfile.TemporaryDirectory(dir=temp) as home:
            viewer=sp.Popen([exe,"--day","--root",str(Path(home)/'p')],cwd=app,env=env,stdin=sp.DEVNULL,stdout=sp.DEVNULL,stderr=sp.DEVNULL)
            try:
                time.sleep(8)
                assert viewer.poll() is None
                for flag in (('--quick','--basic') if variant=='B' else ('--quick',)):
                    result=sp.run([client,flag],stdin=sp.DEVNULL,stdout=sp.PIPE,timeout=80)
                    print(flag,result.returncode,result.stdout.decode('utf-8','replace')[:650])
                    assert result.returncode==0
                    names=list(client.parent.glob('Loom-*.json'))
                    assert len(names)==1
                    dest=out/(variant+flag[2:]+'.json')
                    names[0].rename(dest)
                    r=json.loads(dest.read_bytes())
                    assert r['format']==4 and r['variant']==variant and -1<=r['display4101Previous4h']<=250
                    assert r['build']=='1ab8929f' and not r['processEnded']
                    assert len(r['pings'])>18 and len(r['gauges'])>5 and any(m[1] and m[6]==0 for m in r['pings'])
                    assert len(r['pings'][0])==9 and all(v[7] in (-1,0,1) and v[8] in (-1,0,1) for v in r['pings']) and len(r['gauges'][0])==14
                    assert r['system']['osBuild']>0 and r['system']['memoryMiB']>0
                    assert r['system']['profileDriveFreeMiB']>0
                    o=r['observations']
                    assert len(o['samples'])>=5 and all(len(x)==len(o['detailFields']) for x in o['samples'])
                    assert not o['callbackErrors'] and not o['droppedChanges'] and not o['markerMs']
                    assert o['desktopResult']!=-2
                    assert all(len(x)==len(o['desktopFields']) for x in o['desktopWide'])
                    print('Recorder CPU us, working set MiB, seconds, DWM',sum(x[15] for x in o['samples']),max(x[16] for x in o['samples']),r['elapsedMs']/1000,o['desktopResult'],len(o['desktopWide']))
                    assert not any(term in dest.read_text().lower() for term in ('users\\',str(base).lower(),'http:', 'https:', 'pid_', 'microsoft_windows_', 'c:\\', '@'))
                    t=r['timeline']
                    print('trace', {k:v for k,v in t.items() if k!='frames'}, len(t['frames']),r['gauges'][1],len(r['pings']))
                    if flag=='--quick':
                        assert t['finished'] and t['clock']==1 and t['traceHz']==t['qpcHz']
                        assert not any(t[j] for j in ('startCode','enableCode','openCode','stopCode','parseCode','dropped','lostBuffers','bad','foreign','readerLost','truncated'))
                        assert len(t['frames'])>=3 and all(len(x)==4 and x[1]>=x[0]>=0 for x in t['frames'])
                    else:
                        assert r['basic'] and not t['frames']
                    assert viewer.poll() is None
            finally:
                if viewer.poll() is None:
                    viewer.terminate()
                    viewer.wait(timeout=8)
        assert all(VerifyZip.digest(app / f) == h for f, h in hashes.items())
    smoke(temp,client,out)
    print('Passed read-only collector, unavailable client, DXGI and basic paths',VerifyZip.digest(client))

if __name__=='__main__':tests()
