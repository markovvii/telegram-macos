"""Always run the requested Swift package. Isolate a process crash without treating it as success."""
import collections
import json
import os
import re
import sys
import packages as p
class checks:
    LARGEST = "QrStudioCardPictureTests.testLargestCodePrintsEveryModule"
    CARD = "QrStudioCardPictureTests.testCardExportPrintsInkAndUsername"
    STORY = "QrStudioExportRendererPictureTests.testStoryCanvas"


SUITE = os.environ["SUITE"]
FLAGS = ["--manifest-cache", "none", "--package-path", str(p.APP / "packages" / SUITE), "-j", "4"]
EVENT = re.compile(r"^Test Case '([^']+)' (started|passed|failed|skipped)\b")


def test_names(lines, state):
    return {".".join(m[1].split(".")[-2:]) for line in lines if (m := EVENT.match(line)) and m[2] == state}


def pattern(cases):
    return "|".join(re.escape(c.replace(".", "/")) + "$" for c in sorted(cases))


def run(env, label, args):
    return p.record(label + "-tests", ["xvfb-run", "-a", "swift", "test", "--skip-build", *FLAGS, *args], env, 25)


def parse(code, lines):
    results, errors = p.test_results(lines)
    failed = {k for k, v in results.items() if v == "failed"}
    if code not in (0, 1) or bool(code) != bool(failed) or any(
            "unexpected signal code" in line or "exited with unexpected" in line or "✘ Test " in line for line in lines):
        sys.exit(f"Unexpected test exit {code}, inspect the retained logs")
    return results, {case: errors.get(case, []) for case in sorted(failed)}


def test(env, mode):
    args = ["--filter", "QrStudio"] if mode == "qr" else []
    interrupted = set()
    while True:
        skip = ["--skip", pattern(interrupted)] if interrupted else []
        label = f"{mode}-resume-{len(interrupted)}" if interrupted else mode
        code, lines = run(env, label, args + skip)
        started = test_names(lines, "started")
        closed = set().union(*(test_names(lines, status) for status in ("passed", "failed", "skipped")))
        unfinished = started - closed
        if not unfinished:
            break
        if unfinished & interrupted:
            sys.exit("A case that already crashed could not be isolated")
        interrupted.update(unfinished)
        p.report(f"- Interrupted during {sorted(unfinished)}. Running the remaining tests in a fresh process.")
        (p.LOG / (mode + "-crashes.json")).write_text(json.dumps(sorted(interrupted)))
    results, errors = parse(code, lines)
    if results.keys() & interrupted:
        sys.exit("Unexpected case in the resumed run")
    for number, name in enumerate(sorted(interrupted), 1):
        try:
            code, lines = run(env, f"{mode}-isolated-{number}", ["--filter", pattern([name])])
            isolated, details = parse(code, lines)
            if set(isolated) != {name}:
                raise SystemExit("Unexpected isolated cases")
            results.update(isolated)
            errors.update(details)
        except SystemExit as exc:
            results[name] = "crashed"
            errors[name] = [str(exc)]
        p.report(f"- Isolated {name}, {results[name]}")
    if SUITE == "SettingsUI" and p.SIDE == "after":
        mandatory = p.required(SUITE, mode) | {checks.LARGEST, checks.CARD, checks.STORY}
        if mode == "qr":
            mandatory = {name for name in mandatory if name.startswith("QrStudio")}
        else:
            mandatory.add("AutoNightModeTests.testTheSunIsFollowedAtThePlaceOfTheComputer")
    else:
        mandatory = p.required(SUITE, mode)
    if SUITE == "QrStudioUI":
        mandatory |= {checks.LARGEST, checks.CARD, "QrStudioSessionTests.testSelectionNumbersCustomAndUnicodeEmojiInOrder"}
    missing = mandatory - results.keys()
    p.report(f"### {SUITE}, {mode}, {dict(collections.Counter(results.values()))}")
    for name in sorted(results):
        if results[name] != "passed" or name.startswith("QrStudio") or name in mandatory:
            p.report(f"- {results[name]} `{name}`")
    data = dict(package=SUITE, side=p.SIDE, mode=mode, cases=results, errors=errors,
                interrupted=sorted(interrupted), missing=sorted(missing))
    output = mode + "-resumed" if interrupted else mode
    (p.LOG / (output + ".json")).write_text(json.dumps(data, sort_keys=True, indent=2))
    if missing or interrupted or any(v != "passed" for v in results.values()):
        sys.exit(f"Failures, skips or interruptions recorded. Missing cases {sorted(missing)}")


if __name__ == "__main__":
    env = p.environment(SUITE)
    mode = sys.argv[1]
    if mode == "build":
        code, _ = p.record("clean-build", ["xvfb-run", "-a", "swift", "build", "--build-tests", *FLAGS], env, 75)
        sys.exit(code)
    elif mode == "bridge" and SUITE == "QrStudioUI":
        log = (p.LOG / "clean-build.log").read_text(errors="replace")
        if "QrStudioModelTests" not in log or "undefined reference to 'loom_" not in log:
            sys.exit("The original error is unrelated to Rust linkage")
        p.report("Only the standalone QR test executable failed at link time. Repeating with libloom_bridge.a.")
        link = ["-Xlinker", "-L" + str(p.APP / "rust/app/build"), "-Xlinker", "-lloom_bridge"]
        code, _ = p.record("bridge-build", ["xvfb-run", "-a", "swift", "build", "--build-tests", *FLAGS, *link], env, 40)
        if code:
            sys.exit(code)
        test(env, mode)
    elif mode in ("qr", "clean"):
        test(env, mode)
    else:
        sys.exit("Unexpected test mode")
