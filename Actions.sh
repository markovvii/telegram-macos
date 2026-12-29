#!/usr/bin/env bash
set -euo pipefail
report="$RUNNER_TEMP/package-report"
mkdir -p "$report"
exec > >(tee "$report/summary.log") 2>&1
test "$(uname -s)" = Linux
test "$(git rev-parse HEAD)" = "$SOURCE"
git diff --exit-code -- packages/ChatUI
git apply --check ../checks/actions-tests.patch ../checks/menu-actions.patch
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

command = ["swift", "build", "--configuration", "release", "--build-tests", "--package-path", "packages/ChatUI", "--manifest-cache", "none",
           "--jobs", "4", "-Xswiftc", "-enable-testing", "-Xswiftc", "-gnone", "-Xswiftc", "-use-ld=lld",
           "-Xlinker", "-z", "-Xlinker", "nostart-stop-gc", "-Xlinker", "-L" + str(host),
           "-Xlinker", "-rpath", "-Xlinker", str(host), "-Xlinker", "-rpath", "-Xlinker", str(calls),
           "-Xlinker", "--as-needed", "-Xlinker", "-lloom_gpui", "-Xlinker", "--no-as-needed", "-Xlinker", "-lfreetype", "-Xlinker", "-lfontconfig",
           ]
print(" ".join(command))
import json, statistics, time, shutil
fixture = root / "packages/ChatUI/Tests/ChatUITests/ChatEphemeralMessageRenderingTests.swift"
native = root / "packages/ChatUI/Sources/ChatUI/Compact/ChatLoomDrawnRowNative.swift"
body = (root.parent/"checks/Timed.swift").read_text()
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
logs={}
binaries={}
for side in ("stock","changed"):
    print("Release build",side)
    if side=="changed":
        sp.run(["git","apply","--index","../checks/menu-actions.patch"],check=True)
    old = {path:path.read_text() for path in (fixture,native,*(fixture.parent/(stem+".swift") for stem in debug_probes))}
    marker="        var replies: [MessageId] = []"
    assert old[native].count("private func linkActions(")==1
    assert old[fixture].count(marker)==1
    try:
        release_probes()
        native.write_text(old[native].replace("private func linkActions(","func linkActions("))
        fixture.write_text("import Dispatch\n" + old[fixture].replace(marker,body+marker))
        buildlog=out/f"{side}.log"
        with buildlog.open("wb") as stream:
            p=sp.run(command, env=env, stdout=stream, stderr=sp.STDOUT,timeout=13700 if side=="stock" else 4100)
        if p.returncode:
            txt=buildlog.read_text(errors="replace").splitlines()
            for line in [line for line in txt if "error:" in line][:14]+txt[-11:]: print(line[:200])
            p.check_returncode()
        binary_dir=Path(sp.check_output([*command,"--show-bin-path"],text=True,env=env).strip().splitlines()[-1])
        [exe] = binary_dir.glob("*.xctest")
        print("Built",exe.name,flush=True)
        assert "release" in str(exe) and exe.stat().st_size>10000,exe
        copied=exe.with_name("rows-"+side)
        assert not copied.exists()
        shutil.copy2(exe,copied)
        binaries[side]=copied
        sp.run(["sha256sum",copied], check=True)
    finally:
        for path,initial in old.items(): path.write_text(initial)
    sp.run(["git","diff","--exit-code","--","packages/ChatUI"],check=True)
data = {}
for i,side in enumerate(("stock","changed","changed","stock","changed","stock","stock","changed")):
    exe=binaries[side]
    label=f"{side}-{i}"
    time.sleep(2)
    d=dict(env,TG_ISOLATED_PROFILE=f"{label}-{os.environ['GITHUB_RUN_ID']}",ROW_MEASUREMENT=label,TZ="UTC")
    cmd=["xvfb-run","-a","-s","-screen 0 1280x900x24 -nolisten tcp","dbus-run-session","--",exe,"ChatUITests.ChatHistoryMediaModeTests/testPrivateReplyRowsAndMenusAgree"]
    result=sp.run(cmd,env=d,capture_output=True,timeout=180)
    alltext=(result.stdout+result.stderr).decode(errors="replace")
    (out/f"{label}.txt").write_text(alltext)
    if result.returncode or "Executed 1 test, with 0 failures" not in alltext:
        print(alltext[-2300:])
        raise RuntimeError(f"No valid sample {side}")
    by={}
    for line in alltext.splitlines():
        if line.startswith("ROW-ACTIONS "):
            _,tag,name,n,elapsed,loops,amount=line.split()
            assert label==tag and int(amount)>0
            if int(n)>=2:
                by.setdefault(name,[]).append(int(elapsed)/int(loops))
    assert len(by)==5 and all(len(v)==10 for v in by.values()),by.keys()
    data[label]=by
    print(label,{k: round(statistics.median(v),1) for k,v in by.items()})
(out/"measurements.json").write_text(json.dumps(data))
for name in by:
    values=[statistics.median(statistics.median(result[name]) for label,result in data.items() if label.startswith(key)) for key in ("stock","changed")]
    print("ns/row",name,*values,"delta %",round(100*(values[1]/values[0]-1),1))
PY
