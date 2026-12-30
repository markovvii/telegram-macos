#!/usr/bin/env bash
set -euo pipefail
report="$RUNNER_TEMP/package-report"
mkdir -p "$report"
exec > >(tee "$report/summary.log") 2>&1
test "$(uname -s)" = Linux
test "$(git rev-parse HEAD)" = "$SOURCE"
git diff --exit-code -- packages/ChatModeTypes
git apply --check ../checks/test.patch ../checks/topic-case.patch ../checks/topic-words.patch
git apply --check ../checks/all-tests.patch ../checks/todo-source.patch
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
print(" ".join(command))
common = ("testPreviewsKeepTheFullTitleAndUseTheFirstEdit", "testCompletedAndReopenedTasksKeepTheirOrderAndFormatting", "testAddedTaskEntitiesStayOnTheirTaskInUTF16")
def apply(*args):
    sp.run(["git", "apply", "--index", "--whitespace=error", *args], check=True)

apply("../checks/topic-case.patch", "../checks/test.patch")
passed = {}
for phase in ("before", "topics", "tasks", "together"):
    want = common
    if phase == "topics":
        apply("../checks/topic-words.patch")
    if phase == "tasks":
        apply("--reverse", "../checks/topic-words.patch", "../checks/test.patch")
        apply("../checks/all-tests.patch", "../checks/todo-source.patch")
    if phase == "together":
        apply("--exclude=**/Strings+ChatModeTypes.swift", "../checks/topic-words.patch")
        sp.run(["python3", "-B", "tools/l10n", "gen", "ChatModeTypes"], check=True)
        sp.run(["git", "add", "--", "packages/ChatModeTypes/Sources/ChatModeTypes/Strings+ChatModeTypes.swift"], check=True)
    if phase in ("tasks", "together"):
        want += ("testNoTaskEntitiesWhenTheTranslationOmitsTheList",)
    sp.run(["git", "diff", "--cached", "--check"], check=True)
    sp.run(["git", "diff", "--cached", "--stat"], check=True)
    sp.run(["python3","-B","tools/l10n","gen","ChatModeTypes","--check"], check=True)
    env["TG_ISOLATED_PROFILE"] = f"topics-{phase}-{os.environ['GITHUB_RUN_ID']}"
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
    print("Related", [(case, res) for case, res in matches if case.endswith(want) or "ServiceTextTests" in case])
    if rv.returncode:
        for line in [line for line in text.splitlines() if ": error:" in line or "error while loading" in line][:15]:
            print(line[:350])
        print(text[-1300:])
    if not matches:
        raise SystemExit("No tests ran.")
    passed[phase+"-green"] = (rv.returncode == 0 and not failures and all(
        any(name.endswith(test) for name in passed[phase]) for test in want))
for phase in ("before", "topics", "tasks", "together"):
    print(phase, "no longer passing", sorted(passed["before"] - passed[phase]), "newly passing", sorted(passed[phase]-passed["before"]))
    if not passed[phase+"-green"] or not passed["before"] <= passed[phase]:
        raise SystemExit("Review the ChatModeTypes suite logs.")
PY
