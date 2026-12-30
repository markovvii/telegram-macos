#!/usr/bin/env bash
set -euo pipefail
report="$RUNNER_TEMP/package-report"
mkdir -p "$report"
exec > >(tee "$report/summary.log") 2>&1
test "$(uname -s)" = Linux
test "$(git rev-parse HEAD)" = "$SOURCE"
git diff --exit-code -- packages/ChatListUI
git apply --check --index --whitespace=error ../checks/keyboard.patch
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
casepatch = Path("../checks/keyboard-case.patch")
run = lambda *a: sp.run(["git",*a], check=True)
for phase in ("before","red","after","fresh-frame","deferred"):
    if phase == "red":
        run("apply", "--whitespace=error", casepatch)
        t=test.read_text()
        assert t.count("highlightStep: step,")==1
        test.write_text(t.replace("highlightStep: step,", "highlightDirection: step.signum(),"))
    if phase == "after":
        test.write_text(original_test)
        run("diff","--exit-code","HEAD","--","packages/ChatListUI")
        run("apply","--index","--whitespace=error","../checks/keyboard.patch")
        landed = source.read_text()
    if phase == "fresh-frame":
        t=test.read_text()
        for name in ("insetList","nonZero","list","hi"):
            t=re.sub(r'(?m)^        '+name+r'\.view\.scroll\(.*$', lambda m:m.group(0)+"\n        "+name+".view.updateNow()", t)
        t=t.replace("list.scroll.contentInsetBottom = 90","list.view.setScrollInsets(top: 0, bottom: 90)\n        list.view.updateNow()")
        t=t.replace("func reveal(_ row: Int) { ChatListKeyboardSelection", "func reveal(_ row: Int) { list.view.updateNow(); ChatListKeyboardSelection")
        t=t.replace("            XCTAssertEqual(hi.scroll.scrollOffset.y,", "            hi.view.updateNow()\n            XCTAssertEqual(hi.scroll.scrollOffset.y,")
        test.write_text(t)
    if phase == "deferred":
        call = "view.element(id: key) == nil, view.reveal(id: key, animated: false, flash: false) { return }"
        assert landed.count(call)==1
        source.write_text(landed.replace(call,'view.element(id: key) == nil {\n            view.revealMinimalWhenReady(id: key, edge: step > 0 ? "top" : "bottom", previous: previous)\n            return\n        }'))
        t=test.read_text()
        test.write_text(t.replace("            XCTAssertEqual(hi.scroll.scrollOffset.y,", "            if abs(step) > 1 {\n                let until = Date(timeIntervalSinceNow: 0.8)\n                while Date()<until { RunLoop.main.run(until: Date(timeIntervalSinceNow: 0.02)); hi.view.updateNow() }\n            }\n            XCTAssertEqual(hi.scroll.scrollOffset.y,"))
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
        raise SystemExit("No tests ran.")
    if phase=="before": names=set(cases)
    assert names == set(cases) and len(names)>100
    (out/(phase+"-tests.txt")).write_text(test.read_text())
    (out/(phase+"-selection.txt")).write_text(source.read_text())
    if phase in ("before","after"): passed[phase+"-status"]=rv.returncode
print("New failures:", sorted(passed["before"] - passed["after"]))
print("Newly passing:", sorted(passed["after"] - passed["before"]))
if passed["after-status"] or not passed["before"] <= passed["after"]: raise SystemExit("Inspect the suite and frame checks")
PY
