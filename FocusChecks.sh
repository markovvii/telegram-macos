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
for phase in ("before","red","after","fresh-frame","probe","direct","realized","offset","located","edge","edge-blind","after-scroll","window"):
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
    if phase == "probe":
        stable=test.read_text()
        anchor="        if let step = highlightStep, abs(step) > 1, view.element(id: key) == nil, view.reveal(id: key, animated: false, flash: false) { return }"
        assert landed.count(anchor)==1
        trial="""        if let step = highlightStep, abs(step) > 1, let scroll = view.scrollElement(id: ChatListLoomBody.rowScope) {
            print("PRE", key, step, type(of: view.surface), view.element(id: key) != nil, scroll.scrollOffset.y, scroll.maxScrollOffset)
            let direct = view.reveal(id: key, animated: false, flash: false)
            print("AFTERREVEAL", key, direct, view.element(id: key) != nil, scroll.scrollOffset.y)
            let offset = view.contentOffset(of: key, in: scroll)
            print("LOCATED", key, String(describing: offset), view.element(id: key) != nil, scroll.scrollOffset.y)
            view.updateNow()
            print("AFTERFRAME", key, view.element(id: key) != nil, scroll.scrollOffset.y)
        }"""
        source.write_text(landed.replace(anchor,trial))
    if phase in ("direct","realized","offset","located","edge","edge-blind","after-scroll","window"):
        trial = {
          "direct": "        if let step = highlightStep, abs(step) > 1, view.reveal(id: key, animated: false, flash: false) { return }",
          "realized": """        if let step = highlightStep, abs(step) > 1, let list = view.scrollElement(id: ChatListLoomBody.rowScope) {
            _ = view.runtime.realizeRow(withId: key, in: list)
            view.updateNow()
        }""",
          "offset": """        if let step = highlightStep, abs(step) > 1, let list = view.scrollElement(id: ChatListLoomBody.rowScope) {
            _ = view.contentOffset(of: key, in: list)
        }""",
          "located": """        if let step = highlightStep, abs(step) > 1, let list = view.scrollElement(id: ChatListLoomBody.rowScope), let y = view.contentOffset(of: key, in: list) {
            view.scroll(list, toOffset: y - topInset, animated: false)
        }""",
          "edge": """        if let step = highlightStep, abs(step) > 1, view.element(id: key) == nil, let list = view.scrollElement(id: ChatListLoomBody.rowScope) {
            view.scroll(list, toOffset: step > 0 ? list.maxScrollOffset : 0, animated: false)
            view.updateNow()
        }""",
          "edge-blind": """        if let step = highlightStep, abs(step) > 1, let list = view.scrollElement(id: ChatListLoomBody.rowScope) {
            view.scroll(list, toOffset: step > 0 ? list.maxScrollOffset : 0, animated: false)
            view.updateNow()
        }""",
          "after-scroll": """        if let step = highlightStep, abs(step) > 1, view.element(id: key) == nil, let list = view.scrollElement(id: ChatListLoomBody.rowScope), let y = view.contentOffset(of: key, in: list) {
            view.scroll(list, toOffset: y - topInset, animated: false)
            view.updateNow()
        }""",
          "window": anchor
        }[phase]
        source.write_text(landed.replace(anchor,trial))
        t=stable
        if phase=="window":
            t=t.replace("        hi.view.scroll(hi.scroll", "        let parent = TestWindow.hosting(hi.view)\n        defer { parent.close() }\n        hi.view.scroll(hi.scroll")
        test.write_text(t)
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
    (out/(phase+"-tests.txt")).write_text(test.read_text())
    (out/(phase+"-selection.txt")).write_text(source.read_text())
    if phase in ("before","after"): passed[phase+"-status"]=rv.returncode
print("New failures:", sorted(passed["before"] - passed["after"]))
print("Newly passing:", sorted(passed["after"] - passed["before"]))
print("All tests green on:",[name for name, result in passed.items() if isinstance(result, set) and result == names])
PY
