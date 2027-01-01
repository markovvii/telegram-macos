#!/usr/bin/env python3
"""Read only fork metadata. Pin a selected job, source parent, source tree, release recipe and artifact on each side."""
from pathlib import Path
import base64, hashlib, json, os, re, subprocess as sp, zipfile

REPO = "markovvii/telegram-macos"
SIDES = ("before", "after")
WORKFLOW = ".github/workflows/clean.yml"
RECIPE = "c42dc4c7758995562003c4172514b5764cd18ed23654561f6e33bbb5b7c8b008"
SHARED = ("rust/app", "rust/qr-writer", "packages/FoundationUtils/Sources/FoundationUtils/QRCodeEncoder.swift",
          "packages/LoomTelegram/Sources/loom-screens", "packages/Loom")
CATALOG = "packages/LoomTelegram/Sources/LoomTelegram/Resources/TelegramLibraries.json"

def check(ok, label):
    if not ok:
        raise ValueError(label)

def sha(data):
    return hashlib.sha256(data).hexdigest()

def gh(path, raw=False):
    flags=["--allow-escape-sequences"] if raw and "--allow-escape-sequences" in sp.check_output(["gh","api","--help"],text=True) else []
    data = sp.check_output(["gh","api",*flags,"--method","GET","repos/"+REPO+"/"+path])
    return data if raw else json.loads(data)

def validate_pair(pair):
    for side in SIDES:
        row=pair[side]
        for field in ("source","parent","tree","head"):
            check(re.fullmatch("[0-9a-f]{40}",row[field]),side+" "+field)
        check(all(type(row[k])==int and row[k]>0 for k in ("run","job")),side+" IDs")
        check(re.fullmatch(r"codex/qa28-[a-z0-9-]+",row["branch"]),side+" CI branch")
    for field in ("loom","ios"):
        check(re.fullmatch("[0-9a-f]{40}",pair[field]),field)
    old,new=(pair[s] for s in SIDES)
    check(old["source"]==new["parent"] and old["source"]!=new["source"],"after must be a direct child of before")
    check(old["job"]!=new["job"],"same release job twice")

def check_recipe(data,workflow,side,pair):
    check(sha(data)==RECIPE,side+" unexpected build recipe")
    for field,value in ((side.upper(),pair[side]["source"]),("IOS",pair["ios"])):
        check(re.findall(r"^  "+field+r": ([a-f0-9]{40})$",workflow,re.M)==[value],side+" workflow "+field)
    matrix=re.findall(r"^ +side: \[([a-z, ]+)\]$",workflow,re.M)
    check(len(matrix)==1 and side in matrix[0].split(", "),side+" missing matrix entry")
    for entry in ['ref: ${{ matrix.side == \'after\' && env.AFTER || env.BEFORE }}',
                  'name: Telegram ${{ matrix.side }}',
                  'test "$(git -C packages/Loom rev-parse HEAD)" = '+pair["loom"],
                  'bash ../checks/Release.sh "${{ matrix.side }}"',
                  'name: clean-${{ matrix.side }}-telegram',
                  'path: ${{ runner.temp }}/${{ matrix.side }}.tar.zst',
                  RECIPE+"  Release.sh", "git diff --exit-code HEAD -- packages/SettingsUI"]:
        check(workflow.count(entry)==1,side+" unexpected release workflow rule "+entry)

def telegram_hash(data,side):
    data=re.sub(r"\x1b\[[0-9;]*m","",data)
    found=re.findall(r"(?m)(?<![0-9a-f])([a-f0-9]{64})  /[^ \r\n]*/"+side+r"/Telegram\r?$",data)
    check(len(found)==1,side+" release SHA256 missing or ambiguous in selected job")
    return found[0]

def observe(pair,side,fetch=gh,require_ready=True,with_logs=False):
    row=pair[side]
    run=fetch("actions/runs/"+str(row["run"]))
    job=fetch("actions/jobs/"+str(row["job"]))
    check(run["id"]==job["run_id"]==row["run"] and job["id"]==row["job"],side+" run/job")
    check(run["repository"]["full_name"]==run["head_repository"]["full_name"]==REPO,side+" fork")
    check(run["event"]=="push" and run["actor"]["login"]=="markovvii" and run["path"]==WORKFLOW,side+" actor or workflow")
    check(run["head_sha"]==job["head_sha"]==row["head"] and run["head_branch"]==row["branch"],side+" workflow head")
    check(job["name"]=="Telegram "+side and job["run_attempt"]==run["run_attempt"],side+" selected job or attempt")
    commit=fetch("git/commits/"+row["source"])
    check(commit["sha"]==row["source"] and commit["tree"]["sha"]==row["tree"],side+" source tree")
    check([x["sha"] for x in commit["parents"]]==[row["parent"]],side+" source parent")
    def contents(filename):
        doc=fetch("contents/"+filename+"?ref="+row["head"])
        check(doc["type"]=="file" and doc["encoding"]=="base64",side+" invalid source file")
        return base64.b64decode(doc["content"])
    recipe,workflow=contents("Release.sh"),contents(WORKFLOW)
    check_recipe(recipe,workflow.decode(),side,pair)
    result=dict(row,workflowSHA256=sha(workflow),releaseSHA256=sha(recipe),status=job["status"],
                conclusion=job["conclusion"],attempt=job["run_attempt"],ready=False)
    if not require_ready and job["status"] in ("queued","waiting","in_progress","pending"):
        return result
    check(job["status"]=="completed" and job["conclusion"]=="success",side+" selected build is not successful")
    artifacts=fetch("actions/runs/"+str(row["run"])+"/artifacts?per_page=100")
    check(artifacts["total_count"]==len(artifacts["artifacts"]),side+" incomplete artifact list")
    artifacts=[a for a in artifacts["artifacts"] if a["name"]=="clean-"+side+"-telegram" and not a["expired"]]
    check(len(artifacts)==1,side+" archive missing, expired or ambiguous")
    artifact=artifacts[0]
    check(artifact["workflow_run"]["id"]==row["run"] and artifact["workflow_run"]["head_sha"]==row["head"],side+" artifact run/head")
    check(type(artifact["id"])==int and artifact["id"]>0 and artifact["size_in_bytes"]>0,side+" empty artifact")
    check(re.fullmatch("sha256:[0-9a-f]{64}",artifact.get("digest") or ""),side+" missing artifact digest")
    result.update(ready=True,artifact={k:artifact[k] for k in ("name","id","size_in_bytes","digest")})
    if with_logs:
        log=fetch("actions/jobs/"+str(row["job"])+"/logs",raw=True)
        result["telegramSHA256"]=telegram_hash(log.decode("utf-8","replace"),side)
    return result

def git(root,*args):
    return sp.check_output(["git","-C",str(root),*args],env=dict(os.environ,GIT_NO_LAZY_FETCH="1"))

def sources(pair,repos,live=False):
    validate_pair(pair)
    trees={}
    catalog={}
    for side in SIDES:
        row,root=pair[side],repos[side]
        rev=row["source"]
        def obj(path):
            return git(root,"rev-parse","--verify",rev+":"+path).decode().strip()
        if live:
            check(git(root,"rev-parse","HEAD").decode().strip()==rev,side+" unexpected checkout")
            check(git(root,"rev-parse","HEAD^").decode().strip()==row["parent"],side+" checkout parent")
        header=git(root,"cat-file","-p",rev).decode().split("\n\n",1)[0].splitlines()
        check(header[0]=="tree "+row["tree"] and [l[7:] for l in header if l.startswith("parent ")]==[row["parent"]],side+" git tree or parent")
        trees[side]={p:obj(p) for p in SHARED}
        check(trees[side]["packages/Loom"]==pair["loom"],side+" Loom submodule")
        libs=json.loads(git(root,"show",rev+":"+CATALOG))
        catalog[side]={(lib["name"],f["name"]):f for lib in libs for f in lib.get("functions",[])}
    check(trees["after"]==trees["before"],"different compiler or QR dependencies")
    a,b=catalog["before"],catalog["after"]
    change={k for k in a.keys()|b.keys() if a.get(k)!=b.get(k)}
    check(change=={("app","setCardLink"),("app","exportCard")} and ("app","setCardLink") not in b,"unexpected API changes")
    check(a["app","exportCard"]["parameters"]==["destination"] and b["app","exportCard"]["parameters"]==["destination","link","card"],"QR export signature")
    return trees["before"]

def download(side,state,temp):
    # This function is called only on the private GitHub Actions runner.
    check(os.environ.get("GITHUB_ACTIONS")=="true" and Path(os.environ["RUNNER_TEMP"])==temp,"runner-only archive access")
    record=state["artifact"]
    archive=temp/(side+".zip")
    with archive.open("xb") as out:
        sp.run(["gh","api","--method","GET","repos/"+REPO+"/actions/artifacts/"+str(record["id"])+"/zip"],stdout=out,check=True)
    with archive.open("rb") as stream:
        digest=hashlib.file_digest(stream,"sha256").hexdigest()
    check("sha256:"+digest==record["digest"],side+" release archive digest")
    dest=temp/side
    dest.mkdir()
    with zipfile.ZipFile(archive) as z:
        check(z.namelist()==[side+".tar.zst"],side+" unexpected zip contents")
        with z.open(side+".tar.zst") as stream:
            cmd=["tar","--zstd","--extract","--no-same-owner","--directory",str(dest),"--file=-"]
            with sp.Popen(cmd,stdin=sp.PIPE) as untar:
                while True:
                    data=stream.read(2**20)
                    if not data: break
                    untar.stdin.write(data)
                untar.stdin.close()
                check(untar.wait()==0,side+" decompression")
    archive.unlink()
    with (dest/"Telegram").open("rb") as executable:
        check(hashlib.file_digest(executable,"sha256").hexdigest()==state["telegramSHA256"],side+" executable SHA256 mismatch")
    check(os.access(dest/"Telegram",os.X_OK) and (dest/"libloom_gpui.so").is_file(),side+" Linux app bundle")

def main():
    check(os.environ.get("GITHUB_REPOSITORY")==REPO and os.environ.get("GITHUB_ACTOR")=="markovvii","expected fork actor")
    pair=json.loads(os.environ["PAIR_JSON"])
    report=Path(os.environ["RUNNER_TEMP"])/"proof/summary"
    report.mkdir(parents=True,exist_ok=True)
    evidence={"common":sources(pair,{"before":"app","after":"candidate"},True),"ios":pair["ios"]}
    for side in SIDES:
        state=evidence[side]=observe(pair,side,with_logs=True)
        print(side,state["source"],state["parent"],state["head"],state["job"],state["telegramSHA256"],state["artifact"])
    (report/"origin.json").write_text(json.dumps(evidence,indent=2))
    for side in SIDES:
        download(side,evidence[side],Path(os.environ["RUNNER_TEMP"]))

if __name__=="__main__":
    main()
