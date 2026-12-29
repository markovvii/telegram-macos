#!/usr/bin/env bash
set -euo pipefail
report="$RUNNER_TEMP/package-report"
mkdir -p "$report"
exec > >(tee "$report/summary.log") 2>&1
test "$(uname -s)" = Linux
test "$(git rev-parse HEAD)" = "$SOURCE"
git diff --exit-code -- packages/ChatUI
git apply --check ../checks/batch-tests.patch ../checks/after-layout.patch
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

command = ["swift", "test", "--package-path", "packages/ChatUI", "--manifest-cache", "none",
           "--jobs", "4", "--disable-swift-testing", "-Xswiftc", "-gnone", "-Xswiftc", "-use-ld=lld",
           "-Xlinker", "-z", "-Xlinker", "nostart-stop-gc", "-Xlinker", "-L" + str(host),
           "-Xlinker", "-rpath", "-Xlinker", str(host), "-Xlinker", "-rpath", "-Xlinker", str(calls),
           "-Xlinker", "--as-needed", "-Xlinker", "-lloom_gpui", "-Xlinker", "--no-as-needed", "-Xlinker", "-lfreetype", "-Xlinker", "-lfontconfig",
           ]
print(" ".join(command))
env["TZ"] = "UTC"
normal = ("ChatLoomHistoryListSparseTests", "ChatLoomDrawnStateLifetimeTests",
          "testChatJumpsRightAfterReturningToTheNewest", "testARefusedTextRowShowsTheFallbackUntilItCanBeDrawn",
          "testServiceCardAndContentFallbackRowsRepublishOnWidthResize",
          "testTheTextOfAnEditStaysWhenItsMessageGoes", "testEachForwardIsSentOrStaysWhereItWas")
focus = "testSignalBatchWhen"
def apply(name):
    sp.run(["git", "apply", "--index", "../checks/" + name], check=True)
    sp.run(["git", "diff", "--cached", "--check"], check=True)

def tests(phase,pattern):
    env["TG_ISOLATED_PROFILE"] = f"history-{phase}-{os.environ['GITHUB_RUN_ID']}"
    log = out / (phase + ".log")
    with log.open("wb") as stream:
        rv = sp.run(["xvfb-run", "-a", "-s", "-screen 0 1280x900x24 -nolisten tcp", "dbus-run-session", "--", *command, "--filter", pattern],
                    env=env, stdout=stream, stderr=sp.STDOUT, timeout=6000 if phase=="stock" else 1400)
    lines=log.read_text(errors="replace").splitlines()
    matches = re.findall(r"^Test Case '([^']+)' (passed|failed|skipped)", "\n".join(lines), re.M)
    d=dict(matches)
    print(phase,rv.returncode,len(d),[(name,status) for name,status in d.items() if status != "passed" or focus in name])
    for line in [l for l in lines if "SIGNAL BATCH " in l or ": error:" in l][:20]: print(line[:440])
    if not d:
        print("\n".join(lines[-13:]))
        raise SystemExit("no cases")
    return d,rv.returncode

stock, stock_exit = tests("stock","|".join(normal))
apply("batch-tests.patch")
base, base_exit = tests("reproduce", focus)
apply("after-layout.patch")
sp.run(["git","diff","--cached","--stat"],check=True)
final, final_exit = tests("after", "|".join(normal))
repeats = [tests("again"+str(i), focus) for i in range(3)]
assert stock and any("testSparseMutations" in name for name in stock)
assert all(final.get(name) == "passed" for name,result in stock.items() if result=="passed")
assert len(base)==3 and base_exit!=0 and all(result=="failed" for result in base.values())
assert all(final.get(name)=="passed" for name in base)
assert all(code==0 and set(row)==set(base) for row,code in repeats)
assert final_exit==0 or stock_exit!=0 and {k for k in final if final[k]=="failed"}=={k for k in stock if stock[k]=="failed"}
print("Compared the existing tests, expected pre-fix failures and four post-fix runs")
PY
