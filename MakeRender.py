"""Verify the reversible two-file graphics update on the exact client it belongs to."""
import hashlib, json, os, shutil, subprocess as sp, sys, tempfile, zipfile
from pathlib import Path
from Compile import compile_starter
from VerifyZip import NAME, SOURCE, digest, validate_inputs, catalog, launches

def main():
    assert sys.platform == 'win32' and os.environ['RUNNER_ENVIRONMENT']=='github-hosted'
    assert os.environ["GITHUB_REPOSITORY"]=='markovvii/telegram-macos'
    temp = Path(os.environ["RUNNER_TEMP"])
    wheels = temp/"native"
    release = temp/"portable"
    checks = temp/"checks"
    release.mkdir()
    checks.mkdir()
    sys.path.insert(0,str(Path("source/tools/package-app").resolve()))
    assert validate_inputs(wheels)[0].split()[0]=="9863f2b5c3c980ffb98717c6343f6c48c4d7550e6187b061740551e56b56f5c2"
    source=wheels/(NAME+".zip")
    files=catalog(source)
    lib="loom_gpui.dll"
    assert files[lib]=="2041baa0fb0ce2e959ffa4a8030086e95e68cbf3b4a0134b82a6264dbf1d07e5"
    assert files["Telegram.exe"]=="53626e936c26eb89575b4f68ffb0ba608c84407ecb96da386b93ecfa78c4b966"
    assert len(files)==3880
    renderer=temp/"new"/lib
    newhash=digest(renderer)
    assert renderer.stat().st_size>10000000 and newhash!=files[lib]
    root=temp/"Проверка Telegram"
    assert not root.exists()
    with zipfile.ZipFile(source) as raw:
        raw.extractall(root)
    app=root/NAME
    assert all(digest(app/f)==expected for f,expected in files.items())
    old=temp/"Original"
    old.mkdir()
    compile_starter(old/"Start.exe",files)
    def verify(exe,ok=True):
        assert sp.run([str(exe),"--verify"],timeout=95).returncode==(0 if ok else 1)
    shutil.copyfile(old/"Start.exe",root/"Start.exe")
    verify(root/"Start.exe")
    shutil.copyfile(app/lib,old/lib)
    files2=dict(files)
    files2[lib]=newhash
    cs=Path("Start.cs").read_text(encoding="utf-8")
    label='"Loom  ·  Windows x64  ·  "'
    assert cs.count(label)==1
    testcs=temp/"Window.cs"
    testcs.write_text(cs.replace(label,'"Loom  ·  Render B  ·  "'),encoding="utf-8")
    exe=temp/"new"/"Start.exe"
    compile_starter(exe,files2,testcs)
    out=release/("Loom-Render-B-"+SOURCE[:8]+".zip")
    with zipfile.ZipFile(out,"x",compression=zipfile.ZIP_DEFLATED,compresslevel=7) as z:
        z.write(exe,"Start.exe")
        z.write(renderer,NAME+"/"+lib)
        z.writestr("README-RENDER-RU.txt",Path("ReadRender.md").read_text(encoding="utf-8").replace("\r\n","\n").replace("\n","\r\n").encode("utf-8-sig"))
    with zipfile.ZipFile(out) as z:
        assert len(z.infolist())==3 and z.testzip() is None
        z.extract("Start.exe",root)
        verify(root/"Start.exe",False)
        z.extract(NAME+"/"+lib,root)
        verify(root/"Start.exe")
        shutil.copyfile(old/"Start.exe",root/"Start.exe")
        verify(root/"Start.exe",False)
        shutil.copyfile(old/lib,app/lib)
        verify(root/"Start.exe")
    print("Both mismatched pairs rejected. Original validated, restored and validated again.",flush=True)
    sp.run(["pwsh.exe","-NoProfile","-NonInteractive","-Command",
        "$ErrorActionPreference='Stop'; Expand-Archive -LiteralPath $env:RENDER_ZIP -DestinationPath $env:RENDER_DIR -Force"],
        env=dict(os.environ,RENDER_ZIP=str(out),RENDER_DIR=str(root)),check=True,timeout=140)
    verify(root/"Start.exe")
    assert all(digest(app/f)==expected for f,expected in files2.items())
    with tempfile.TemporaryDirectory(dir=temp,prefix="Test window ") as place:
        results=launches(app,Path(place),checks)
    assert all(digest(app/f)==expected for f,expected in files2.items())
    changed=[name for name in files if files[name]!=files2[name]]
    assert changed==[lib]
    data=dict(zip=digest(out),name=out.name,bytes=out.stat().st_size,start=digest(exe),dll=newhash,original=files[lib],client=files["Telegram.exe"],total=len(files),changed=changed,launches=results)
    (checks/"changes.json").write_text(json.dumps(data,indent=2)+"\n",encoding="utf-8")
    print(data,flush=True)
if __name__=="__main__":
    main()
