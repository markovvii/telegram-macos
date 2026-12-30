"""Run from the pinned, disposable app checkout in pinned-pages-retry.yml."""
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
              "widget.appearance", "widget.appicon")
HEADERS = tuple("chat.header." + s for s in ("title", "searchtags", "monoforum", "search",
                                             "cluster", "search-policy", "search-editor-policy", "search-field"))
SERVICE = "chat.service.presentation"
PICKER = "the chat background picker opens from the wallpaper row"
COLLISION = "the topic icon stays on its argument when the name contains its marker"
LOADING = "loading keeps the preview skeleton and ignores input"
TOPIC = "topic row uses the first change and retains intact 64-bit icon marker ranges"
FOCUS = {
    HEADERS[0]: "the place of the animated topic icon is there only while a topic shows one",
    HEADERS[1]: "raw tags are measured in the document: emoji, title and count widths",
    HEADERS[2]: "a single custom-emoji topic keeps its text and actions",
}
PATCHES = {"appearance": "wallpaper.patch", "topics": "history.patch", "headers": "with-fallback.patch"}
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


def extra_cases(folder):
    language, tests = STRINGS, source(SERVICE).with_suffix(".test.loom")
    text=language.read_text(encoding="utf-16")
    for opt in ("reverse","omitted"):
        s=text
        for key,template in [('Created','%2$@ by %1$@' if opt=='reverse' else '%2$@'),('Edited','%2$@ by %1$@' if opt=='reverse' else '%1$@')]:
            line,=[v for v in s.splitlines() if v.startswith('"Chat.Service.Group.Topic'+key+'.Icon" = ')]
            s=s.replace(line,line.split(' = ')[0]+' = "'+template+'";')
        (folder/(opt+".strings")).write_text(s,encoding="utf-16")
    extra=r'''
    test "icon argument appears before the author and after the matching title" {
        handle("topic", args: [["created": false, "author": "~~7~~", "byAccount": false, "changes": [["kind": "icon", "value": "7"]]]])
        expect(state("output").text == "~~7~~ by ~~7~~" && state("output").iconStart == 0)
        handle("topic", args: [["created": true, "title": "🔼 ~~7~~", "icon": "7"]])
        expect(state("output").text == "🔼 ~~7~~ by ~~7~~")
        expect(state("output").iconStart == 12 && state("output").iconLength == 5)
    }

    test "only the name remains if the icon argument is absent" {
        handle("topic", args: [["created": false, "author": "~~7~~", "byAccount": false, "changes": [["kind": "icon", "value": "7"]]]])
        expect(state("output").text == "~~7~~" && state("output").iconStart == nil && state("output").iconLength == nil)
        handle("topic", args: [["created": true, "title": "~~7~~", "icon": "7"]])
        expect(state("output").text == "~~7~~" && state("output").iconStart == nil)
    }
    '''
    with tests.open("a") as out:
        out.write(textwrap.dedent(extra))
    for label, key, title in (
            ("reversed", "reverse", "icon argument appears before the author and after the matching title"),
            ("omitted", "omitted", "only the name remains if the icon argument is absent")):
        check(label, run_test, folder, label, None, SERVICE, title, folder / (key + ".strings"))


def negative_control(group, folder):
    if group == "headers":
        return
    patch = "wallpaper-test.patch" if group == "appearance" else "regression.patch"
    apply_file(patch)
    if group == "appearance":
        for mode in (0, 1):
            tag = f"unfixed-{mode}"
            check(tag, run_test, folder, tag, mode, APPEARANCE[0], PICKER, STRINGS,
                  "expectCall app.presentModal: expected 1, got 0")
    else:
        check("original", run_test, folder, "original", None, SERVICE, COLLISION, STRINGS,
              "iconStart is 6, expected 34")
    apply_file(patch, reverse=True)
    git("diff", "--exit-code", "HEAD")


def collect(group, kind, folder, side):
    reports = {}
    if kind == "drive":
        for mode in ((0, 1) if group == "appearance" else (None,)):
            for screen in (APPEARANCE[:1] if group == "appearance" else HEADERS[:3]):
                for ready in ((False, True) if group == "appearance" else (False,)):
                    for style in ("day", "night"):
                        key = f"{mode}-{style}" if group == "appearance" else f"{screen.split('.')[-1]}-{style}"
                        if ready:
                            key += "-ready"
                        tag = side + "-" + key
                        reports[key] = check(tag, drive, folder, tag, mode, screen, style, ready, side)
        return reports
    screens = {"appearance": APPEARANCE, "headers": HEADERS, "topics": (SERVICE,)}[group]
    for mode in ((None,) if group == "topics" else (0, 1)):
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
    if group == "topics":
        check(side + "-topic", run_test, folder, side + "-topic", None, SERVICE, TOPIC)
        if side == "after":
            check("after-collision", run_test, folder, "after-collision", None, SERVICE, COLLISION)
            check("translations", extra_cases, folder)
    if group == "headers" and side == "after":
        for screen, title in FOCUS.items():
            tag = "focused-" + screen
            check(tag, run_test, folder, tag, 0, screen, title)
    return reports


def compare(kind, key, before, after):
    require(before is not None and after is not None, key)
    if kind == "test":
        added = PICKER if key.endswith("settings.appearance") else COLLISION if key == SERVICE else None
        if added:
            require(added not in before and added in after and after.pop(added)[1] is None, (key, added))
        if key == SERVICE:
            known = {"an approved free post speaks of no payment",
                     "giveaway notices write a thousand and more with a separator and leave the name alone"}
            require({name for name, (_, err) in before.items() if err} <= known, key)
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
        if group == "topics":
            require(git("diff", "--binary", "--abbrev=9") == (CHECKS / patch).read_bytes(), patch)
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
    for group in (("appearance", "headers") if kind == "drive" else PATCHES):
        check(group, pair, kind, group)
    git("diff", "--exit-code", "HEAD")
    (OUT / f"{kind}-status.json").write_text(json.dumps({"ok": not ERRORS, "failed_checks": ERRORS}, indent=2))
    if ERRORS:
        sys.exit(f"Failed {kind} checks: {ERRORS}")
