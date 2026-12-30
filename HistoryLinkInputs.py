#!/usr/bin/python3
"""Verify the frozen Release pair. Only the download stage receives GH_TOKEN."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess as sp
import sys
import tarfile
import zipfile

REPO = "markovvii/telegram-macos"
RUN = 52769031600
HEAD = "24d31a7a25058f38838afb5b5f88471796e13b31"
SOURCE = "98795241b76b7e24f9d2d0862f4438a86cc21a0d"
IOS = "4deeba4cc81a86e8358f359b431b8cfd9bd17845"
LOOM = "1be4d1119016d35a259ba3063980c4d4f13bc825"
GITLINK = "3424044f5e30f889be71d1c5f54e7dd8f7614a12"
BACKEND = "packages/TelegramCoreBackend/Sources/TelegramEngineBackend/LoomAppDataAccountBackend.swift"
DOC = "packages/ChatModeTypes/Sources/ChatModeTypes/Loom/chat.service.presentation.loom"
TEST = DOC.removesuffix(".loom") + ".test.loom"
SIDES = ("before", "after")
NAMES = {"proof": "history-comparison", **{s:"history-"+s+"-telegram" for s in SIDES}}
CHECKS = Path(__file__).resolve().parent


def check(ok, message):
    if not ok:
        raise RuntimeError(message)


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def api(endpoint, output=sp.PIPE):
    result = sp.run(["gh","api",f"repos/{REPO}/actions/{endpoint}"], stdin=sp.DEVNULL,
                    stdout=output, check=True, timeout=360)
    if output == sp.PIPE:
        return json.loads(result.stdout)


def download(tmp):
    path = f"runs/{RUN}"
    run = api(path)
    check(run["id"] == RUN and run["head_sha"] == HEAD and run["event"] == "push"
          and run["repository"]["full_name"] == REPO and run["head_branch"] == "codex/qa28-topic-with-host"
          and run["status"] == "completed" and run["conclusion"] in ("success","failure"),
          "Wrong or unfinished original workflow")
    # The original screen check rejects byte-identical executables even when
    # the packaged service bytecode changed. Never waive either Release build.
    jobs = api(path+"/jobs?per_page=100")["jobs"]
    job, = [j for j in jobs if j["name"] == "compare" and j["head_sha"] == HEAD]
    steps = {step["name"]:step["conclusion"] for step in job["steps"]}
    for step in ("Install the topics sample and build the baseline with the one-line compatibility change",
                 "Apply only the history topic change and repeat the Release build"):
        check(steps.get(step) == "success", "Release build did not finish")
    failed = [name for name,value in steps.items() if value == "failure"]
    expected = ["Compare creation, edits and replies in private Telegram windows"] if run["conclusion"] == "failure" else []
    check(failed == expected, "Unexpected original workflow failure")
    print("Original workflow",run["conclusion"],failed,flush=True)
    records = api(path+"/artifacts?per_page=100")["artifacts"]
    proof = dict(run=RUN, head=HEAD, original_result=run["conclusion"], failed_steps=failed,
                 source=SOURCE, ios=IOS, loom=LOOM, client_ios_gitlink=GITLINK, artifacts={})
    for key,name in NAMES.items():
        artifact, = [a for a in records if a["name"] == name and not a["expired"]]
        sha, size = artifact["digest"], artifact["size_in_bytes"]
        check(re.fullmatch("sha256:[0-9a-f]{64}",sha) and 0 < size < 4*2**30, "Invalid artifact metadata")
        outer = tmp/(key+".zip")
        with outer.open("xb") as f:
            api(f"artifacts/{int(artifact['id'])}/zip",f)
        check(outer.stat().st_size == size and "sha256:"+digest(outer) == sha, "Outer artifact mismatch")
        proof["artifacts"][key] = dict(name=name,id=artifact["id"],digest=sha,size=size)
        print("Verified",name,sha,flush=True)
    (tmp/"records"/"origin.json").write_text(json.dumps(proof,indent=2)+"\n")


def git(folder,*args):
    return sp.check_output(["git","-C",str(folder),*args],text=True).strip()


def inputs(tmp, source):
    check("GH_TOKEN" not in os.environ and "GITHUB_TOKEN" not in os.environ, "Unexpected credentials")
    check(git(source,"rev-parse","HEAD") == SOURCE and git(source,"rev-parse","HEAD:packages/Loom") == LOOM
          and git(source,"rev-parse","HEAD:submodules/telegram-ios") == GITLINK, "Source revision mismatch")
    record = tmp/"records"
    proof = json.loads((record/"origin.json").read_text())
    def verified(key):
        path, meta = tmp/(key+".zip"), proof["artifacts"][key]
        check(meta["name"] == NAMES[key] and meta["size"] == path.stat().st_size
              and meta["digest"] == "sha256:"+digest(path), "Artifact changed")
        return zipfile.ZipFile(path)
    with verified("proof") as z:
        check(len(z.namelist()) == len(set(z.namelist())), "Duplicate receipt entry")
        def lines(name):
            check(z.getinfo(name).file_size < 65536, "Oversized receipt")
            return z.read(name).decode().splitlines()
        check(lines("revisions") == [f"{SOURCE} {IOS} {LOOM}"] and lines("client-ios-gitlink") == [GITLINK],
              "Receipt revisions mismatch")
        check(lines("staged") == [DOC,TEST], "Unexpected staged changes")
        scripts = ["SlotFixture.py","Capture.py","PanelFocus.py","Release.sh","history.patch"]
        check(lines("sources") == [digest(CHECKS/f)+"  "+f for f in scripts], "Different sample or patch")
        proof["original_summary_present"] = "topics/summary.json" in z.namelist()
        (record/"origin.json").write_text(json.dumps(proof,indent=2)+"\n")
        patch = lines("compile-compat.patch")
        check([s for s in patch if s.startswith("diff --git ")] == [f"diff --git a/{BACKEND} b/{BACKEND}"],
              "Different compatibility patch")
        (tmp/"compat.patch").write_text("\n".join(patch)+"\n")
        receipts = {side:(lines(side+".bundle.sha256"),lines(side+".sha256")) for side in SIDES}
    # Reconstruct the two edits in private scratch space. The git checkout,
    # the two extracted programs and their resources are never patched.
    scratch = tmp/"expected"
    for path in (DOC,TEST,BACKEND):
        (scratch/path).parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(source/path,scratch/path)
    check(git(scratch,"hash-object",BACKEND) == "0753ec93848932ca00002eb618ba502a39aa6502",
          "Different original backend")
    git(scratch,"apply","--whitespace=error",str(tmp/"compat.patch"))
    check(git(scratch,"hash-object",BACKEND) == "37e3cdf186a41ac9acfb1cf847b934f4108c6b96",
          "Different common backend correction")
    git(scratch,"apply","--whitespace=error",str(CHECKS/"history.patch"))
    check(git(scratch,"hash-object",DOC) == "b316bd164fb948ec593aac2f77279537a1a25916"
          and git(scratch,"hash-object",TEST) == "582a90cdbfcd3afeee137a7de1fea3e7753abfed",
          "Different candidate document or regression test")

    def regular(member, dest):
        check(member.isfile() or member.isdir(), "Unsupported entry in Release tar")
        return tarfile.data_filter(member,dest)
    apps = {}
    for side in SIDES:
        target = tmp/side
        target.mkdir()
        archive = tmp/(side+".tar.zst")
        with verified(side) as z:
            check(z.namelist() == [archive.name], "Wrong archive member")
            with z.open(archive.name) as src, archive.open("xb") as f:
                shutil.copyfileobj(src,f,1024*1024)
        outer, inner = receipts[side]
        check(outer == [digest(archive)+"  "+archive.name], "Release tar digest mismatch")
        with sp.Popen(["zstd","-dc",archive],stdout=sp.PIPE) as unzip:
            with tarfile.open(fileobj=unzip.stdout, mode="r|") as tar:
                tar.extractall(target,filter=regular)
            while unzip.stdout.read(1024*1024):
                pass
            check(unzip.wait() == 0, "Invalid zstd stream")
        check(inner == [digest(target/f)+"  "+f for f in ("Telegram","libloom_gpui.so")],
              "Release program or graphics library mismatch")
        apps[side] = target/"Telegram"
        check(os.access(apps[side],os.X_OK), "Not executable")
        (record/(side+".sha256")).write_text("\n".join(outer+inner)+"\n")
    from AuthorLinks import build_pair
    pair = build_pair(apps)
    for side, data in pair.items():
        root = source if side == "before" else scratch
        check((apps[side].parent/data["document"]).read_bytes() == (root/DOC).read_bytes(),
              "Bundled document differs from source")
        print(side,data,flush=True)
    (record/"builds.json").write_text(json.dumps(pair,indent=2)+"\n")


if __name__ == "__main__":
    os.umask(0o077)
    check(sys.platform=="linux" and os.getuid()!=0 and os.environ.get("GITHUB_ACTIONS")=="true"
          and os.environ.get("GITHUB_REPOSITORY")==REPO and os.environ.get("RUNNER_ENVIRONMENT")=="github-hosted",
          "Expected a hosted runner in the QA fork")
    folder = Path(os.environ["RUNNER_TEMP"])/"history-links"
    if sys.argv[1:] == ["fetch"]:
        folder.mkdir()
        (folder/"records").mkdir()
        download(folder)
    elif sys.argv[1:] == ["verify"]:
        inputs(folder,Path("source").resolve(strict=True))
    else:
        sys.exit("Use fetch or verify")
