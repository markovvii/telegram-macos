"""One Linux test pass. Never edit the clean checkout before that pass."""
import collections
import json
import os
from pathlib import Path
import re
import subprocess as sp
import sys

ROOT = Path(os.environ["GITHUB_WORKSPACE"])
APP = ROOT / "app"
LOG = ROOT / "logs"
SIDE = os.environ["SIDE"]
GIFTS = {
    "SettingsWiringTests.testEveryAnswerAboutAGiftIsTold",
    "SettingsWiringTests.testAGiftIsNoLongerAskedForAfterAnotherChoice",
}
GRADIENT = {
    "QrStudioGiftGradientTests.testDiscRunsFromTheInnerToTheOuterColor",
    "QrStudioGiftGradientTests.testExportKeepsTheRadialGradientAtPreviewAndExportScales",
}
DECODER = "LoomAppDataTests.testCommandDecodersAndHelperTypes"
PICKER = "PageWiringTests.testThePickerNumbersItsEmojiInTheirOrder"
PICTURE = "QrStudioCardPictureTests.testCardExportPrintsInkAndUsername"


def report(line):
    print(line)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as out:
        print(line, file=out)


def record(label, command, env, minutes):
    log = LOG / (label + ".log")
    print("Starting", label, flush=True)
    with log.open("wb") as stream:
        completed = sp.run(["timeout", "-k", "15", f"{minutes}m", *command],
                           env=env, cwd=APP, stdout=stream, stderr=sp.STDOUT)
    lines = log.read_text(errors="replace").splitlines()
    print("\n".join(line[:300] for line in lines[-8:]))
    if completed.returncode:
        wanted = [s for s in lines if ": error:" in s or "undefined reference to" in s or "fatal error" in s.lower()]
        print("\n".join(line[:400] for line in dict.fromkeys(wanted[:12])))
    return completed.returncode, lines



def pages():
    package = "QrStudioUI" if SIDE == "before" else "SettingsUI"
    folder = APP / "packages" / package / "Sources" / package / "Loom"
    files = sorted(folder.glob("qr.*.test.loom"), key=lambda f: ("qr.studio." not in f.name, f.name))
    expected = {"qr." + s for s in "studio wave username ink motion ash sweep code card gift".split()}
    if not expected <= {p.name.removesuffix(".test.loom") for p in files}:
        sys.exit("Missing QR page suites")
    report(f"### QR page tests {SIDE}")
    checks, cases, failures = {}, {}, {}
    for path in files:
        name = path.name.removesuffix(".test.loom")
        labels = re.findall(r'^test\s+"([^"]+)"', path.read_text(), re.M)
        code, lines = record(name, ["bash", "tools/loom/loom", "test", name], os.environ, 40 if name == "qr.studio" else 4)
        counts = [match.groups() for line in lines if (match := re.search(r"(\d+) passed, (\d+) failed", line))]
        if len(counts) != 1:
            sys.exit("Missing test summary for " + name)
        passed, failed = map(int, counts[0])
        if not labels or len(set(labels)) != len(labels) or len(labels) != passed + failed:
            sys.exit("Incomplete page coverage for " + name)
        bad = {}
        for line in lines:
            if "no answer given" in line:
                continue
            match = re.search(re.escape(name) + r"\.test\.loom:\d+ (.*)", line)
            if not match:
                continue
            for label in labels:
                if match[1].startswith(label + ":"):
                    bad[label] = match[1][len(label) + 1:].strip()
                    break
        if len(bad) != failed or (code and not failed):
            sys.exit(f"Unaccounted page failures in {name}, status {code}")
        report(f"- {name}, {passed} passed, {failed} failed")
        for label in labels:
            key = name + " / " + label
            cases[key] = "failed" if label in bad else "passed"
            if label in bad:
                failures[key] = bad[label]
                report(f"  - {label} — {bad[label][:400]}")
    for name in ("qr.studio", "qr.export", "qr.card", "qr.code"):
        code, lines = record("check-" + name, ["bash", "tools/loom/loom", "check", str((folder / (name + ".loom")).relative_to(APP))], os.environ, 3)
        checks[name] = code
        report(f"- check {name}, exit {code}")
    (LOG / "pages.json").write_text(json.dumps({"cases": cases, "errors": failures, "checks": checks}, indent=2))
    if failures or any(checks.values()):
        sys.exit("QR page failures recorded for comparison")


def parsers():
    suites = ["SettingsStateTests", "SettingsUIAccountResetTests"]
    if SIDE == "before":
        suites.append("QrStudioModelTests")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("TELEGRAM_", "LOOM_", "CLIENT_"))}
    code, lines = record("parsers", [sys.executable, "-B", "tools/test-linux-parsers", *suites], env, 35)
    result = {}
    for line in lines:
        cells = [s.strip() for s in line.strip("|").split("|")]
        if len(cells) == 5 and cells[0] in suites and cells[2].isdigit():
            result[cells[0]] = {"count": int(cells[2]), "status": cells[-1]}
    (LOG / "parsers.json").write_text(json.dumps(result, indent=2))
    if code or set(result) != set(suites) or any(t["status"] != "passed" or not t["count"] for t in result.values()):
        sys.exit("The official parser suites were not all successful")


def environment(package):
    env = dict(os.environ, LANG="C.UTF-8", TELEGRAM_RUST_STANDALONE="1")
    if package == "LoomTelegramAPI":
        if not (APP / "rust/app/build/libloom_bridge.a").is_file():
            sp.run(["bash", "rust/app/build.sh"], cwd=APP, env=env, check=True)
        return env
    engine = Path(os.environ["RUNNER_TEMP"]) / "engine"
    native = ROOT / "native"
    host = APP / "packages/TelegramHost"
    sys.path.insert(0, str(host))
    os.chdir(host)
    import build
    env.update(build.variables(engine, native, native))
    env["LD_LIBRARY_PATH"] = os.pathsep.join([str(native), env["CLIENT_CALLS_LIBRARY"]])
    for library in (native / "libloom_gpui.so", native / "libclient_native.a", APP / "rust/app/build/libloom_bridge.a"):
        if not library.is_file():
            sys.exit(f"Missing {library.name}")
    return env


def test_results(lines):
    started = []
    results = {}
    errors = collections.defaultdict(list)
    for line in lines:
        match = re.match(r"^Test Case '([^']+)' (started|passed|failed|skipped)\b", line)
        if match:
            name, status = match.groups()
            name = ".".join(name.split(".")[-2:])
            if status == "started":
                started.append(name)
            else:
                if name in results:
                    sys.exit("Duplicate result " + name)
                results[name] = status
        if ".swift:" in line and ": error: " in line:
            error = line.split(": error: ", 1)[1]
            name = ".".join(error.split(" : ", 1)[0].split(".")[-2:])
            errors[name].append(error)
    if not results or collections.Counter(started) != collections.Counter(results.keys()):
        sys.exit("Missing, duplicated or incomplete XCTest output")
    return results, errors


def required(package, mode):
    if package == "AppWiring":
        names = set(GIFTS)
        if mode != "wiring":
            names.add("StoriesWiringTests.testTheMenuOfAViewerFollowsContactsAndBlocks")
            if SIDE == "after":
                names.add(PICKER)
        return names
    if package == "SettingsUI":
        names = {"KeyboardShortcutsCatalogTests.testEveryEditableActionHasAHandlerInTheApp"}
        if SIDE == "after":
            names |= GRADIENT | {PICTURE, "QrStudioRulesTests.testFrameStepKeepsThirtyFramesPerSecond",
                                 "QrStudioRulesTests.testPackFindsTheExactToneBeforeTheBareEmoji",
                                 "QrStudioRulesTests.testNormalizedEmojiStripsVariationAndOptionalSkinTone"}
        return names
    if package == "QrStudioUI":
        return GRADIENT | {PICTURE, "QrStudioSessionTests.testPaletteKeys", "QrStudioExportLayoutTests.testStoryCanvas"}
    return {DECODER}


def run(mode):
    package = "LoomTelegramAPI" if mode == "api" else os.environ["SUITE"]
    env = environment(package)
    flags = ["--manifest-cache", "none", "--package-path", str(APP / "packages" / package), "-j", "4"]
    selected = []
    if mode == "bridge":
        if package != "QrStudioUI" or not (LOG / "bridge.retry").exists():
            sys.exit("No matching model link failure")
        flags += ["-Xlinker", "-L" + str(APP / "rust/app/build"), "-Xlinker", "-lloom_bridge"]
        report("Diagnostic link with the already built libloom_bridge.a. All QR model tests remain enabled.")
    if mode == "wiring":
        if package != "AppWiring" or not (LOG / "wiring.retry").exists():
            sys.exit("No matching wiring failure")
        sp.run(["git", "apply", "--whitespace=error", str(ROOT / "checks/wiring-fixture.patch")], cwd=APP, check=True)
        (LOG / "wiring.patch").write_bytes(sp.check_output(["git", "diff", "--", "packages/AppWiring/Tests"], cwd=APP))
        selected = ["--filter", "SettingsWiringTests"]
        report("Diagnostic run of SettingsWiringTests with corrected test doubles. The clean run is recorded separately.")
    code, build = record(mode + "-build", ["xvfb-run", "-a", "swift", "build", "--build-tests", *flags], env, 75)
    if code:
        if mode == "clean" and package == "QrStudioUI" and any(
                "QrStudioModelTests" in line and "undefined reference to 'loom_" in line for line in build):
            (LOG / "bridge.retry").write_text("QrStudioModelTests lacks the Rust bridge at link time")
        sys.exit(f"{package} {mode} build failed with {code}")
    code, lines = record(mode + "-tests", ["xvfb-run", "-a", "swift", "test", "--skip-build", *flags, *selected], env, 25)
    results, errors = test_results(lines)
    failed = {k for k, v in results.items() if v == "failed"}
    missing = required(package, mode) - results.keys()
    skipped = {k for k, v in results.items() if v == "skipped" and (k in required(package, mode) or k.startswith("QrStudio"))}
    if missing or skipped:
        sys.exit(f"Missing {sorted(missing)}, skipped {sorted(skipped)}")
    if code not in (0, 1) or bool(code) != bool(failed) or any(
            "unexpected signal code" in line or "exited with unexpected" in line or "✘ Test " in line for line in lines):
        sys.exit(f"{package} unexpected test exit {code}")
    report(f"### {package} {SIDE}, {mode}")
    report(str(dict(collections.Counter(results.values()))))
    for case in sorted(results):
        if results[case] != "passed" or case in required(package, mode):
            report(f"- {results[case]} `{case}`")
    data = {"package": package, "side": SIDE, "mode": mode, "cases": results,
            "errors": {case: errors.get(case, []) for case in sorted(failed)}}
    (LOG / (mode + ".json")).write_text(json.dumps(data, indent=2, sort_keys=True))
    if mode == "clean" and package == "AppWiring" and failed & GIFTS:
        (LOG / "wiring.retry").write_text("\n".join(sorted(failed & GIFTS)))
    if failed:
        sys.exit(f"{len(failed)} XCTest failures, see the paired comparison")


if __name__ == "__main__":
    action = sys.argv[1]
    if action == "pages":
        pages()
    elif action == "parsers":
        parsers()
    else:
        run(action)
