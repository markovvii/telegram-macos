"""CI runner for a final SettingsUI package and optional focused checks."""
import json
import os
from pathlib import Path
import re
import subprocess as sp
import sys
import packages as p

SUBJECT = os.environ["SUITE"]
SETTINGS = p.APP / "packages/SettingsUI"
QR = SETTINGS / "Tests/SettingsUIAccountResetTests/QrStudio"
LARGE = p.LOG / "matrix-test"
OLD = "QrStudioUI"
NEWS = "LoomAppDataTests.testNewsFeedReadsActionsAndJoinWrite"
SELECTED = {
    "AppWiring": p.GIFTS | {p.PICKER, "StoriesWiringTests.testTheMenuOfAViewerFollowsContactsAndBlocks"},
    "LoomTelegramAPI": {p.DECODER, NEWS},
}
PAGES = ("qr.studio", "qr.username", "qr.code", "qr.gift")


def record(name, value):
    (p.LOG / name).write_text(json.dumps(value, indent=2, sort_keys=True))


def matrix_sources():
    matches = {}
    for file in sorted(QR.rglob("*.swift")):
        source = file.read_text()
        items = list(re.finditer(r"(?m)^[ \t]*(?:(?:final |public |private )?(?:class|extension)\s+(\w+)|func\s+(test\w+)\s*\()", source))
        owner = None
        for index, match in enumerate(items):
            if match[1]:
                owner = match[1]
                continue
            end = items[index + 1].start() if index + 1 < len(items) else len(source)
            if owner and re.search(r"\b177\b", source[match.start():end]):
                matches[owner + "." + match[2]] = str(file.relative_to(p.APP))
    return matches


def source_check():
    p.LOG.mkdir(exist_ok=True)
    head = sp.check_output(["git", "rev-parse", "HEAD"], cwd=p.APP, text=True).strip()
    if head != os.environ["SOURCE"]:
        sys.exit("Wrong checkout")
    search = sp.run(["git", "grep", "-l", "-F", "-e", OLD, "HEAD", "--"], cwd=p.APP, stdout=sp.PIPE)
    paths = sp.check_output(["git", "ls-tree", "-r", "--name-only", "-z", "HEAD"], cwd=p.APP).split(b"\0")
    old_paths = sorted(path.decode(errors="replace") for path in paths if OLD.encode() in path)
    stale_files = search.stdout.decode(errors="replace").splitlines()
    tests = matrix_sources()
    record("source.json", dict(sha=head, grep=search.returncode, files=stale_files, paths=old_paths, tests=tests))
    if search.returncode != 1 or old_paths or stale_files:
        sys.exit(f"Check failed for {OLD}, git grep exit {search.returncode}, files {stale_files}, paths {old_paths}")
    for folder in (QR, SETTINGS / "Sources/SettingsUI/QrStudio"):
        if not any(folder.glob("*.swift")):
            sys.exit("Missing relocated sources in " + str(folder))
    p.report(f"### {SUBJECT} on {head[:10]}")
    p.report(f"- No {OLD} references or paths in the full tracked tree. git grep returned 1.")
    if SUBJECT != "SettingsUI":
        return
    selected = os.environ["MATRIX_TEST"]
    if selected == "auto" and len(tests) == 1:
        selected = next(iter(tests))
    if selected not in tests:
        sys.exit(f"A real XCTest containing 177 is required. Found {tests}. Select the case with --matrix-test if needed.")
    LARGE.write_text(selected)
    p.report(f"- Required 177 × 177 case `{selected}` in `{tests[selected]}`")


def test_settings():
    required = LARGE.read_text()
    try:
        # Keep the whole package. Isolating a Swift test still requires the same build.
        p.run("clean")
    finally:
        data = p.LOG / "clean.json"
        if data.is_file():
            cases = json.loads(data.read_text())["cases"]
            for case in sorted(cases):
                if case.startswith("QrStudio") or case == required:
                    p.report(f"- {cases[case]} `{case}`")
            if cases.get(required) != "passed":
                sys.exit("The 177 × 177 rendering test did not pass")
            p.report(f"- Verified 177 × 177 `{required}`")


def test_selected():
    env = p.environment(SUBJECT)
    flags = ["--manifest-cache", "none", "--package-path", str(p.APP / "packages" / SUBJECT), "-j", "4"]
    selected = SELECTED[SUBJECT]
    code, _ = p.record("selected-build", ["xvfb-run", "-a", "swift", "build", "--build-tests", *flags], env, 80)
    if code:
        sys.exit(f"Selected tests failed to build, exit {code}")
    expression = "|".join(re.escape(name.replace(".", "/")) + "$" for name in sorted(selected))
    code, lines = p.record("selected-tests", ["xvfb-run", "-a", "swift", "test", "--skip-build", *flags, "--filter", expression], env, 12)
    cases, messages = p.test_results(lines)
    failed = {name for name, result in cases.items() if result == "failed"}
    if (set(cases) != selected or code not in (0, 1) or bool(code) != bool(failed)
            or any("unexpected signal code" in line or "exited with unexpected" in line for line in lines)):
        sys.exit(f"Unexpected subset or exit {code}, expected {sorted(selected)}, got {cases}")
    record("selected.json", dict(cases=cases, errors={key: messages.get(key, []) for key in failed}))
    for name in sorted(cases):
        p.report(f"- {cases[name]} `{name}`")
    if SUBJECT == "AppWiring" and failed & p.GIFTS:
        (p.LOG / "wiring.retry").write_text("\n".join(sorted(failed & p.GIFTS)))
    if any(status != "passed" for status in cases.values()):
        sys.exit("Unsuccessful selected cases")


def pages():
    all_cases, errors = {}, {}
    folder = SETTINGS / "Sources/SettingsUI/Loom"
    env = dict(os.environ, LOOM_HOST_AVX2="0", LOOM_SWIFT_FLAGS="-j 4", CARGO_PROFILE_RELEASE_LTO="false")
    for name in PAGES:
        names = re.findall(r'^test\s+"([^"]+)"', (folder / (name + ".test.loom")).read_text(), re.M)
        code, lines = p.record(name, ["bash", "tools/loom/loom", "test", name, "--json"], env, 40 if name == PAGES[0] else 5)
        reports = [json.loads(line) for line in lines if line.startswith("{") and '"tests":' in line]
        if len(reports) != 1:
            sys.exit("Missing page report for " + name)
        data = reports[0]
        cases = {test["name"]: test.get("error") for test in data["tests"]}
        failed = sum(message is not None for message in cases.values())
        if (not names or set(names) != set(cases) or len(names) != len(cases) or len(cases) != len(data["tests"])
                or data["passed"] + data["failed"] != len(names) or data["failed"] != failed or code != int(bool(failed))):
            sys.exit(f"Incomplete or inconsistent report for {name}")
        p.report(f"- {name}, {len(names)-failed} passed, {failed} failed")
        for label, message in cases.items():
            key = name + " / " + label
            all_cases[key] = "failed" if message is not None else "passed"
            if message is not None:
                errors[key] = message
                p.report(f"  - {label} — {message}")
    record("pages.json", dict(cases=all_cases, errors=errors))
    if errors:
        sys.exit("Page failures recorded for comparison")


if __name__ == "__main__":
    if sys.argv[1] == "source":
        source_check()
    elif sys.argv[1] != "run":
        sys.exit("Expected source or run")
    elif SUBJECT == "SettingsUI":
        test_settings()
    elif SUBJECT == "pages":
        pages()
    elif SUBJECT == "parsers":
        p.parsers()
    elif SUBJECT in SELECTED:
        test_selected()
    else:
        sys.exit("Unknown test selection")
