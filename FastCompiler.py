#!/usr/bin/env python3
"""Verify the independently built compiler artifact. Download binaries on an Actions runner only."""
from pathlib import Path
import hashlib,json,os,re,shutil,subprocess as sp,tarfile,zipfile
import ExactOrigin as O, ExactPage as P
from ExactOrigin import SIDES,REPO,check,git,sha

RUN=53168095738
HEAD="6768e556a6c9d177bb2700a207ede746c613fc06"
JOB=164643661495
BRANCH="codex/qa28-qr-exact-compiler-jan01-1"
ARCHIVE="qr-loom-screens-linux"
REPORT="qr-loom-screens-report"
BRIDGE="546ce23380abff20d03061c1ffa857ea7d5d2bef11c946e0c579190f1d1367f4"
REQUIRED=("packages/LoomTelegram","packages/PlatformServices","packages/Strings","packages/TelegramRust","rust",O.CATALOG)

def metadata(fetch=O.gh):
    run=fetch("actions/runs/"+str(RUN))
    job=fetch("actions/jobs/"+str(JOB))
    check(run["repository"]["full_name"]==run["head_repository"]["full_name"]==REPO and run["actor"]["login"]=="markovvii","compiler owner")
    check(run["id"]==job["run_id"]==RUN and job["id"]==JOB and run["head_sha"]==job["head_sha"]==HEAD,"compiler source")
    check(run["head_branch"]==BRANCH and run["path"]==".github/workflows/"+BRANCH.split("qa28-")[1]+".yml","compiler workflow")
    check(run["run_attempt"]==job["run_attempt"] and run["event"]=="push","compiler attempt")
    check(run["status"]==job["status"]=="completed" and run["conclusion"]==job["conclusion"]=="success","compiler not complete or failed")
    rows=fetch("actions/runs/"+str(RUN)+"/artifacts?per_page=100")["artifacts"]
    answer={}
    for name in (ARCHIVE,REPORT):
        items=[r for r in rows if r["name"]==name and not r["expired"]]
        check(len(items)==1,"missing or expired "+name)
        item=items[0]
        check(item["workflow_run"]["id"]==RUN and item["workflow_run"]["head_sha"]==HEAD,"artifact origin")
        check(re.fullmatch("sha256:[a-f0-9]{64}",item.get("digest","")) and item["size_in_bytes"]>0,"artifact digest")
        answer[name]={k:item[k] for k in ("id","size_in_bytes","digest")}
    return answer

def evidence(proof,pair,repos,modes):
    check(proof["run"]==RUN and proof["head"]==HEAD and proof["bridge"]["sha256"]==BRIDGE,"compiler or bridge identity")
    check(proof["architecture"]=="x86_64" and proof["loom"]==pair["loom"],"incompatible platform or Loom")
    common=O.sources(pair,repos)
    check(common==proof["shared"],"different compiler dependencies")
    for side in SIDES:
        row=pair[side]
        check(row["source"]==proof["source" if side=="before" else "after"],side+" compiler source changed")
        for path in (*REQUIRED,str(P.page(side))):
            obj=git(repos[side],"rev-parse","--verify",row["source"]+":"+path).decode().strip()
            check(obj==proof["trees"][side][path],side+" different "+path)
        document=git(repos[side],"show",row["source"]+":"+str(P.page(side))).decode()
        for mode in dict.fromkeys(("stock",*modes)):
            if mode not in P.MODES[side]: continue
            row_proof=proof["compiled"][side][mode]
            check("error" not in row_proof,side+" "+mode+" was not compiled")
            check(row_proof["document"]==sha(P.prepare(document,side,mode).encode()),side+" "+mode+" fixture mismatch")
            check(row_proof["bytes"]>0 and re.fullmatch("[a-f0-9]{64}",row_proof["compiled"]),side+" empty compiler output")

def digest(path):
    with path.open("rb") as stream: return hashlib.file_digest(stream,"sha256").hexdigest()

def validate_files(folder,lock):
    assert (folder/"proof.json").is_file()
    check(digest(folder/"proof.json")==lock["manifest"],"compiler manifest SHA256 mismatch")
    proof=json.loads((folder/"proof.json").read_text())
    actual={p.relative_to(folder).as_posix():digest(p) for p in folder.rglob("*") if p.is_file() and p!=folder/"proof.json"}
    check(proof["files"]==actual and actual["loom-screens"]==lock["tool"],"compiler or runtime library changed")
    check(os.access(folder/"loom-screens",os.X_OK),"missing executable")
    return proof

def extract(archive,folder):
    with sp.Popen(["zstd","-qdc",str(archive)],stdout=sp.PIPE) as unpack:
        with tarfile.open(fileobj=unpack.stdout,mode="r|") as files:
            for item in files:
                check(item.isdir() or item.isreg(),"unexpected compiler archive entry")
                check(not Path(item.name).is_absolute() and ".." not in Path(item.name).parts,"unexpected compiler path")
                files.extract(item,path=folder,filter="data")
        check(unpack.wait()==0,"compiler archive decompression failed")

def main():
    check(os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("GITHUB_REPOSITORY")==REPO and os.environ.get("GITHUB_ACTOR")=="markovvii","fork runner only")
    temp=Path(os.environ["RUNNER_TEMP"])
    pair=json.loads(os.environ["PAIR_JSON"])
    lock=json.loads(os.environ["COMPILER_JSON"])
    records=metadata()
    check(records==lock["artifacts"],"compiler artifacts differ from local pins")
    archive=temp/"compiler.zip"
    with archive.open("xb") as out:
        sp.run(["gh","api","repos/"+REPO+"/actions/artifacts/"+str(records[ARCHIVE]["id"])+"/zip"],stdout=out,check=True)
    check("sha256:"+digest(archive)==records[ARCHIVE]["digest"],"compiler zip digest mismatch")
    payload=temp/"compiler.tar.zst"
    with zipfile.ZipFile(archive) as z:
        check(z.namelist()==["compiler.tar.zst"],"compiler zip structure")
        with z.open("compiler.tar.zst") as stream,payload.open("xb") as out: shutil.copyfileobj(stream,out)
    check(digest(payload)==lock["payload"],"compiler tar digest mismatch")
    folder=temp/"loom-compiler"
    folder.mkdir()
    extract(payload,folder)
    proof=validate_files(folder,lock)
    evidence(proof,pair,dict(before=Path("app"),after=Path("candidate")),os.environ["QR_MODES"].split())
    env=dict(PATH="/usr/bin:/bin",LD_LIBRARY_PATH=str(folder))
    runtime=sp.check_output(["ldd",folder/"loom-screens"],text=True,env=env)
    check("not found" not in runtime,"missing compiler dependencies")
    for line in runtime.splitlines():
        if " => /" not in line: continue
        path=line.split(" => ")[1].split(" (")[0]
        check(path.startswith((str(folder)+"/","/lib/","/lib64/","/usr/lib/","/usr/lib64/")),"unexpected foreign runtime")
    # Keep compiler libraries out of the application's search path.
    launcher=temp/"run-loom-screens"
    launcher.write_text('#!/bin/bash\nset -eu\nexport LD_LIBRARY_PATH="$RUNNER_TEMP/loom-compiler"\nexec "$RUNNER_TEMP/loom-compiler/loom-screens" "$@"\n')
    launcher.chmod(0o700)
    (temp/"loom-screens-path").write_text(str(launcher)+"\n")
    report=temp/"proof/summary"
    report.mkdir(parents=True,exist_ok=True)
    (report/"compiler-lock.json").write_text(json.dumps(lock,indent=2))
    shutil.copyfile(folder/"proof.json",report/"compiler.json")
    print("Verified reusable loom-screens",lock["tool"],"from",RUN,"shared libraries and SwiftPM resources",len(proof["files"]))

if __name__=="__main__":
    main()
