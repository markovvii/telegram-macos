from pathlib import Path
import zipfile, shutil, tempfile, subprocess as sp, json, os, sys, re, hashlib, ctypes as ct, ctypes.wintypes as wt, time
import PairHistory as pair, VerifyZip as check
from PairHistory import NAME, digest

assert sys.platform=="win32" and os.environ["RUNNER_ENVIRONMENT"]=="github-hosted" and os.environ["GITHUB_REPOSITORY"]==pair.REPO
assert os.environ["GITHUB_REF"].startswith("refs/heads/codex/qa28-prove-offline")
temp=Path(os.environ["RUNNER_TEMP"]).resolve()
assert temp.name.lower()=='_temp'
base=temp/"pair-input"
app=temp/"Контроль Telegram"
folder=app/"Demo"
out=temp/"sample-validation"
payload=temp/"sample-download"
lib="loom_gpui.dll"
film="WindowFilm2.dll"
cli="Telegram.exe"
hashes={"A":"2041baa0fb0ce2e959ffa4a8030086e95e68cbf3b4a0134b82a6264dbf1d07e5",
        "B":"e3001c38d6dab54db245b394f73bfa15771d8c1a2862651b17bc34f3fb8d5ac1",
        "film":"c89acf692df9c05417d53d47f0b60363c0960e5b126273a5f927078fc7b43716"}
runs=[
    ("film","52840617641","2278d1569463c6109cac8d6a99eb39f565c86ea1","film-results","eb5532f979359aa809f98685e36a55904513a411a3c5f82ce3ef8103703f8e03"),
    ("release",check.BUILD,"2e64057544e7ac71af4c936c4e66d64d1ac5d722","Telegram-x64-Release-30-Dec","1a8f8df5f97122acfb2346a4e1fac29aecec5e93946fd2ebe9ee771f8825270e"),
    ("fix","52822531301","4e31dfa48e57bed57838fc2ffd61dcb87a124c52","render-update","193916f4fff0271e8398151f6e975eed5c4ab8ba73527d9073ec81214625cbe9"),
    ("earlier",*pair.BUILDS["earlier"][:2],pair.ARTIFACT,None)]
def fetch():
    assert os.environ.get("GH_TOKEN")
    base.mkdir()
    api=f"repos/{pair.REPO}/actions/"
    def get(x):return json.loads(sp.check_output(["gh","api",api+x],timeout=45))
    for label,job,sha,artifact,expected in runs:
        r=get("runs/"+job)
        assert r["head_sha"]==sha and r["head_repository"]["full_name"]==pair.REPO and r["conclusion"]=="success"
        assert r["event"]=="push"
        a,=[d for d in get("runs/"+job+"/artifacts")["artifacts"] if d["name"]==artifact]
        assert a["workflow_run"]["head_sha"]==sha and not a["expired"] and 0<a["size_in_bytes"]<1000000000
        assert not expected or a["digest"]=="sha256:"+expected
        filename=base/(label+".zip")
        with filename.open('xb') as f:
            sp.run(["gh","api",api+f"artifacts/{a['id']}/zip"],stdout=f,timeout=600,check=True)
        assert a["size_in_bytes"]==filename.stat().st_size and a["digest"]=="sha256:"+digest(filename)
        print(label,"verified",a["id"],a["digest"])
        (base/(label+".json")).write_text(json.dumps({"run":job,"ci":sha,"digest":a["digest"]}))

def copy(z,n,dest,limit=900000000):
    v=z.getinfo(n)
    assert 0<v.file_size<limit
    with z.open(v) as src,dest.open('xb') as f:shutil.copyfileobj(src,f,1024*1024)
    assert dest.stat().st_size==v.file_size

def build():
    assert not os.getenv('GH_TOKEN')
    out.mkdir()
    app.mkdir();folder.mkdir()
    old=temp/"old-bin";old.mkdir()
    with zipfile.ZipFile(base/"release.zip") as z:
        for name in ("SHA256SUMS","Build.txt",NAME+".zip",NAME+"-setup.exe"):
            copy(z,name,old/name)
    assert check.validate_inputs(old)[0].split()[0]=="9863f2b5c3c980ffb98717c6343f6c48c4d7550e6187b061740551e56b56f5c2"
    source=old/(NAME+".zip")
    catalog=check.catalog(source)
    assert len(catalog)==3880 and catalog[lib]==hashes["A"]
    with zipfile.ZipFile(source) as z:z.extractall(app)
    assert all(digest(app/NAME/n)==h for n,h in catalog.items())
    candidate=temp/"sample-input"
    candidate.mkdir()
    exe,files,receipt=pair.unpack(temp,"earlier",candidate)
    assert receipt["telegram"]==check.SOURCE and receipt["loom"]==check.LOOM
    assert receipt["exe"]!=catalog[cli] and len(files)>3800
    diff=sorted([f.relative_to(exe.parent).as_posix() for f,h in files.items() if h!=catalog.get(f.relative_to(exe.parent).as_posix())])
    print("Sample binary differences",len(diff),diff[:25])
    # Deliberately use the stock helpers, assets and graphics binaries, and change
    # only the client with the sample switch. Every loaded file has a pinned hash.
    shutil.copyfile(exe,folder/"Sample.bin")
    shutil.copyfile(app/NAME/lib,folder/"Engine-A.bin")
    with zipfile.ZipFile(base/"fix.zip") as z:copy(z,"Loom-Render-B-1ab8929f.zip",base/"verified.zip",50<<20)
    with zipfile.ZipFile(base/"verified.zip") as z:copy(z,NAME+"/"+lib,folder/"Engine-B.bin",90<<20)
    with zipfile.ZipFile(base/"film.zip") as z:copy(z,"telegram-macos/telegram-macos/WindowFilm.dll",folder/film,3<<20)
    for k in ("A","B"):assert digest(folder/("Engine-"+k+".bin"))==hashes[k]
    assert digest(folder/film)==hashes["film"]
    table=dict(catalog)
    table[cli]=digest(folder/"Sample.bin")
    file=temp/"manifest"
    file.write_text("".join(h+"  "+f+"\n" for f,h in sorted(table.items())),encoding="utf-8")
    csc=Path(os.environ["SystemRoot"])/"Microsoft.NET"/"Framework64"/"v4.0.30319"/"csc.exe"
    sp.run([str(csc),"/nologo","/optimize+","/codepage:65001","/target:exe","/platform:x64",
        "/out:"+str(folder/"Demo2.exe"),"/resource:"+str(file)+",Payload","Demo2.cs","ClipParts.cs"],timeout=50,check=True)
    data={"files":{f.name:digest(f) for f in folder.iterdir()},"client":receipt,"count":len(table),"diff":diff,
          "expectedRelease":check.SOURCE}
    (out/"kit.json").write_text(json.dumps(data))
    print("Prepared exact A and B files",data['files'])
    return catalog

def isolate():
    prefix=folder/"DemoRuntime2"/NAME
    env=dict(pair.restricted(),TEST_TARGET=str(prefix),TEST_SOURCE=str(app/NAME))
    code=r"""
$ErrorActionPreference='Stop'
if(Get-Process -Name Telegram -ErrorAction SilentlyContinue){throw 'unexpected running client'}
if((Get-Service MpsSvc).Status -ne 'Running'){throw 'no firewall'}
if(@(Get-NetFirewallProfile -PolicyStore ActiveStore |Where-Object { $_.Enabled -ne 'True' -or $_.AllowLocalFirewallRules -eq 'False' }).Count){throw 'missing profile'}
$programs=@(Get-ChildItem -LiteralPath $env:TEST_SOURCE -Recurse -File -Filter '*.exe')
if($programs.Count -lt 3){throw 'no input files'}
$i=0
foreach ($program in $programs) {
  $f=Join-Path $env:TEST_TARGET ($program.FullName.Substring($env:TEST_SOURCE.Length+1))
  $id='OfflineFilm'+$i
  New-NetFirewallRule -Name $id -DisplayName $id -Program $f -Direction Outbound -Profile Any -Action Block|Out-Null
  $rule=Get-NetFirewallRule -Name $id -PolicyStore ActiveStore
  if ($rule.Enabled -ne 'True' -or $rule.Action -ne 'Block' -or $rule.Direction -ne 'Outbound' -or ($rule|Get-NetFirewallApplicationFilter).Program -ne $f) {throw 'rule failed'}
  $i++
}
Write-Output $i
"""
    n=sp.check_output([pair.shell(),"-NoProfile","-NonInteractive","-Command",code],env=env,timeout=100)
    print("Blocked outbound traffic in disposable session",int(n.strip()))

def findpid():
    txt=r"""$q=@(Get-Process -Name Telegram -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $env:TEST_EXE })
if($q.Count -eq 1 -and $q[0].MainWindowHandle -ne 0){ $q[0].Id }"""
    path=folder/"DemoRuntime2"/NAME/cli
    pid=sp.check_output([pair.shell(),"-NoProfile","-NonInteractive","-Command",txt],
        env=dict(pair.restricted(),TEST_EXE=str(path)),timeout=12)
    return int(pid.strip() or 0)

def run(edition,fps,stock):
    work=temp/("run-"+edition)
    work.mkdir()
    report={}
    with (work/'test.log').open('wb') as log:
        proc=sp.Popen([folder/"Demo2.exe"],stdin=sp.PIPE,stdout=log,stderr=log,cwd=temp,env=pair.restricted())
        reader=None
        def enter(txt):
            proc.stdin.write((txt+"\r\n").encode());proc.stdin.flush()
        try:
            enter(edition)
            started=time.monotonic()
            pid=0
            while time.monotonic()-started<62 and not pid:
                assert proc.poll() is None
                time.sleep(.65)
                pid=findpid()
            assert pid>0,'Missing fixture client'
            assert digest(folder/"DemoRuntime2"/NAME/lib)==hashes[edition]
            class Child:
                def __init__(self,id):
                    self.pid=id
                    import ctypes.wintypes as wt
                    k=ct.WinDLL("kernel32",use_last_error=True)
                    k.OpenProcess.argtypes=[wt.DWORD,wt.BOOL,wt.DWORD]
                    k.OpenProcess.restype=wt.HANDLE
                    self.handle=k.OpenProcess(0x100000,False,id)
                    assert self.handle
                    self.wait=k.WaitForSingleObject
                    self.wait.argtypes=[wt.HANDLE,wt.DWORD]
                    self.wait.restype=wt.DWORD
                def poll(self):
                    return None if self.wait(self.handle,0)==258 else 0
            user=Child(pid)
            reader=pair.Reader(user,work)
            client=pair.Window(user)
            for _ in range(25):
                if client.active():break
                time.sleep(.20)
            assert client.active() and client.ping()
            print(edition,"The test window is visible",client.size())
            summary={}
            for _ in range(12):
                summary=reader.poll(client.hwnd)
                if summary.get('seed',0)>=2:break
                time.sleep(.4)
            assert (folder/"DemoRuntime2"/"profile"/"telegram.folder").is_file()
            print("Fixture visibility",summary.get("seed"),summary.get("numbered"),summary.get("error"))
            report["seed"]=summary.get("seed",0)
            report["status"]=summary.get("error",0)
            enter(str(fps))
            time.sleep(4.5)
            created=list(folder.glob("Telegram-demo-"+edition+"-*.mp4.part"))
            assert len(created)==1,"No recording started"
            assert client.active()
            for key in ["pageDown","pageDown","home","end","home"]:
                time.sleep(1.3)
                assert client.key(key)
            time.sleep(1.6)
            if summary.get('seed',0)>=2:
                for action in ('open','settings','chats'):
                    if client.active():
                        echo=reader.poll(client.hwnd,action)
                        report[action]=echo.get('accepted',0)
                        time.sleep(2.4)
            for _ in range(105):
                time.sleep(.32)
                if list(folder.glob("Telegram-demo-"+edition+"-*.json")):break
            videos=list(folder.glob("Telegram-demo-"+edition+"-*.mp4"))
            assert not list(folder.glob("Telegram-demo-"+edition+"-*.mp4.part"))
            assert len(videos)==1 and videos[0].stat().st_size>=50000
            stats=json.loads(videos[0].with_suffix(".json").read_bytes())
            assert stats["format"]==2
            video=videos[0].read_bytes()
            assert 0<video.find(b"moov")<video.find(b"moof")<video.find(b"mdat") and video.count(b"moof")>=2
            print("Fixture video",stats,"sample evidence",report)
            assert stats['variant']==edition and stats["result"]==stats["stopReason"]==0 and stats["lastSampleMs"]>=22000
            assert stats["received"]>=10 and stats["encoderSamples"]>=12
            assert stats["targetFps"]==fps and stats["width"]>=620 and stats["height"]>=400
            assert client.ping()
            reader.close();reader=None
            enter("")
            proc.stdin.close()
            assert proc.wait(timeout=35)==0
            assert not (folder/"DemoRuntime2").exists()
            assert all(digest(app/NAME/n)==h for n,h in stock.items())
            assert not (Path(os.environ["LOCALAPPDATA"])/"TelegramLoomTest"/"1ab8929f").exists()
            shutil.move(str(videos[0]),str(out/(edition+".mp4")))
            videos[0].with_suffix(".json").unlink()
            (out/(edition+".json")).write_text(json.dumps({"ui":report,"capture":stats}))
        finally:
            if reader is not None:reader.close()
            if proc.poll() is None:
                try:enter("");enter("");proc.wait(timeout=10)
                except Exception:
                    if proc.poll() is None:proc.terminate()
            # The CI session has only a synthetic account. Do not copy application logs.
            log.flush()
            print("Tool output",[(s[:110]) for s in (work/'test.log').read_text('utf-8','replace').splitlines()
                                 if s.startswith(("Запись остановлена","Сохранено","Тест остановлен","Не удалось","Папка DemoRuntime2","Файл","Содержимое","Временная папка","Введи","Нажми Enter","Нужна прежняя","В тестовой","Окно не","Демо"))][-8:])

def main():
    if sys.argv[1]=="fetch":fetch();return
    assert sys.argv[1]=="run" and not os.getenv("GH_TOKEN")
    stock=build()
    isolate()
    run("A",30,stock)
    run("B",60,stock)
    payload.mkdir()
    for f in ["Demo2.exe","WindowFilm2.dll"]:
        shutil.copyfile(folder/f,payload/f)
    print("Done",digest(payload/"WindowFilm2.dll"),digest(payload/"Demo2.exe"))

if __name__=="__main__":main()
