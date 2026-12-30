from pathlib import Path
import os, subprocess as sp, hashlib, sys, shutil
os.environ["CARGO_TERM_COLOR"]="never"
assert sys.platform=="win32" and os.environ.get("RUNNER_ENVIRONMENT")=="github-hosted"
assert os.environ.get("GITHUB_REPOSITORY")=="markovvii/telegram-macos"
root=Path("source")
out=Path(os.environ["RUNNER_TEMP"])/"proof"
out.mkdir()
source=root/"crates/gpui_renderer_d3d11/src/directx_renderer.rs"
patch=Path("sparse-corners.patch").resolve()
assert hashlib.sha256(patch.read_bytes()).hexdigest()=="4ce076b89f23b556041df05b8c410e1b258f025a937a1f6b2f681f0e445a5c8c"
assert sp.check_output(["git","rev-parse","HEAD"],cwd=root).decode().strip()==os.environ["BASE"]
assert hashlib.sha256(source.read_bytes()).hexdigest()=="2f48f3b9dd80ec861f81cd54580f121b2e230c2c9214e8da168b95c875b0b285"

def run(label,cmd,expect=False):
    file=out/(label+".log")
    print("Starting",label,flush=True)
    with file.open("wb") as w:
        status=sp.run(cmd,stdout=w,stderr=sp.STDOUT,cwd=root,timeout=2400).returncode
    msg=file.read_text(encoding="utf-8",errors="replace")
    print(label,status,msg[-1900:] if status else msg[-570:],flush=True)
    if expect: assert not status
    return status,msg

pkg="gpui_renderer_d3d11"
args=["--locked","-p",pkg,"--release","--lib","-j","4"]
tests=["cargo","test",*args]
sp.run(["git","apply","--index",str(patch)],cwd=root,check=True)
sp.run(["git","diff","--check","HEAD"],cwd=root,check=True)
f,_=run("format",["cargo","fmt","-p",pkg,"--","--check"])
name="window_keeps_unchanged_content_between_dirty_rectangles"
fixed=source.read_text(encoding="utf-8")
needle="let depth = if regions.is_some() { 1.0 } else { 0.0 };"
assert fixed.count(needle)==1 and fixed.count("fn "+name+"(")==1
source.write_text(fixed.replace(needle,"let depth = 0.0;"),encoding="utf-8",newline="\n")
bad,red=run("missing-mask",tests+[name,"--","--nocapture"])
source.write_text(fixed,encoding="utf-8",newline="\n")
good,ok=run("repaired",tests+[name,"--","--nocapture"])
status,all_tests=run("all",tests+["--","--test-threads=1"])
lint,_=run("clippy",["cargo","clippy","--locked","-p",pkg,"--release","--all-targets","--all-features","-j","4","--","--deny","warnings"])
if status or lint:
    sp.run(["git","restore","--source=HEAD","--worktree","--",str(source.relative_to(root))],cwd=root,check=True)
    if status:run("baseline",tests+["--","--test-threads=1"])
    if lint:run("baseline-lint",["cargo","clippy","--locked","-p",pkg,"--release","--all-targets","--all-features","-j","4","--","--deny","warnings"])
print("Final result",bad,good,status,lint,f)
assert bad!=0 and "redrawing the panels erased unchanged content" in red
assert not good and "1 passed;" in ok
assert not (f or status or lint)
