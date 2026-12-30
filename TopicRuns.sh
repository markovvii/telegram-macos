#!/usr/bin/env bash
set -euo pipefail
test "$(uname -s)" = Linux
test "$(git rev-parse HEAD)" = "$SOURCE"
git diff --exit-code HEAD -- packages/ChatModeTypes
git apply --check --index --whitespace=error ../checks/marks.patch
report="$RUNNER_TEMP/package-report"
mkdir -p "$report"
exec > >(tee "$report/summary.log") 2>&1
ulimit -c 0
swift --version
df -h .

if ! CARGO_BUILD_JOBS=4 bash rust/app/build.sh > "$report/bridge.log" 2>&1; then
    tail -40 "$report/bridge.log"
    exit 1
fi

python3 -Bu - "$report" <<'PY'
import json
import os
from pathlib import Path
import re
import shutil
from statistics import median
import subprocess as sp
import sys

out = Path(sys.argv[1])
root = Path.cwd()
checks = root.parent / "checks"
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
command = ["xvfb-run", "-a", "-s", "-screen 0 1280x900x24 -nolisten tcp", "dbus-run-session", "--",
           "swift", "test", "--package-path", "packages/ChatModeTypes", "--manifest-cache", "none",
           "-c", "release", "--jobs", "4", "--disable-swift-testing", "-Xswiftc", "-gnone", "-Xswiftc", "-use-ld=lld",
           "-Xlinker", "-z", "-Xlinker", "nostart-stop-gc", "-Xlinker", "-L" + str(host),
           "-Xlinker", "-rpath", "-Xlinker", str(host.resolve()),
           "-Xlinker", "-rpath", "-Xlinker", str(calls.resolve()),
           "-Xlinker", "-lloom_gpui", "-Xlinker", "-lfreetype", "-Xlinker", "-lfontconfig"]
timing = "PreviewRouteTimingTests.testRealMessages"
failure = "ChatListTextTests.testRemovingMarkersKeepsOneStyleAndMovesRTLText"
kinds = ("plain", "mixed", "topic", "checklist", "add", "reopen", "created", "edited")
suite = root / "packages/ChatModeTypes/Tests/ChatModeTypesTests/MessageTextUtils/PreviewRouteTimingTests.swift"
assert suite.parent.is_dir() and not suite.exists()
applied = []
times = {}

def install(name):
    patch = checks / name
    sp.run(["git", "apply", "--index", "--whitespace=error", patch], check=True)
    applied.append(patch)
    sp.run(["git", "diff", "--cached", "--check"], check=True)

def restore():
    while applied:
        sp.run(["git", "apply", "--index", "--reverse", applied[-1]], check=True)
        applied.pop()
    sp.run(["git", "diff", "--exit-code", "HEAD", "--", "packages/ChatModeTypes"], check=True)

def run(phase, selected=None):
    env["TG_ISOLATED_PROFILE"] = f"typed-topic-{phase}-{os.environ.get('GITHUB_RUN_ID', 'local')}"
    log = out / (phase + ".log")
    filters = ["--filter", selected.replace(".", "/")] if selected else []
    with log.open("wb") as stream:
        result = sp.run(command + filters, env=env, stdout=stream, stderr=sp.STDOUT)
    text = log.read_text(errors="replace")
    matches = re.findall(r"^Test Case '([^']+)' (passed|failed|skipped)", text, re.M)
    cases = dict(matches)
    failed = [case for case, status in matches if status == "failed"]
    print(phase, "exit", result.returncode, "ran", len(matches), "failed", failed[:20])
    if result.returncode:
        print("\n".join(line[:600] for line in text.splitlines() if ": error:" in line or "Signal " in line)[:1800])
        print(text[-520:])
    if phase == "misplaced":
        assert result.returncode == 1 and matches == [(failure, "failed")], "Expected the original range assertion to fail"
        assert "XCTAssertEqual failed" in text and "ChatListTextTests.swift:" in text
        assert re.search(r"Executed 1 test, with [1-9][0-9]* failures? \(0 unexpected\)", text), "Unexpected failure"
        return cases
    assert result.returncode == 0 and not failed and cases.get(timing) == "passed", phase
    if selected:
        assert matches == [(selected, "passed")]
    else:
        assert len(matches) >= 100 and len(cases) == len(matches)
    positions = [line for line in text.splitlines() if line.startswith("TOPIC_POSITION ")]
    assert len(positions) == 1, positions
    if phase == "fixed":
        assert positions == ["TOPIC_POSITION 8 13 6 2 AB 👋 🤡"], positions
    else:
        assert positions[0].startswith("TOPIC_POSITION 8 13 8 2 AB 👋 ~~"), positions
    print(phase, positions[0])
    table = re.findall(r"^TIME_PREVIEW (\w+) (\d+) (\d+) (\d+)$", text, re.M)
    assert len(table) == len(kinds) * 15, f"Missing timing rows for {phase}"
    times[phase] = {}
    for kind in kinds:
        rows = [(int(r), int(ns), int(check)) for name, r, ns, check in table if name == kind]
        assert [r for r, _, _ in rows] == list(range(15)), (phase, kind)
        assert len({v for _, _, v in rows}) == 1 and rows[0][2] > 0
        samples = [ns / 1000 for _, ns, _ in rows]
        assert min(samples) > 0
        times[phase][kind] = dict(median_ns=median(samples), checksum=rows[0][2], samples_ns=samples)
        print(phase, kind, "ns per preview", median(samples), "checksum", rows[0][2])
    return cases

shutil.copyfile(checks / suite.name, suite)
try:
    original = run("original")
    assert original[failure]=="passed"
    install("bold-case.patch")
    run("misplaced", failure)
    install("bold-place.patch")
    sp.run(["git", "apply", "--check", "--reverse", "--index", checks / "marks.patch"], check=True)
    fixed = run("fixed")
    assert fixed.get(failure) == "passed"
    assert {k for k, v in original.items() if v == "passed"} <= {k for k, v in fixed.items() if v == "passed"}
    restore()
    run("restored", timing)
finally:
    restore()
    suite.unlink()

for kind in kinds:
    rows = [times[phase][kind] for phase in ("original", "fixed", "restored")]
    assert len({row["checksum"] for row in rows}) == 1, kind
    a, b, c = [row["median_ns"] for row in rows]
    reference = (a + c) / 2
    print(kind, "delta ns per call vs mean of both originals", round(b - reference, 3),
          "percent", round(100 * (b / reference - 1), 2), "restored vs original percent", round(100 * (c / a - 1), 2))
(out / "timings.json").write_text(json.dumps(times, indent=2))
PY
