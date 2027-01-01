#!/usr/bin/env python3
"""Package SwiftPM's original loom-screens with its resources and non-system runtime. Runner only."""
from pathlib import Path
import hashlib,json,os,re,shutil,subprocess as sp,sys,zipfile
import ExactOrigin as O, ExactPage as P
from ExactOrigin import check,git

ROOT=Path(os.environ["GITHUB_WORKSPACE"])
TEMP=Path(os.environ["RUNNER_TEMP"])
PAIR=json.loads(os.environ["PAIR_JSON"])
REPOS={"before":ROOT/"app","after":ROOT/"candidate"}
BRIDGE={"run":53163544179,"job":164629323926,"head":"00c22c11005229c41783631a0d394c72e5339e60",
        "id":18410334491,"digest":"sha256:a46ed9a886d9e47909000f0dd3670cbc69e2163d47041ae1c8b2ef16596d5c0e",
        "sha256":"546ce23380abff20d03061c1ffa857ea7d5d2bef11c946e0c579190f1d1367f4"}
EXTRA=("packages/LoomTelegram","packages/PlatformServices","packages/Strings","packages/TelegramRust","rust")
PACKAGE=TEMP/"compiler"
REPORT=TEMP/"proof/summary"

def file_hash(path):
    with path.open("rb") as stream: return hashlib.file_digest(stream,"sha256").hexdigest()

def validate():
    check(os.environ["GITHUB_REPOSITORY"]==O.REPO and os.environ["GITHUB_ACTOR"]=="markovvii","fork runner only")
    trees=O.sources(PAIR,REPOS,True)
    check(git(REPOS["before"]/"packages/Loom","rev-parse","HEAD").decode().strip()==PAIR["loom"],"different Loom")
    details={}
    for side,repo in REPOS.items():
        details[side]={p:git(repo,"rev-parse","HEAD:"+p).decode().strip() for p in (*EXTRA,O.CATALOG,str(P.page(side)))}
    for path in EXTRA[1:]:
        check(details["before"][path]==details["after"][path],"incompatible "+path)
    return dict(shared=trees,trees=details,source=PAIR["before"]["source"],after=PAIR["after"]["source"],loom=PAIR["loom"])

def bridge():
    evidence=validate()
    record=O.gh("actions/artifacts/"+str(BRIDGE["id"]))
    job=O.gh("actions/jobs/"+str(BRIDGE["job"]))
    check(job["run_id"]==record["workflow_run"]["id"]==BRIDGE["run"] and job["head_sha"]==record["workflow_run"]["head_sha"]==BRIDGE["head"],"bridge run")
    check(job["conclusion"]=="success" and not record["expired"] and record["name"]=="exact-bridge" and record["digest"]==BRIDGE["digest"],"bridge origin")
    archive=TEMP/"bridge.zip"
    with archive.open("xb") as out:
        sp.run(["gh","api","repos/"+O.REPO+"/actions/artifacts/"+str(BRIDGE["id"])+"/zip"],stdout=out,check=True)
    check("sha256:"+file_hash(archive)==BRIDGE["digest"],"bridge zip SHA256")
    with zipfile.ZipFile(archive) as z:
        check(sorted(z.namelist())==["binary.zst","proof.json"],"unexpected bridge files")
        proof=json.loads(z.read("proof.json"))
        check(proof["component"]=="bridge" and proof["source"]==evidence["source"] and proof["sha256"]==BRIDGE["sha256"],"bridge provenance")
        check(proof["inputs"]["packages/Loom"]==PAIR["loom"] and proof["inputs"]["rust"]==evidence["trees"]["before"]["rust"],"bridge inputs")
        dest=REPOS["before"]/"rust/app/build/libloom_bridge.a"
        dest.parent.mkdir(parents=True,exist_ok=True)
        sp.run(["zstd","-qd","-o",str(dest),"-"],input=z.read("binary.zst"),check=True)
        check(file_hash(dest)==BRIDGE["sha256"],"bridge SHA256")
    print("Verified original bridge",BRIDGE["sha256"],flush=True)

def compile_inputs(tool,side,folder,mode,catalog):
    result=TEMP/("compiled-"+side+"-"+mode)
    log=REPORT/(side+"-"+mode+".txt")
    env=dict(PATH="/usr/bin:/bin",HOME=str(TEMP),LANG="C.UTF-8",LD_LIBRARY_PATH=str(tool.parent),TELEGRAM_RUST_STANDALONE="1")
    with log.open("wb") as stream:
        job=sp.run([tool,folder,result,TEMP/("cache-"+side),catalog],cwd=TEMP,env=env,stdout=stream,stderr=sp.STDOUT)
    compiled=result/"qr.studio.loomb"
    if job.returncode!=0 or not compiled.is_file() or compiled.stat().st_size==0:
        print(log.read_text(errors="replace")[-2600:],flush=True)
        raise ValueError("compiler rejected "+side+" "+mode)
    digest=file_hash(compiled)
    print("Compiled",side,mode,compiled.stat().st_size,digest,flush=True)
    return dict(document=file_hash(folder/"qr.studio.loom"),compiled=digest,bytes=compiled.stat().st_size)

def pack(tool):
    proof=validate()
    proof.update(bridge=BRIDGE,swift=sp.check_output(["swift","--version"],text=True).strip(),
                 architecture=os.uname().machine,compiled={},run=int(os.environ["GITHUB_RUN_ID"]),head=os.environ["GITHUB_SHA"])
    REPORT.mkdir(parents=True,exist_ok=True)
    PACKAGE.mkdir()
    target=PACKAGE/"loom-screens"
    shutil.copy2(tool,target)
    sp.run(["strip","--strip-debug",target],check=True)
    for folder in tool.parent.iterdir():
        if folder.is_dir() and folder.suffix in (".resources",".bundle"):
            shutil.copytree(folder,PACKAGE/folder.name)
    needed=sp.check_output(["ldd",tool],text=True)
    check("not found" not in needed,"compiler link failure")
    for line in needed.splitlines():
        match=re.match(r"\s*(\S+) => (/\S+) \(",line)
        if not match: continue
        name,src=match.groups()
        if src.startswith(("/lib/","/lib64/","/usr/lib/","/usr/lib64/")) and "swift" not in src.lower(): continue
        check("/" not in name and Path(src).is_file(),"unexpected dependency")
        shutil.copy2(src,PACKAGE/name)
    resolved=sp.check_output(["ldd",target],env=dict(PATH="/usr/bin:/bin",LD_LIBRARY_PATH=str(PACKAGE)),text=True)
    check("not found" not in resolved,"relocated compiler missing library")
    for line in resolved.splitlines():
        if " => /" not in line: continue
        path=line.split(" => ")[1].split(" (")[0]
        check(path.startswith((str(PACKAGE)+"/","/lib/","/lib64/","/usr/lib/","/usr/lib64/")),"runtime escaped compiler directory "+path)
    (REPORT/"runtime.txt").write_text(resolved)
    # Verify both pristine catalogs and the exact state-only fixtures without the original SwiftPM directory.
    build=REPOS["before"]/"packages/LoomTelegram/.build"
    saved=TEMP/"original-swift-build"
    build.rename(saved)
    try:
        for side,repo in REPOS.items():
            source=repo/P.page(side)
            catalog=repo/O.CATALOG
            proof["compiled"][side]=entries={}
            for mode in P.MODES[side]:
                if mode=="stock":
                    folder=source.parent
                else:
                    folder=TEMP/("input-"+side+"-"+mode)
                    shutil.copytree(source.parent,folder)
                    (folder/source.name).write_text(P.prepare(source.read_text(),side,mode))
                try:
                    entries[mode]=compile_inputs(target,side,folder,mode,catalog)
                    if mode!="stock":
                        check(entries[mode]["compiled"]!=entries["stock"]["compiled"],"fixture omitted")
                except ValueError as exc:
                    if mode=="stock": raise
                    entries[mode]=dict(error=str(exc))
                    print("::warning::Additional input rejected:",side,mode,exc,flush=True)
            check(git(repo,"show","HEAD:"+str(P.page(side)))==source.read_bytes(),"mutated input")
    finally:
        saved.rename(build)
    files={p.relative_to(PACKAGE).as_posix():file_hash(p) for p in sorted(PACKAGE.rglob("*")) if p.is_file()}
    proof["files"]=files
    (PACKAGE/"proof.json").write_text(json.dumps(proof,indent=2,sort_keys=True))
    shutil.copy2(PACKAGE/"proof.json",REPORT/"compiler.json")
    archive=TEMP/"compiler.tar.zst"
    sp.run(["tar","-C",str(PACKAGE),"-I","zstd -8 -T2","-cf",str(archive),"."],check=True)
    print("Tool SHA256",files["loom-screens"])
    print("Archive SHA256",file_hash(archive),archive.stat().st_size)
    print("Manifest SHA256",file_hash(PACKAGE/"proof.json"))
    (REPORT/"SHA256SUMS").write_text(file_hash(archive)+"  compiler.tar.zst\n"+file_hash(PACKAGE/"proof.json")+"  proof.json\n"+files["loom-screens"]+"  loom-screens\n")

if __name__=="__main__":
    if sys.argv[1:]==["bridge"]:
        bridge()
    else:
        check(len(sys.argv)==2 and Path(sys.argv[1]).name=="loom-screens","expected built compiler")
        pack(Path(sys.argv[1]).resolve())
