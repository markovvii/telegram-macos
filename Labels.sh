#!/usr/bin/env bash
set -euo pipefail
report="$RUNNER_TEMP/package-report"
mkdir -p "$report"
exec > >(tee "$report/summary.log") 2>&1
test "$(uname -s)" = Linux
test "$(git rev-parse HEAD)" = "$SOURCE"
git diff --exit-code -- packages/ChatUI
git apply --check ../checks/actions-tests.patch ../checks/actions-once.patch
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

command = ["swift", "test", "--configuration", "release", "--disable-swift-testing", "--package-path", "packages/ChatUI", "--manifest-cache", "none",
           "--jobs", "4", "-Xswiftc", "-enable-testing", "-Xswiftc", "-gnone", "-Xswiftc", "-use-ld=lld",
           "-Xlinker", "-z", "-Xlinker", "nostart-stop-gc", "-Xlinker", "-L" + str(host),
           "-Xlinker", "-rpath", "-Xlinker", str(host), "-Xlinker", "-rpath", "-Xlinker", str(calls),
           "-Xlinker", "--as-needed", "-Xlinker", "-lloom_gpui", "-Xlinker", "--no-as-needed", "-Xlinker", "-lfreetype", "-Xlinker", "-lfontconfig",
           ]
print(" ".join(command))
import json, statistics, time, shutil
fixture = root / "packages/ChatUI/Tests/ChatUITests/ChatEphemeralMessageRenderingTests.swift"
native = root / "packages/ChatUI/Sources/ChatUI/Compact/ChatLoomDrawnRowNative.swift"
body = (root.parent/"checks/Labels.swift").read_text()
debug_probes = {
    "ChatCompactActionAndStoryTests": ("testStoryMentionCardsRingsForwardedHeaderAndLoadingPlaceholder", "loadingStoryProbe"),
    "ChatControllerHistoryTests": ("testAJumpArrivesAndLightsItsMessageUp", "highlightStarts"),
    "ChatLoomHistoryModelFlowTests": ("testResizeMorphDisplayScalesReplyJumpsAndProgrammaticScroll", "highlightStarts"),
    "ChatTopicSeparatorTests": ("testDrawnTopicKeepsOnePressTargetAndServiceRowsNeverMountViews", "liveDocuments"),
}
def release_probes():
    for name,(method,probe) in debug_probes.items():
        path=fixture.parent / (name+".swift")
        initial=path.read_text()
        start=initial.index("    func "+method+"(")
        end=initial.index("\n    }\n",start)+len("\n    }\n")
        assert probe in initial[start:end]
        print("Omit unrelated Debug-only probe from this Release timing harness:",method)
        path.write_text(initial[:start]+"    #if DEBUG\n"+initial[start:end]+"    #endif\n"+initial[end:])
prefix=["xvfb-run","-a","-s","-screen 0 1280x900x24 -nolisten tcp","dbus-run-session","--"]
focus="testPrivateReplyRowsAndMenusAgree"
binaries,calibrated,data={},{},{}
def run(args,label,timeout):
    d=dict(env,TG_ISOLATED_PROFILE=f"{label}-{os.environ['GITHUB_RUN_ID']}",ROW_MEASUREMENT=label,TZ="UTC")
    log=out/(label+".log")
    with log.open("wb") as stream:
        r=sp.run(prefix+args,env=d,stdout=stream,stderr=sp.STDOUT,timeout=timeout)
    text=log.read_text(errors="replace")
    if r.returncode or "Executed 1 test, with 0 failures" not in text:
        print("Test command did not pass", label,r.returncode,text[-1900:])
        return None,{}
    by,amounts={},{}
    for line in text.splitlines():
        if line.startswith("ROW-ACTIONS "):
            _,tag,name,n,elapsed,loops,amount=line.split()
            assert label==tag and int(amount)>=0
            amounts.setdefault(name,set()).add(int(amount))
            if int(n)>=2:
                by.setdefault(name,[]).append(int(elapsed)/int(loops))
    if len(by)!=5 or any(len(v)!=10 for v in by.values()):
        print("Missing samples",label,by.keys())
        return None,{}
    assert all(len(v)==1 for v in amounts.values())
    counts={name:next(iter(v)) for name,v in amounts.items()}
    print(label,{k: round(statistics.median(v),1) for k,v in by.items()},counts)
    data[label]=by
    (out/"observed.json").write_text(json.dumps(data))
    path=re.search(r"^EXECUTED-BINARY (.+)$",text,re.M)
    return Path(path.group(1).strip()) if path else None, counts
for side in ("stock","changed"):
    print("Release build",side)
    if side=="changed":
        sp.run(["git","apply","--index","../checks/actions-once.patch"],check=True)
    old = {path:path.read_text() for path in (fixture,native,*(fixture.parent/(stem+".swift") for stem in debug_probes))}
    marker="        var replies: [MessageId] = []"
    assert old[native].count("private func linkActions(")==1
    assert old[fixture].count(marker)==1
    try:
        release_probes()
        native.write_text(old[native].replace("private func linkActions(","func linkActions("))
        timed = body if side == "stock" else body.replace("native.linkActions(row)", "native.linkActions(row, label: label)")
        assert ("label: label" in timed) == (side == "changed")
        fixture.write_text("import Dispatch\n" + old[fixture].replace(marker,timed+marker))
        exe,counts=run([*command,"--filter",focus],side+"-initial",13700 if side=="stock" else 6100)
        if not counts: raise SystemExit("test failed before timing")
        calibrated[side]=counts
        if exe and exe.name != "ChatUITests-test-runner" and exe.is_file() and exe.stat().st_size>10000 and exe.resolve().is_relative_to(root):
            print("Built",exe.name)
            copied=exe.with_name("rows-"+side)
            assert not copied.exists()
            shutil.copy2(exe,copied)
            binaries[side]=copied
            sp.run(["sha256sum",copied], check=True)
        for rep in range(5):
            _,counts=run([*command,"--skip-build","--filter",focus],f"{side}-block-{rep}",240)
            if counts!=calibrated[side]: raise SystemExit("unstable checksum")
    finally:
        for path,initial in old.items(): path.write_text(initial)
    sp.run(["git","diff","--exit-code","--","packages/ChatUI"],check=True)
(out/"blocks.json").write_text(json.dumps(data))
assert calibrated["stock"]!=calibrated["changed"],calibrated
block={k:v for k,v in data.items() if "-block-" in k}
data={}
if len(binaries)==2:
    for i,side in enumerate(("stock","changed","changed","stock","changed","stock","stock","changed")):
        time.sleep(2)
        _,counts=run([str(binaries[side]),"ChatUITests.ChatHistoryMediaModeTests/"+focus], f"{side}-{i}",200)
        if counts!=calibrated[side]:
            print("Direct invocation unavailable; reporting separate SwiftPM blocks")
            break
if len(data)!=8:
    print("Reporting grouped runs")
    data=block
else:
    print("Reporting counterbalanced runs")
(out/"measurements.json").write_text(json.dumps(data))
for name in calibrated["stock"]:
    values=[statistics.median(statistics.median(result[name]) for label,result in data.items() if label.startswith(key)) for key in ("stock","changed")]
    print("ns/row",name,*values,"delta %",round(100*(values[1]/values[0]-1),1))
PY
