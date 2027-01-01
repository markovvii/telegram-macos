"""Mac-only test comparison. Record a separate tree for the low gift panel."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess as sp
import sys
import tempfile

ROOT = Path.cwd()
LOGS = ROOT.parent / "logs"
PAGES = ("qr.username", "qr.studio")
OUTPUT = ROOT / "packages/LoomTelegram/.build/devtools"


def report(line):
    print(line)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as summary:
        print(line, file=summary)


def git(*args):
    return sp.check_output(["git", *args], text=True).strip()


def invoke(folder, name, args, allow_build):
    env = os.environ.copy()
    if not allow_build:
        env["LOOM_CLI_NO_BUILD"] = "1"
    print("Running", *args)
    with (folder / (name + ".stderr")).open("wb") as error:
        call = sp.run(["bash", "tools/loom/loom", *args, "--json"], env=env, stdout=sp.PIPE, stderr=error)
    (folder / (name + ".json")).write_bytes(call.stdout)
    diagnostics = (folder / (name + ".stderr")).read_text(errors="replace")
    if diagnostics:
        print(diagnostics[-3400:])
    if "7×16 pt" in diagnostics:
        raise RuntimeError("The host fell back to fixed text measurements")
    try:
        data = json.loads(call.stdout)
    except ValueError:
        print(call.stdout[-1200:].decode(errors="replace"))
        raise
    if data.get("error"):
        raise RuntimeError(data["error"])
    if call.returncode not in (0, 1) or data["ok"] != (call.returncode == 0):
        raise RuntimeError("The page runner exited unexpectedly")
    return data


def parsed(data, names):
    actual = {case["name"]: case.get("error") for case in data["tests"]}
    bad = sum(value is not None for value in actual.values())
    if (len(data["tests"]) != len(names) or len(actual) != len(names) or set(actual) != set(names)
            or data["passed"] + data["failed"] != len(names) or data["failed"] != bad or data["ok"] != (bad == 0)):
        raise ValueError("Incomplete or inconsistent test report")
    return actual


def capture(folder, source):
    def panel(height):
        return dict(screenHeight=height, panelIsDark=False, palettes=[], profilePalettes=[], gifts=[])
    initial = dict(revealed=True, editable=True, price=50, address="telegram", giftsLoaded=True, data=panel(740))
    tall = [{"set": initial}, {"tap": "tab-gift"}, {"advance": 600}]
    low = tall + [{"set": {"data": panel(560)}}, {"advance": 600}]
    plays = {"tall": tall, "low": low, "scrolled": low + [{"scroll": 400}]}
    with tempfile.TemporaryDirectory(dir=os.environ["RUNNER_TEMP"]) as scratch:
        # Keep the original .loom files and imported modules intact. Only the copy of the JSON mock changes.
        page = Path(scratch) / "qr.studio.loom"
        for original in source.glob("qr.*.loom"):
            shutil.copyfile(original, page.parent / original.name)
        mock = json.loads((source / "qr.studio.mock.json").read_text())
        for label, actions in plays.items():
            mock.setdefault("scenarios", {})[label] = {"actions": actions}
        page.with_suffix(".mock.json").write_text(json.dumps(mock))
        for label in plays:
            data = invoke(folder, "tree-" + label, ["tree", str(page), "--scenario", label, "--tokens", "64000"], False)
            rows = {r["id"]: r for r in data["elements"] if r.get("id") in ("sheet", "gifts-empty", "browse-gifts")}
            sheet, viewport, button = (rows[name]["frame"] for name in ("sheet", "gifts-empty", "browse-gifts"))
            bottom = button[1] + button[3]
            report(f"- {label}, sheet {sheet}, gifts-empty {viewport}, button {button}, visible {rows['browse-gifts']['visible']}, "
                   f"bottom clearance {min(sheet[1] + sheet[3], viewport[1] + viewport[3]) - bottom} pt")


def suites(side):
    package = "QrStudioUI" if side == "before" else "SettingsUI"
    source = ROOT / "packages" / package / "Sources" / package / "Loom"
    folder = LOGS / side
    folder.mkdir(exist_ok=True)
    revision = os.environ["BASE" if side == "before" else "CHANGE"]
    if sys.platform != "darwin" or git("rev-parse", "HEAD") != revision or git("-C", "packages/Loom", "rev-parse", "HEAD") != os.environ["LOOM"]:
        sys.exit("Unexpected platform or revision")
    git("diff", "--exit-code", "HEAD")
    (folder / "revision").write_text(revision)
    report(f"### {package} on macOS, {revision[:10]}")
    failed = []
    for page in PAGES:
        names = re.findall(r'^test\s+"([^"]+)"', (source / (page + ".test.loom")).read_text(), re.M)
        count = 2 if page == "qr.username" else (27 if side == "before" else 32)
        if len(names) != count:
            sys.exit("Unexpected suite size for " + page)
        try:
            data = invoke(folder, page, ["test", page], True)
            cases = parsed(data, names)
        except (ValueError, KeyError, RuntimeError) as error:
            report(f"- {page} did not produce a valid report — {error}")
            failed.append(page)
            continue
        report(f"- {page}, {data['passed']} passed, {data['failed']} failed")
        for label, error in cases.items():
            if error is not None:
                report(f"  - {label} — {error}")
                failed.append(label)
    desktop_key = (OUTPUT / "desktop.key").read_text()
    desktop = Path(json.loads(desktop_key)[2])
    if desktop.name != "loom-tools" or not os.access(desktop, os.X_OK):
        sys.exit("Missing native desktop binary")
    (folder / "desktop.key").write_text(desktop_key)
    report(f"- Native loom-tools SHA256 `{hashlib.sha256(desktop.read_bytes()).hexdigest()}`")
    git("diff", "--exit-code", "HEAD")
    report("#### Additional tree measurements with integer frames")
    try:
        capture(folder, source)
    except (ValueError, KeyError, RuntimeError, OSError) as error:
        report(f"- Supplemental geometry unavailable — {error}")
    git("diff", "--exit-code", "HEAD")
    if failed:
        sys.exit(f"{len(failed)} failures in the original Mac page tests")


def compare():
    report("### Comparison of the Mac page tests")
    issues = []
    for side in ("before", "after"):
        expected = os.environ["BASE" if side == "before" else "CHANGE"]
        if (LOGS / side / "revision").read_text() != expected or not (LOGS / side / "desktop.key").is_file():
            sys.exit(f"Missing native result on {side}")
    for page in PAGES:
        def read(side):
            data = json.loads((LOGS / side / (page + ".json")).read_text())
            return parsed(data, [item["name"] for item in data["tests"]])
        before, after = read("before"), read("after")
        for name in sorted(before.keys() | after.keys()):
            old, new = before.get(name, "absent"), after.get(name, "absent")
            if old is None and new is None:
                continue
            if name not in after or (new is not None and old != new):
                issues.append(name)
            report(f"- {page}, {name} — {old or 'passed'} → {new or 'passed'}")
    if issues:
        sys.exit("Missing or newly failing cases in the candidate")
    report("No new failures or missing cases in the compared Mac reports. See each original step for its status.")


if __name__ == "__main__":
    if sys.argv[1] == "compare":
        compare()
    elif sys.argv[1] in ("before", "after"):
        suites(sys.argv[1])
    else:
        sys.exit("Expected before, after or compare")
