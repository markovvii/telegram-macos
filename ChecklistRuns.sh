#!/usr/bin/env bash
set -euo pipefail
report="$RUNNER_TEMP/package-report"
mkdir -p "$report"
exec > >(tee "$report/summary.log") 2>&1
test "$(uname -s)" = Linux
test "$(git rev-parse HEAD)" = "$SOURCE"
git diff --exit-code -- packages/ChatModeTypes


ulimit -c 0
swift --version
df -h .

# LoomScreensPlugin links the standalone bridge. The tests use the window library
# already built with Telegram's Rust crates by TelegramHost.window_library.
if ! CARGO_BUILD_JOBS=4 bash rust/app/build.sh > "$report/bridge.log" 2>&1; then
  tail -40 "$report/bridge.log"
  exit 1
fi

python3 -Bu - "$report" <<'PY'
from pathlib import Path
import os, re, subprocess as sp, sys

out = Path(sys.argv[1])
root = Path.cwd()
sys.path.insert(0, str(root / "packages/TelegramHost"))
import build

engine = out.parent / "engine"
env = os.environ | build.variables(engine)
host, calls = (Path(env[key]) for key in ("LOOM_HOST_LIBRARY", "CLIENT_CALLS_LIBRARY"))
native = engine / "native/target/release"
for path in [host / "libloom_gpui.so", calls / "libcall_engine.so", calls / "libopus.a",
             native / "libclient_native.a", root / "rust/app/build/libloom_bridge.a"]:
    if not path.is_file() or not path.stat().st_size:
        raise SystemExit(f"Missing library: {path}")
env["LD_LIBRARY_PATH"] = os.pathsep.join(filter(None, [str(host), str(calls), env.get("LD_LIBRARY_PATH")]))

command = ["swift", "test", "--package-path", "packages/ChatModeTypes", "--manifest-cache", "none",
           "--jobs", "4", "--disable-swift-testing", "-Xswiftc", "-gnone", "-Xswiftc", "-use-ld=lld",
           "-Xlinker", "-z", "-Xlinker", "nostart-stop-gc", "-Xlinker", "-L" + str(host),
           "-Xlinker", "-rpath", "-Xlinker", str(host.resolve()),
           "-Xlinker", "-rpath", "-Xlinker", str(calls.resolve()),
           "-Xlinker", "-lloom_gpui", "-Xlinker", "-lfreetype", "-Xlinker", "-lfontconfig",
           ]
command += ["-c", "release"]
from statistics import median
import shutil
suite = Path("packages/ChatModeTypes/Tests/ChatModeTypesTests/MessageTextUtils/PreviewRouteTimingTests.swift")
assert suite.parent.exists() and not suite.exists()
shutil.copyfile("../checks/PreviewRouteTimingTests.swift", suite)
def apply(*args):
    sp.run(["git","apply","--index","--whitespace=error",*args],check=True)
    sp.run(["git","diff","--cached","--check"],check=True)
def run(key, filters=()):
    env["TG_ISOLATED_PROFILE"] = f"safe-todo-{key}-{os.environ['GITHUB_RUN_ID']}"
    log = out / (key+".log")
    with log.open("wb") as stream:
        rv = sp.run(["xvfb-run","-a","-s","-screen 0 1280x900x24 -nolisten tcp","dbus-run-session","--",*command,*filters],env=env,stdout=stream,stderr=sp.STDOUT)
    text = log.read_text(errors="replace")
    matches = re.findall(r"^Test Case '([^']+)' (passed|failed|skipped)",text,re.M)
    print(key,"exit",rv.returncode,"ran",len(matches),"failed",[k for k,s in matches if s=="failed"][:20])
    if rv.returncode:
        print("\n".join(l[:185] for l in text.splitlines() if ": error:" in l or "Signal " in l or "overflow" in l)[:1500], text[-520:])
    return rv.returncode,dict(matches),text

data = {}
results = {}
for phase in ("original","omitted","fixed","restored"):
    if phase == "omitted":
        apply("../checks/omitted.patch")
        rc, cases, text = run(phase,("--filter","TodoServiceTextTests/testAddedTaskEntitiesStayOnTheirTaskInUTF16"))
        assert "testAddedTaskEntitiesStayOnTheirTaskInUTF16" in text
        expected = rc != 0 and bool(re.search(r"Illegal instruction|Signal 4|arithmetic overflow|signal code 4|Swift runtime failure",text,re.I))
        print("Original failure matches missing range",expected)
        continue
    if phase == "fixed":
        apply("../checks/safe-source.patch")
        sp.run(["git","apply","--check","--reverse","--index","../checks/safe-checklist.patch"],check=True)
    if phase == "restored":
        apply("--reverse","../checks/safe-checklist.patch")
        sp.run(["git","diff","--exit-code","HEAD","--","packages/ChatModeTypes"],check=True)
    filters = ("--filter","PreviewRouteTimingTests/testRealMessages") if phase=="restored" else ()
    rc,cases,text=run(phase,filters)
    results[phase]=rc,cases
    table = re.findall(r"^TIME_PREVIEW (\w+) (\d+) (\d+) (\d+)$",text,re.M)
    assert len(table)==90, text[-620:]
    data[phase]={}
    for kind in ("plain","mixed","topic","checklist","add","reopen"):
        samples=[(int(ns)/1000,check) for name,_,ns,check in table if name==kind]
        assert len(samples)==15 and len(set(v for _,v in samples))==1
        data[phase][kind]=(median(v for v,_ in samples),samples[0][1])
        print(phase,kind,"ns per preview, checksum",data[phase][kind])
for kind in data["original"]:
    a,b,c=(data[key][kind] for key in ("original","fixed","restored"))
    assert a[1]==b[1]==c[1]
    print(kind,"delta ns per call vs mean of both originals",b[0]-(a[0]+c[0])/2)
assert expected, "Review baseline log"
for key,(rc,cases) in results.items():
    assert not rc and cases
    if key!="restored":
        assert any(k.endswith("testAddedTaskEntitiesStayOnTheirTaskInUTF16") and v=="passed" for k,v in cases.items())
        assert len(cases)>=100
assert {k for k,v in results['original'][1].items() if v=='passed'} <= {k for k,v in results['fixed'][1].items() if v=='passed'}
PY
