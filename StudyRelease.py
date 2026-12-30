"""Assemble the diagnostic build on an isolated runner. Never read a user profile."""
from pathlib import Path
import hashlib, json, os, shutil, subprocess as sp, sys, tempfile, zipfile
import VerifyZip as check
from VerifyZip import NAME, digest
from Study import compile_qa
REPO="markovvii/telegram-macos"
assert sys.platform=="win32" and os.environ.get("RUNNER_ENVIRONMENT")=="github-hosted" and os.environ["GITHUB_REPOSITORY"]==REPO
temp=Path(os.environ["RUNNER_TEMP"])
base=temp/"controlled-inputs"
folder=temp/"Тест Telegram"
qa=folder/"QA"
app=qa/NAME
lib="loom_gpui.dll"
cli="Telegram.exe"
sample=temp/"sample"
receipt=temp/"record"
docs=temp/"deliver"
A="2041baa0fb0ce2e959ffa4a8030086e95e68cbf3b4a0134b82a6264dbf1d07e5"
B="e3001c38d6dab54db245b394f73bfa15771d8c1a2862651b17bc34f3fb8d5ac1"
runs=[
    ("release",check.BUILD,"2e64057544e7ac71af4c936c4e66d64d1ac5d722","Telegram-x64-Release-30-Dec","1a8f8df5f97122acfb2346a4e1fac29aecec5e93946fd2ebe9ee771f8825270e"),
    ("fix","52822531301","4e31dfa48e57bed57838fc2ffd61dcb87a124c52","render-update","193916f4fff0271e8398151f6e975eed5c4ab8ba73527d9073ec81214625cbe9"),
    ("stage","52835667263","371bfbb89014e3330167d85a03bf60703c1c4b66","window-numbers","b96635d3d6c6aa9fd266c98cba17e0b9f48a5702c3db6c5f4efcd37ad9a77956"),
    ("long","52832022667","5c07ced08ee39180ed70b0f61adaf94c4cbe931e","Windows-entire-session-x64","9dfebc584a2c4bb643336c2dcafd1a38c233f2a4f821b8bd7f50103ff3a93610"),
]
def fetch():
    assert os.environ.get("GH_TOKEN")
    base.mkdir()
    api=f"repos/{REPO}/actions/"
    def get(x):return json.loads(sp.check_output(["gh","api",api+x],timeout=45))
    for label,job,sha,artifact,expected in runs:
        r=get("runs/"+job)
        assert r["head_sha"]==sha and r["head_repository"]["full_name"]==REPO and r["conclusion"]=="success"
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

def matches(path,table):
    entries={p.relative_to(path).as_posix():digest(p) for p in path.rglob("*") if p.is_file()}
    assert entries==table,(len(entries),len(table),[k for k in set(entries)|set(table) if entries.get(k)!=table.get(k)][:6])

def build():
    assert not os.getenv("GH_TOKEN")
    summary={k:json.loads((base/(k+".json")).read_text()) for k,*_ in runs}
    assert sorted(p.name for p in base.glob("*.zip"))==sorted(k+".zip" for k,*_ in runs)
    sample.mkdir();receipt.mkdir();docs.mkdir()
    old=base/"stock"; old.mkdir()
    with zipfile.ZipFile(base/"release.zip") as z:
        for name in ("SHA256SUMS","Build.txt",NAME+".zip",NAME+"-setup.exe"):
            copy(z,name,old/name)
    assert check.validate_inputs(old)[0].split()[0]=="9863f2b5c3c980ffb98717c6343f6c48c4d7550e6187b061740551e56b56f5c2"
    source=old/(NAME+".zip")
    catalog=check.catalog(source)
    assert len(catalog)==3880 and catalog[lib]==A and catalog[cli]=="53626e936c26eb89575b4f68ffb0ba608c84407ecb96da386b93ecfa78c4b966"
    folder.mkdir()
    with zipfile.ZipFile(source) as z:z.extractall(folder)
    matches(folder/NAME,catalog)
    with zipfile.ZipFile(base/"fix.zip") as z:copy(z,"Loom-Render-B-1ab8929f.zip",base/"verified.zip",50<<20)
    with zipfile.ZipFile(base/"verified.zip") as z:copy(z,NAME+"/"+lib,base/"normal.dll",90<<20)
    assert digest(base/"normal.dll")==B
    qa.mkdir();app.mkdir()
    # Keep the original runtime and resources. The two measured binaries are
    # installed beside the stock product, never over the user's files.
    with zipfile.ZipFile(base/"stage.zip") as z:copy(z,lib,app/lib,95<<20)
    assert digest(app/lib) not in [A,B]
    table=dict(catalog)
    table[lib]=digest(app/lib)
    if "long" in summary:
        package=base/"session.zip"
        with zipfile.ZipFile(base/"long.zip") as z:
            copy(z,NAME+".zip",package)
            assert z.read("revisions").decode('utf-8-sig').splitlines()==[
                "SOURCE "+check.SOURCE,"LOOM "+check.LOOM,"IOS "+check.CORE,"SAMPLE 0","DURATIONS 2"]
            assert z.read("SHA256SUMS").decode('utf-8-sig').strip()==digest(package)+"  "+NAME+".zip"
        new=check.catalog(package)
        assert sorted(new)==sorted(catalog)
        assert new[cli]!=catalog[cli]
        print("Release differences",[k for k,v in new.items() if v!=catalog[k]][:25])
        with zipfile.ZipFile(package) as z:copy(z,NAME+"/"+cli,app/cli,800<<20)
        assert digest(app/cli)==new[cli]
    else:shutil.copyfile(folder/NAME/cli,app/cli)
    table[cli]=digest(app/cli)
    label=os.environ["GITHUB_SHA"][:12]
    launcher=qa/"StartQA.exe"
    compile_qa(launcher,table,label)
    # First use the exact subset users get in the small add-on. The .NET
    # launcher must reject unrelated files and verify every copied file.
    for md,out in [("GuideStudy.md","README.txt")]:
        (qa/out).write_text(Path(md).read_text("utf-8"),encoding="utf-8-sig",newline="\r\n")
    small=[launcher,qa/"README.txt",app/cli,app/lib]
    if "long" in summary:
        addon=docs/("Loom-Diagnostics-"+label+".zip")
        with zipfile.ZipFile(addon,"x",compression=zipfile.ZIP_DEFLATED,compresslevel=7) as z:
            for f in small:z.write(f,f.relative_to(folder).as_posix())
        with zipfile.ZipFile(addon) as z:
            assert len(z.infolist())==4 and z.testzip() is None
            for f in small:assert hashlib.sha256(z.read(f.relative_to(folder).as_posix())).hexdigest()==digest(f)
        summary.update(zip=addon.name,bytes=addon.stat().st_size,sha256=digest(addon))
    def verify(ok=True):
        assert sp.run([launcher,"--verify"],cwd=sample,timeout=135).returncode==(0 if ok else 1)
    verify()
    matches(folder/NAME,catalog);matches(app,table)
    (app/"not-in-manifest.dll").write_bytes(b"fixture")
    verify(False)
    (app/"not-in-manifest.dll").unlink()
    verify()
    summary.update(originalCount=len(catalog),observer=digest(launcher),graphics=table[lib],client=table[cli],
        changed=[n for n in table if table[n]!=catalog[n]],base=check.SOURCE,loom=check.LOOM,ios=check.CORE)
    print("Validated files",len(table),"changed",summary["changed"],flush=True)
    (base/"records.json").write_text(json.dumps(table))
    (base/"summary.json").write_text(json.dumps(summary))
    (base/"stock.json").write_text(json.dumps(catalog))
    # Benchmark directly against render B with a clean, offline profile.
    shutil.copyfile(base/"normal.dll",folder/NAME/lib)
    assert digest(folder/NAME/lib)==B

def finish():
    summary=json.loads((base/"summary.json").read_text())
    table=json.loads((base/"records.json").read_text())
    stock=json.loads((base/"stock.json").read_text())
    matches(app,table)
    stock[lib]=B
    matches(folder/NAME,stock)
    assert digest(qa/"StartQA.exe")==summary["observer"]
    assert {p.name for p in qa.iterdir()}=={"StartQA.exe","README.txt",NAME}
    assert all(not p.is_symlink() and (p.is_dir() or p.relative_to(app).as_posix() in table) for p in app.rglob("*"))
    summary.update(verified=json.loads((receipt/"results.json").read_text()))
    assert "long" in summary and summary["verified"]["login"]["core"] and summary["verified"]["manual"]["regions"]>0 and summary["bytes"]>0
    if "long" in summary:
        public=temp/"assembled"
        public.mkdir()
        qa.rename(public/"QA")
        assert list(public.iterdir())==[public/"QA"]
    print("Verified",summary["client"],summary["graphics"],summary.get("bytes"),summary.get("sha256"),flush=True)
    (receipt/"build.json").write_text(json.dumps(summary,indent=2))
if __name__=="__main__":
    {"fetch":fetch,"build":build,"finish":finish}[sys.argv[1]]()