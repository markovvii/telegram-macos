"""Run from the pinned, disposable app checkout in settings-documents.yml."""
from pathlib import Path
import json
import os
import re
import subprocess
import sys
import textwrap
import traceback

CHECKS = Path(__file__).resolve().parent
TEMP = Path(os.environ["RUNNER_TEMP"])
OUT = TEMP / "driver"
STRINGS = Path("Telegram-Mac/en.lproj/Localizable.strings").resolve()
APPEARANCE = ("settings.appearance", "settings.root", "wallpaper.picker", "wallpaper.preview",
              "widget.appearance", "widget.appicon", "settings.shortcuts", "settings.notices", "settings.privacy", "proxy.list")
PICKER = "the chat background picker opens from the wallpaper row"
LOADING = "loading keeps the preview skeleton and ignores input"
PATCHES = {"appearance": "settings.patch"}
ERRORS = []


def git(*args):
    return subprocess.check_output(["git", *args])


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def check(name, fn, *args):
    try:
        return fn(*args)
    except Exception:
        ERRORS.append(name)
        print("FAILED", name, file=sys.stderr)
        traceback.print_exc()
        return None


def source(screen):
    doc, = Path("packages").glob("*/Sources/*/Loom/" + screen + ".loom")
    return doc.resolve()


def invoke(folder, tag, mode, *args):
    env = dict(os.environ)
    if mode is not None:
        env.update(TG_RUST_ONLY="0", TG_RUST_UI_PAGES=str(mode))
    with (folder / (tag + ".log")).open("xb") as err:
        proc = subprocess.run(["tools/loom/loom", *args, "--json"], env=env, stdout=subprocess.PIPE,
                              stderr=err, timeout=180)
    report = folder / (tag + ".json")
    report.write_bytes(proc.stdout)
    return proc.returncode, json.loads(proc.stdout)


def run_test(folder, tag, mode, screen, focus=None, strings=STRINGS, negative=None):
    doc = source(screen)
    sample = doc.with_suffix(".test.loom")
    names = re.findall(r'^test "([^"]+)" \{', sample.read_text(), re.M)
    args = ["test", doc, "--strings", strings, "--profile", TEMP / "telegram-profile"]
    if focus:
        args.extend(["--filter", focus])
        names = [name for name in names if focus.casefold() in name.casefold()]
        require(names == [focus], (tag, names))
    code, data = invoke(folder, tag, mode, *args)
    rows = data.get("tests", [])
    require(names and [r["name"] for r in rows] == names and len(set(names)) == len(names)
            and all(Path(r["file"]).resolve() == sample and r["line"] > 0 for r in rows), (tag, str(data)[:500]))
    errors = {r["name"]: r["error"] for r in rows if "error" in r}
    require(code == int(bool(errors)) and data["ok"] is (not errors)
            and data["failed"] == len(errors) and data["passed"] == len(names) - len(errors),
            (tag, code, data["passed"], data["failed"]))
    print(tag, data["passed"], "passed,", data["failed"], "failed", str(errors)[:400])
    if negative:
        require(focus in errors and negative in errors[focus], (tag, errors, negative))
    elif focus:
        require(not errors, (tag, errors))
    else:
        require(data["passed"] > 0, tag)
    return {r["name"]: (r.get("scenario"), r.get("error")) for r in rows}


def drive(folder, tag, mode, screen, style, ready, side):
    args = ["drive", screen, "--" + style]
    missing = []
    if screen == APPEARANCE[0]:
        if ready:
            data = json.loads(source(screen).with_suffix(".mock.json").read_bytes())["state"]["data"]
            require(data["ready"] and not data["bubbled"], tag)
            state = {"data": dict(data, bubbled=True), "me": {"avatar": ""}, "chosenScale": "100"}
            args.extend(["--state", json.dumps(state)])
        else:
            # The stock mock on this pin omits exactly these two inputs.
            missing = ["me (account.me)", "chosenScale (settings.get)"]
    code, report = invoke(folder, tag, mode, *args)
    require(code == 0 and report["elements"] and report["missing"] == missing, (tag, str(report)[:230]))
    if ready:
        row, = [r for r in report["elements"] if r["id"] == "theme_wallpaper"]
        require(row["enabled"] and "press" in row["actions"], row)
        code, event = invoke(folder, tag + "-press", mode, *args, "--steps", '[{"press":"theme_wallpaper"}]')
        step, = event["steps"]
        calls = [call for entry in step["effects"] for call in entry.get("calls", [])]
        expected = "ui.publish" if side == "before" else "app.presentModal"
        require(code == 0 and not event["missing"] and step["action"] == "press"
                and [c for c in calls if c in ("ui.publish", "app.presentModal")] == [expected], (tag, event))
        print(tag, "theme_wallpaper", calls)
    for item in report["findings"]:
        if item.get("source"):
            item["source"] = re.sub(r'(\.loom|prelude|prelude/chat):[0-9]+:', r'\1:N:', item["source"])
    report["findings"].sort(key=lambda row: json.dumps(row, sort_keys=True))
    return report


def apply_file(name, reverse=False):
    git("apply", "--whitespace=error", *(["--reverse"] if reverse else []), CHECKS / name)
    git("diff", "--check")


def negative_control(group, folder):
    patch = "row-test.patch"
    apply_file(patch)
    if group == "appearance":
        for mode in (0, 1):
            tag = f"unfixed-{mode}"
            check(tag, run_test, folder, tag, mode, APPEARANCE[0], PICKER, STRINGS,
                  "expectCall app.presentModal: expected 1, got 0")
    apply_file(patch, reverse=True)
    git("diff", "--exit-code", "HEAD")


def collect(group, kind, folder, side):
    reports = {}
    if kind == "drive":
        for mode in (0, 1):
            for screen in APPEARANCE[:1]:
                for ready in ((False, True) if group == "appearance" else (False,)):
                    for style in ("day", "night"):
                        key = f"{mode}-{style}" if group == "appearance" else f"{screen.split('.')[-1]}-{style}"
                        if ready:
                            key += "-ready"
                        tag = side + "-" + key
                        reports[key] = check(tag, drive, folder, tag, mode, screen, style, ready, side)
        return reports
    screens = APPEARANCE
    for mode in (0, 1):
        for screen in screens:
            key = screen if mode is None else f"{mode}-{screen}"
            tag = side if mode is None else side + "-" + key
            reports[key] = check(tag, run_test, folder, tag, mode, screen)
        if group == "appearance":
            tag = f"{side}-loading-{mode}"
            check(tag, run_test, folder, tag, mode, APPEARANCE[0], LOADING)
            if side == "after":
                tag = f"after-ready-{mode}"
                check(tag, run_test, folder, tag, mode, APPEARANCE[0], PICKER)
    return reports


def compare(kind, key, before, after):
    require(before is not None and after is not None, key)
    if kind == "test":
        added = PICKER if key.endswith("settings.appearance") else None
        if added:
            require(added not in before and added in after and after.pop(added)[1] is None, (key, added))
    require(before == after, f"{key} changed, see the paired {kind} reports")
    print(kind, key, "matched")


def pair(kind, group):
    git("diff", "--exit-code", "HEAD")
    patch = PATCHES[group]
    folder = OUT / group / kind
    folder.mkdir(parents=True)
    paths = git("apply", "--numstat", "-z", CHECKS / patch).rstrip(b"\0").split(b"\0")
    changed = [entry.split(b"\t", 2)[2].decode() for entry in paths]
    try:
        before = collect(group, kind, folder, "before")
        if kind == "test":
            negative_control(group, folder)
        apply_file(patch)
        after = collect(group, kind, folder, "after")
        require(before.keys() == after.keys(), group)
        for key in before:
            check(group + "/" + key, compare, kind, key, before[key], after[key])
    finally:
        git("restore", "--worktree", "--", *changed)
        git("diff", "--exit-code", "HEAD")


if __name__ == "__main__":
    require(os.getenv("GITHUB_ACTIONS") == "true" and os.getenv("GITHUB_REPOSITORY") == "markovvii/telegram-macos"
            and Path.cwd() == Path(os.environ["GITHUB_WORKSPACE"]) / "app"
            and git("rev-parse", "HEAD").decode().strip() == os.environ["SOURCE"]
            and git("-C", "packages/Loom", "rev-parse", "HEAD").decode().strip() == os.environ["ENGINE"],
            "Expected the disposable pinned checkout")
    kind, = sys.argv[1:]
    require(kind in ("drive", "test"), kind)
    for group in PATCHES:
        check(group, pair, kind, group)
    git("diff", "--exit-code", "HEAD")
    (OUT / f"{kind}-status.json").write_text(json.dumps({"ok": not ERRORS, "failed_checks": ERRORS}, indent=2))
    if ERRORS:
        sys.exit(f"Failed {kind} checks: {ERRORS}")
