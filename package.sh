#!/usr/bin/env bash
set -euo pipefail
report="$RUNNER_TEMP/package-report"
mkdir -p "$report"
exec > >(tee "$report/summary.log") 2>&1
test "$(uname -s)" = Linux
test "$(git rev-parse HEAD)" = "$SOURCE"
git diff --exit-code -- packages/ChatUI
git apply --check ../checks/test.patch ../checks/source.patch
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

row = "ChatHistoryMediaModeTests.testPrivateReplyRowsAndMenusAgree"
suite = "ChatMessageAccessibilityTests"
selection = "^ChatUITests[.](" + row.replace(".", "/") + "$|" + suite + "/)"
tests = root / "packages/ChatUI/Tests/ChatUITests"
controls = {suite + "." + name for name in re.findall(r"^\s*func (test\w+)\(", (tests / (suite + ".swift")).read_text(), re.M)}
if len(controls) != 4:
    raise SystemExit(f"Unexpected accessibility cases: {controls}")

# Same serial XCTest runner as tools/tgtest, with the Linux linker flags from
# TelegramHost/build.py and explicit GPUI linkage for the standalone package.
command = ["swift", "test", "--package-path", "packages/ChatUI", "--manifest-cache", "none",
           "--jobs", "4", "--disable-swift-testing", "-Xswiftc", "-gnone", "-Xswiftc", "-use-ld=lld",
           "-Xlinker", "-z", "-Xlinker", "nostart-stop-gc", "-Xlinker", "-L" + str(host),
           "-Xlinker", "-lloom_gpui", "-Xlinker", "-lfreetype", "-Xlinker", "-lfontconfig",
           "--filter", selection]
print(" ".join(command))
for phase, patch in (("before", "test.patch"), ("after", "source.patch")):
    sp.run(["git", "apply", "--index", "../checks/" + patch], check=True)
    sp.run(["git", "diff", "--cached", "--check"], check=True)
    sp.run(["git", "diff", "--cached", "--stat"], check=True)
    fixture = tests / "ChatEphemeralMessageRenderingTests.swift"
    [line] = [i for i, text in enumerate(fixture.read_text().splitlines(), 1)
              if "XCTAssertEqual(row.accessibilityCustomActions?.filter" in text and "menuTitle" in text]
    log = out / (phase + ".log")
    print(phase, "running ChatUI")
    with log.open("wb") as stream:
        result = sp.run(command, env=env, stdout=stream, stderr=sp.STDOUT)
    text = log.read_text(errors="replace")
    cases = re.findall(r"^Test Case '(?:ChatUITests[.])?([^']+)' (passed|failed|skipped)", text, re.M)
    errors = [s for s in text.splitlines() if re.search(r"(^|: )error: ", s)]
    print(phase, "exit", result.returncode, "cases", cases)
    for diagnostic in errors[:20]:
        print(diagnostic[:400])
    expected = {name: "passed" for name in controls}
    expected[row] = "failed" if phase == "before" else "passed"
    ok = len(cases) == len(expected) and dict(cases) == expected
    if phase == "before":
        ok = ok and result.returncode == 1 and errors and all(
            re.search(rf"{fixture.name}:{line}(?::\d+)?: error: ", s) and row in s
            and "XCTAssertEqual failed" in s and re.search(r"case \d+", s) for s in errors)
    else:
        ok = ok and result.returncode == 0 and not errors
    if not ok:
        print(text[-2800:])
        raise SystemExit(f"{phase}: missing tests, unexpected diagnostics or wrong exit status")
print("Verified the missing menu action before the change and all five passing tests after it.")
PY
