#!/usr/bin/env bash
set -euo pipefail
report="$RUNNER_TEMP/package-report"
mkdir -p "$report"
exec > >(tee "$report/summary.log") 2>&1
test "$(uname -s)" = Linux
test "$(git rev-parse HEAD)" = "$SOURCE"
git diff --exit-code -- packages/ChatUI
git apply --check ../checks/rowtest.patch ../checks/rowprod.patch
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
want = ("testPrivateReplyRowsAndMenusAgree", "testMusicAndRoundVideosShowTheirInlineKeyboard",
        "testMusicAndFileAlbumsKeepCaptionsRepliesAndHitTesting")
env["TZ"] = "UTC"
passed = {}
ok = {}
failed = {}
focus = "testPrivateReplyRowsAndMenusAgree"
fixture = root / "packages/ChatUI/Tests/ChatUITests/ChatEphemeralMessageRenderingTests.swift"
def apply(file):
    sp.run(["git", "apply", "--index", "../checks/" + file], check=True)
    sp.run(["git", "diff", "--cached", "--check"], check=True)

for phase in ("before", "missing", "after", "labels"):
    if phase == "missing":
        apply("rowtest.patch")
    if phase == "after":
        apply("rowprod.patch")
        sp.run(["git", "diff", "--cached", "--stat"], check=True)
    if phase == "labels":
        native = root / "packages/ChatUI/Sources/ChatUI/Compact/ChatLoomDrawnRowNative.swift"
        body = native.read_text()
        assert body.count("private func linkActions(")==1
        native.write_text(body.replace("private func linkActions(","func linkActions("))
        marker="        let draft = message(Namespaces.Message.Local"
        assert fixture.read_text().count(marker)==1
        fixture.write_text(fixture.read_text().replace(marker, "        " + (root.parent/"checks/Labels.swift").read_text() + "\n" + marker))
    env["TG_ISOLATED_PROFILE"] = f"text-suite-{phase}-{os.environ['GITHUB_RUN_ID']}"
    log = out / (phase + ".log")
    flags = ["--filter", focus] if phase in ("missing","labels") else ["--filter", "|".join(want + ("ChatMessageAccessibilityTests", "testEachForwardIsSentOrStaysWhenTheChatIsLeftDuringTheSend", "testLeavingAChatThatIsStillOpeningKeepsWhatItStored"))]
    with log.open("wb") as stream:
        rv = sp.run(["xvfb-run", "-a", "-s", "-screen 0 1280x900x24 -nolisten tcp", "dbus-run-session", "--", *command, *flags],
                    env=env, stdout=stream, stderr=sp.STDOUT, timeout=6000 if phase=="before" else 1200)
    text = log.read_text(errors="replace")
    matches = re.findall(r"^Test Case '([^']+)' (passed|failed|skipped)", text, re.M)
    cases = dict(matches)
    passed[phase] = {case for case in cases if cases[case] == "passed"}
    failed[phase] = [name for name, result in matches if result == "failed"]
    print(phase, rv.returncode, "cases", len(matches), "passed", len(passed[phase]), "failures", failed[phase][:25])
    print("Related", [(case, res) for case, res in matches if case.endswith(want) or "ChatMessageAccessibilityTests" in case])
    errors = [line for line in text.splitlines() if ": error:" in line]
    if rv.returncode:
        for line in errors[:15]:
            print(line[:350])
        print(text[-1300:])
    if not matches:
        for tool in (root / "packages/ChatUI/.build").glob("out/Products/**/*"):
            if tool.name not in ("loom-plans","loomc-telegram") or not tool.is_file(): continue
            print(tool.name)
            sp.run(["readelf","-d",str(tool)],check=False)
            sp.run(["ldd",str(tool)],check=False)
        raise SystemExit("No tests ran.")
    if phase in ("before","after"):
        for i in range(3):
            again = out / (f"{phase}-repeat-{i}.log")
            env["TG_ISOLATED_PROFILE"] += f"-repeat-{i}"
            with again.open("wb") as stream:
                ret = sp.run(["xvfb-run", "-a", "-s", "-screen 0 1280x900x24 -nolisten tcp", "dbus-run-session", "--", *command, "--skip-build", "--filter", "testEachForwardIsSentOrStaysWhenTheChatIsLeftDuringTheSend"], env=env, stdout=stream, stderr=sp.STDOUT,timeout=420)
            rpt=again.read_text(errors="replace")
            print(phase, "Forward test repeat",i,ret.returncode, [s[-160:] for s in rpt.splitlines() if "Executed 1 test" in s or ": error: " in s][:3])
            assert "Executed 1 test" in rpt
    if phase == "labels":
        print("\n".join(l for l in text.splitlines() if "LINK-CHECK" in l))
        ok[phase]=(rv.returncode==0 and len(matches)==1 and len(passed[phase])==1 and text.count("LINK-CHECK")==2)
    elif phase == "missing":
        sites = [i for i,line in enumerate(fixture.read_text().splitlines(),1)
                 if "XCTAssertEqual" in line and "accessibilityCustomActions?.map" in line]
        hits = [int(m[1]) for line in errors if (m:=re.search(rf"{fixture.name}:(\d+)(?::\d+)?: error: ",line)) and "XCTAssertEqual failed" in line]
        ok[phase] = rv.returncode == 1 and len(failed[phase]) == 1 and failed[phase][0].endswith(focus) and len(hits) == len(errors) and set(hits) == set(sites) and len(sites)==2
    else:
        assert re.search(r"Executed \d+ tests?, with \d+ failures?", text) and "Test Suite 'Selected tests'" in text
        if failed[phase]:print("::warning::Stock and patched test failures will be compared, see above for original output.")
        ok[phase] = (rv.returncode == int(bool(failed[phase])) and all(
            any(name.endswith(test) for name in passed[phase]) for test in want))
    print(phase, "expected result", ok[phase])
print("Passed only before", sorted(passed["before"] - passed["after"]))
print("Passed only after", sorted(passed["after"] - passed["before"]))
if not all(ok.values()) or not passed["before"] <= passed["after"] or not set(failed["after"]) <= set(failed["before"]):
    raise SystemExit("Review the three ChatUI logs.")
PY
