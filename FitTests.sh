#!/usr/bin/env bash
set -euo pipefail
report="$RUNNER_TEMP/package-report"
mkdir -p "$report"
exec > >(tee "$report/summary.log") 2>&1
test "$(uname -s)" = Linux
test "$(git rev-parse HEAD)" = "$SOURCE"
git diff --exit-code -- packages/ChatListUI
git apply --check --index --whitespace=error ../checks/fit-client.patch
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

command = ["swift", "test", "--package-path", "packages/ChatListUI", "--manifest-cache", "none",
           "--jobs", "4", "--disable-swift-testing", "-Xswiftc", "-gnone", "-Xswiftc", "-use-ld=lld",
           "-Xlinker", "-z", "-Xlinker", "nostart-stop-gc", "-Xlinker", "-L" + str(host),
           "-Xlinker", "-rpath", "-Xlinker", str(host.resolve()),
           "-Xlinker", "-rpath", "-Xlinker", str(calls.resolve()),
           "-Xlinker", "-lloom_gpui", "-Xlinker", "-lfreetype", "-Xlinker", "-lfontconfig",
           ]
print(" ".join(command))
passed = {}
test = Path("packages/ChatListUI/Tests/ChatListUITests/ChatListLoomSelectionTests.swift")
source = Path("packages/ChatListUI/Sources/ChatListUI/ChatListKeyboardSelection.swift")
original_test = test.read_text()
helper=test.with_name('ChatListKeyboardList.swift')
original_helper=helper.read_text()
casepatch = Path("../checks/fit-case.patch")
run = lambda *a: sp.run(["git",*a], check=True)
observed = {}
for phase in ("before","red","late","after","repeat"):
    if phase == "red":
        run("apply", "--whitespace=error", casepatch)
        t=helper.read_text()
        assert t.count("highlightStep: step,")==1
        tail=',\n            onScrolledAway: { view.setScrollInsets(top: 0, bottom: $0 ? bottomIfAway : 0) }'
        assert t.count(tail)==1
        helper.write_text(t.replace(tail,'').replace("highlightStep: step,", "highlightDirection: step?.signum(),"))
    if phase == "late":
        helper.write_text(original_helper)
        test.write_text(original_test)
        run("diff","--exit-code","HEAD","--","packages/ChatListUI")
        run("apply","--index","--whitespace=error","../checks/fit-client.patch")
        landed = source.read_text()
        update='            if list.frame.height > 0 { onScrolledAway?(list.clampedScrollOffset(offset) > list.frame.height) }\n'
        assert landed.count(update)==1
        source.write_text(landed.replace(update,''))
    if phase == "after":
        source.write_text(landed)
        run("diff","--exit-code","--","packages/ChatListUI")
    if phase in ("repeat","after"):
        assert source.read_text()==landed
    print("Phase",phase,flush=True)
    sp.run(["git","diff","--cached","--check"],check=True)
    sp.run(["git","diff","--cached","--stat"],check=True)
    env["TG_ISOLATED_PROFILE"] = f"rows-{phase}-{os.environ['GITHUB_RUN_ID']}"
    log = out / (phase + ".log")
    with log.open("wb") as stream:
        rv = sp.run(["xvfb-run", "-a", "-s", "-screen 0 1280x900x24 -nolisten tcp", "dbus-run-session", "--", *command],
                    env=env, stdout=stream, stderr=sp.STDOUT)
    text = log.read_text(errors="replace")
    matches = re.findall(r"^Test Case '([^']+)' (passed|failed|skipped)", text, re.M)
    cases = dict(matches)
    passed[phase] = {case for case in cases if cases[case] == "passed"}
    failures = [name for name, result in matches if result == "failed"]
    print(phase, rv.returncode, "cases", len(matches), "passed", len(passed[phase]), "failures", failures[:25])
    print("Keyboard tests", [(case, res) for case, res in matches if "ChatListLoomSelectionTests" in case])
    if rv.returncode:
        for line in [line for line in text.splitlines() if ": error:" in line or "error while loading" in line][:15]:
            print(line[:350])
        print(text[-1300:])
    if not matches:
        if phase in ("before","red","after","fresh-frame","probe"):
            raise SystemExit("No tests ran.")
        print("No tests ran", phase)
        continue
    if phase=="before": names=set(cases)
    assert names == set(cases) and len(names)>100
    (out/(phase+"-helper.txt")).write_text(helper.read_text())
    (out/(phase+"-tests.txt")).write_text(test.read_text())
    (out/(phase+"-selection.txt")).write_text(source.read_text())
    observed[phase]=(rv.returncode, failures, "chat-30" in text, "1490.0" in text, "1640.0" in text)
print("Phase checks", observed)
print("New failures:", sorted(passed["before"] - passed["after"]))
print("Newly passing:", sorted(passed["after"] - passed["before"]))
for phase in ("before","after","repeat"):
    assert observed[phase][0]==0 and passed[phase]==names and len(names)>=140
for phase in ("red","late"):
    code, failures, target, old, new = observed[phase]
    assert code and target and (old or phase=='red') and new and len(failures)==1 and "testKeyboardSelectionScrollsTheViewport" in failures[0]
PY
