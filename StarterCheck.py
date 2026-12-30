from pathlib import Path
import tempfile,hashlib,subprocess as sp,sys,os,zipfile,shutil,json
import Study
def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()
def trial_qa(p):
    folder=p/"Тест подпапки ещё один"
    folder.mkdir()
    client="Telegram-windows-x86_64"
    orig=folder/client
    qa=folder/"QA"
    app=qa/client
    orig.mkdir();app.mkdir(parents=True)
    (orig/"Media").mkdir()
    (orig/"Media"/"data").write_bytes(b"fixture")
    (orig/"Info.plist").write_bytes(b"placeholder")
    (orig/"Extra").write_bytes(b"FORBIDDEN")
    shutil.copyfile(p/"Probe.exe",app/"Telegram.exe")
    (app/"loom_gpui.dll").write_bytes(b"placeholder")
    table={f.name:digest(f) for f in app.iterdir()}
    table["Info.plist"]=digest(orig/"Info.plist")
    table["Media/data"]=digest(orig/"Media"/"data")
    exe=qa/"StartQA.exe"
    Study.compile_qa(exe,table,"00123456")
    def verify():
        return sp.run([str(exe),"--verify"],timeout=55).returncode
    assert verify()==0
    assert (app/"Media"/"data").read_bytes()==b"fixture"
    assert not (app/"Extra").exists()
    (app/"Media"/"data").write_bytes(b"other")
    assert verify()==1 and (orig/"Media"/"data").read_bytes()==b"fixture"
    (app/"Media"/"data").unlink()
    assert verify()==0
    (app/"unknown.dll").write_bytes(b"unexpected")
    assert verify()==1
    (app/"unknown.dll").unlink()
    assert verify()==0
    print("Signed-out launcher verified. Partial update import, clean template, tamper detection and extra file checks passed.",flush=True)
    folder=Path(os.environ["LOCALAPPDATA"])/"TelegramLoomTest"/"Reports"
    prior=set(folder.glob("Telegram-*.zip"))
    result=sp.run([exe,"--signed-out"],timeout=80)
    assert result.returncode==0,result.returncode
    bundle,=set(folder.glob("Telegram-*.zip"))-prior
    with zipfile.ZipFile(bundle) as z:
        end=json.loads(z.read("end.json"))
        begin=json.loads(z.read("start.json"))
        assert begin["sha256"]["observer"]==digest(exe)
        assert not end["partial"] and end["exitCode"]==0 and end["dumps"]["taken"]==2
        assert end["archive"]["coreObserved"] and end["stats"]["timeoutCount"]>=15
        print("Signed-out observer",end["stats"]["frames"],end["trace"],"duration",end["elapsedMs"],flush=True)
        assert end["stats"]["frames"]>55 and end["tracing"] and end["trace"]["truncated"]==0
