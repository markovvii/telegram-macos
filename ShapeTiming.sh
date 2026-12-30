#!/usr/bin/env bash
set -euo pipefail
test "$(uname -s)" = Linux
test "$GITHUB_ACTIONS" = true
test "$(git rev-parse --show-toplevel)" = "$PWD"
test "$(git rev-parse HEAD)" = "$SOURCE"
git diff --exit-code HEAD -- packages/ChatListUI
test -d "$RUNNER_TEMP/engine"
checks=$(cd "$(dirname "$0")" && pwd)
report="$RUNNER_TEMP/package-report"
mkdir -p "$report"
exec > >(tee "$report/summary.log") 2>&1
swift --version
df -h .
if ! CARGO_BUILD_JOBS=4 bash rust/app/build.sh > "$report/bridge.log" 2>&1; then
    tail -40 "$report/bridge.log"
    exit 1
fi

python3 -Bu - "$checks" "$report" <<'PY'
import json
import os
from pathlib import Path
import re
from statistics import median
import subprocess as sp
import sys

checks, out = map(Path, sys.argv[1:])
root = Path.cwd()
sys.path.insert(0, str(root / "packages/TelegramHost"))
import build

engine = out.parent / "engine"
env = os.environ | build.variables(engine)
host, calls = (Path(env[key]) for key in ("LOOM_HOST_LIBRARY", "CLIENT_CALLS_LIBRARY"))
for path in [host / "libloom_gpui.so", calls / "libcall_engine.so", calls / "libopus.a",
             engine / "native/target/release/libclient_native.a", root / "rust/app/build/libloom_bridge.a"]:
    if not path.is_file() or not path.stat().st_size:
        raise SystemExit(f"Missing library: {path}")
env["LD_LIBRARY_PATH"] = os.pathsep.join(filter(None, [str(host), str(calls), env.get("LD_LIBRARY_PATH")]))
package = Path("packages/ChatListUI")
suite = package / "Tests/ChatListUITests/RowTiming.swift"
patch = checks / "shape-spoken.patch"
paths = {line.split("\t")[-1] for line in sp.check_output(["git", "apply", "--numstat", patch], text=True).splitlines()}
assert paths == {str(package / "Sources/ChatListUI/ChatListRowRecords.swift"),
                 str(package / "Tests/ChatListUITests/ChatListLoomRowsTests.swift")}, paths
apply = ["git", "apply", "--whitespace=error"]
sp.run([*apply, "--check", patch], check=True)
command = ["xvfb-run", "-a", "-s", "-screen 0 1280x900x24 -nolisten tcp", "dbus-run-session", "--",
           "swift", "test", "--package-path", str(package), "--manifest-cache", "none", "-c", "release",
           "--jobs", "4", "--disable-swift-testing", "-Xswiftc", "-gnone", "-Xswiftc", "-use-ld=lld",
           "-Xlinker", "-z", "-Xlinker", "nostart-stop-gc", "-Xlinker", "-L" + str(host),
           "-Xlinker", "-rpath", "-Xlinker", str(host.resolve()),
           "-Xlinker", "-rpath", "-Xlinker", str(calls.resolve()),
           "-Xlinker", "-lloom_gpui", "-Xlinker", "-lfreetype", "-Xlinker", "-lfontconfig",
           "--filter", "RowTimingTests/testSpokenRows"]
print(" ".join(command))
kinds = ("plain", "unicode", "mixed", "icons")
phases = ("original", "patched", "restored")
results = {}
suites = {}

def run(phase):
    log = out / (phase + ".log")
    env["TG_ISOLATED_PROFILE"] = f"row-timing-{phase}-{os.environ['GITHUB_RUN_ID']}"
    env["ROW_VERSION"] = phase
    with log.open("wb") as stream:
        rv = sp.run(command, env=env, stdout=stream, stderr=sp.STDOUT)
    text = log.read_text(errors="replace")
    if rv.returncode:
        print("\n".join(line[:260] for line in text.splitlines() if ": error:" in line)[:2500], text[-1300:])
        raise SystemExit(rv.returncode)
    checksums = re.findall(r"^ROW_CHECK (\w+) (\d+) (\d+)$", text, re.M)
    times = re.findall(r"^ROW_TIME (\w+) (\d+) (\d+) (\d+) (\d+) (\d+)$", text, re.M)
    assert len(checksums) == 4 and len(times) == 80, text[-1200:]
    result = {}
    for kind in kinds:
        [(count, checksum)] = [(int(n), int(s)) for k, n, s in checksums if k == kind]
        rows = [list(map(int, row)) for k, *row in times if k == kind]
        assert count == 32 and checksum > 0 and [r[0] for r in rows] == list(range(20))
        assert all(n == count * 8 and s == checksum * 8 and w > 0 and c > 0 for _, n, w, c, s in rows)
        measurements = {"bytes_per_set": checksum}
        for column, metric in [(2, "wall_ns"), (3, "thread_cpu_ns")]:
            series = sorted(r[column] / r[1] for r in rows)
            measurements[metric] = {"median": median(series), "p95": series[18]}
            print(phase, kind, metric, "per row median/p95", round(median(series), 1), round(series[18], 1))
        result[kind] = measurements
    if phase in ("original","patched"):
        whole = out / (phase + "-full.log")
        with whole.open("wb") as stream:
            full = sp.run([*command[:-2], "--skip-build"], env=env, stdout=stream, stderr=sp.STDOUT)
        output = whole.read_text(errors="replace")
        cases = dict(re.findall(r"^Test Case '([^']+)' (passed|failed|skipped)", output, re.M))
        failures = sorted(name for name, result in cases.items() if result=="failed")
        print(phase, "full suite", full.returncode, "count", len(cases), "failures", failures[:18])
        suites[phase] = dict(exit=full.returncode, cases=cases, failed=failures)
    return result

with suite.open("xb") as target:
    target.write((checks / "RowTiming.swift").read_bytes())
try:
    results["original"] = run("original")
    sp.run([*apply, patch], check=True)
    try:
        results["patched"] = run("patched")
    finally:
        sp.run([*apply, "--reverse", patch], check=True)
    sp.run(["git", "diff", "--exit-code", "HEAD", "--", package], check=True)
    results["restored"] = run("restored")
finally:
    suite.unlink()

deltas = {}
for kind in kinds:
    a, b, c = (results[phase][kind] for phase in phases)
    assert a["bytes_per_set"] == c["bytes_per_set"]
    icons = {"plain": 0, "unicode": 0, "mixed": 2, "icons": 32}[kind]
    assert a["bytes_per_set"] - b["bytes_per_set"] == icons * (23 - 3), kind
    deltas[kind] = {}
    for metric in ("wall_ns", "thread_cpu_ns"):
        start, new, end = (record[metric]["median"] for record in (a, b, c))
        baseline = (start + end) / 2
        delta = {"ns_per_row": new - baseline, "percent": 100 * (new / baseline - 1),
                 "baseline_drift_percent": 100 * (end / start - 1)}
        print(kind, metric, {key: round(value, 2) for key, value in delta.items()})
        deltas[kind][metric] = delta
(out / "timings.json").write_text(json.dumps({"per_row": results, "changes": deltas}, indent=2) + "\n")
(out / "suites.json").write_text(json.dumps(suites, indent=2) + "\n")
base, current = [suites[phase] for phase in ("original", "patched")]
for stats in (base,current):
    assert len(stats["cases"]) >= 141, len(stats["cases"])
    for test in ("testDirectPreviewDraftCaptionAndUnicodeSeparators", "testSpokenRows"):
        assert any(name.endswith(test) and state=="passed" for name,state in stats["cases"].items())
assert set(base["cases"]) == set(current["cases"])
lost = [name for name,state in base["cases"].items() if state=="passed" and current["cases"][name]!="passed"]
assert not lost, lost
if base["exit"] or current["exit"]:
    raise SystemExit("Full suite has failures. Compare both reports.")
PY
