#!/usr/bin/env python3
"""Compare two disposable Telegram samples using a checklist translation without the item list."""
import argparse
import plistlib
import signal
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time

sys.dont_write_bytecode = True

STRESS = "packages/TelegramHelpers/Sources/TelegramHelpers/OfflineAccountStress.swift"
HISTORY = "packages/ChatUI/Sources/ChatUI/ChatLoomHistoryServiceItem.swift"
LIST = "packages/ChatListUI/Sources/ChatListUI/ChatListRowRecords.swift"
REPLY = "packages/ChatHistoryModel/Sources/ChatHistoryModel/ReplyModel.swift"
TOOLS = {
    "fixtures.py": "8f9340d579ec535b5b672289c4cbd2c4f8ea849d",
    "launcher.py": "4a4aeaf396ba7bb4a3e525897a84e7f212c63c35",
    "history.json": "0a32411d3550b8ed1404716de863f10a34fc5677",
    "content.json": "53892536222f1131a8bea318ab6ccdbad08a4086",
}
CASES = {"added": 2}
AUTHOR = "Ива 🚀"
TITLE = "План 🚀"


def check(ok, message):
    if not ok:
        raise RuntimeError(message)


def observations(data):
    rows = {}
    pattern = rb"TodoSample\|(list|reply|raw|history)\|([2345])\|([^|\r\n]*)\|([^|\r\n]*)\|"
    for route, number, encoded, marks in sorted(set(re.findall(pattern, data))):
        item = dict(text=base64.b64decode(encoded, validate=True).decode(), marks=[])
        for raw in marks.split(b";") if marks else []:
            kind, start, length, marker = raw.split(b",")
            item["marks"].append(dict(kind=kind.decode(), start=int(start), length=int(length),
                                      original=base64.b64decode(marker, validate=True).decode()))
        if route != b"raw":
            item["marks"].sort(key=lambda m: m["start"])
            # Keep the actual layout placeholders as well as readable content.
            item["layout"] = item["text"]
            units = item["layout"].encode("utf-16-le")
            for m in reversed(item["marks"]):
                begin, size = 2*m["start"], 2*m["length"]
                units = units[:begin] + m["original"].encode("utf-16-le") + units[begin+size:]
            item["text"] = units.decode("utf-16-le")
        rows.setdefault(route.decode()+number.decode(), []).append(item)
    return rows


def utf16(text):
    return len(text.encode("utf-16-le")) // 2


def expected(n, raw):
    check(n == 2, "unexpected message")
    text = f"{AUTHOR} 2 updated '{TITLE}'."
    return dict(text=text, marks=[]) if raw else dict(text=text, marks=[], layout=text)


def required(count):
    return {f"history{n}" for n in range(2, count+1)} | {f"list{count}", f"raw{count}"}


def validate(count, rows):
    targets = required(count) | {f"reply{count}"}
    check(rows.keys() == targets, "Unexpected or missing observations " + str(sorted(targets ^ rows.keys())))
    for key, records in rows.items():
        check(records == [expected(int(key[-1]), key.startswith("raw"))], f"Wrong text or UTF-16 ranges in {key}")


def visible(nodes):
    # PanelFocus inspects only the isolated process. Save sample-derived names only.
    if not p.toggle(nodes):
        return None
    rail = [n for r, n, b, _ in nodes if r == "push button" and b[0] < 30 and n.split(",")[0] == "Stress Lab"]
    head = [n for r, n, b, _ in nodes if r == "push button" and b[0] >= 300 and b[1] < 36
            and n.split(",")[0] == "Stress Lab"]
    if len(rail) != 1 or len(head) != 1:
        return None
    names = [n for r, n, b, _ in nodes if r == "push button" and b[0] >= 300 and b[1] > p.H//2]
    history = [dict(bounds=b, label=n) for r, n, b, _ in nodes if r == "panel" and b[0] >= 300
               and b[1]+b[3] > 60 and b[1] < p.H-54 and any(word in n for word in ("Код", "Тест", TITLE))]
    return dict(rail=rail[0], history=history, panel="Discard" in names,
                reply=[n for n in names if n.startswith("Reply to ")])


def reply_panel(nodes):
    view = visible(nodes)
    if view and view["panel"]:
        return view


def reply_target(child, win):
    # Ask the keyboard to reply to the newest service row, loaded with its
    # checklist. A nested stored reply would omit second-level associations.
    p.active(win)
    cap.command("xdotool", "key", "--clearmodifiers", "ctrl+Up")
    p.observe(child.pid, reply_panel, 5)
    time.sleep(.65)
    p.active(win)
    return p.observe(child.pid, reply_panel, 2)


def one(spec):
    cache = Path.home()
    check(cache == Path.cwd() and cache.name.startswith("run-") and os.environ.get("DISPLAY"), "Private Xvfb required")
    os.environ["STRESS_CHAT_CACHE"] = str(cache)
    launcher = cap.load_tools(spec["source"])
    launcher.SEED = Path(spec["seed"])
    app, out, case = Path(spec["app"]), Path(spec["out"]), spec["case"]
    count = CASES[case]
    profile, home, peer, env = launcher.isolated(argparse.Namespace(channel=False, count=count, night=False, action="check"), 0)
    check(home.is_relative_to(cache) and peer == cap.PEER and profile.startswith("stress-"), "Unexpected sample profile")
    env.update(TG_TODO_FIXTURE="f0852e191", TG_RUST_ONLY="0", LD_LIBRARY_PATH=str(app.parent),
               TG_RUST_UI_FALLBACK=str(cache/"fallback.log"))
    cmd = launcher.desktop_command(app, home, profile, peer, False)
    check(cmd[1:] == ["--root", str(home/profile), "--sample", str(launcher.SEED), "--open",
                      "chat.screen", "--peer", str(cap.PEER), "--day"], "Unexpected sample command")
    log = cache/"app.log"
    out.mkdir()
    child = None
    info = dict(case=case, observations={}, errors=[])
    try:
        with cap.process(["openbox", "--sm-disable"]):
            cap.wait_until(lambda: "window id #" in cap.command("xprop", "-root", "_NET_SUPPORTING_WM_CHECK"),
                           "Window manager unavailable")
            p.enable()
            with log.open("wb") as stream, cap.process(cmd, env, stream) as child:
                cap.verify(child, cmd)
                win = cap.Window(child.pid)
                try:
                    cap.wait_ready(child, log, lambda: launcher.opened(home/profile, peer), count, 0)
                    p.mapped(child.pid, app)
                    cap.wait_until(lambda: f"TodoSampleSeed|{count}|".encode() in log.read_bytes(), "Seed guard failed", 4)
                    deadline = time.monotonic()+8
                    while time.monotonic() < deadline:
                        rows = observations(log.read_bytes())
                        if required(count) <= rows.keys() and p.observe(child.pid, visible, .45):
                            break
                        time.sleep(.15)
                    time.sleep(.65)
                    p.active(win)
                    info["visible"] = p.observe(child.pid, visible, 3)
                    win.snapshot(out/"window.png")
                    info["observations"] = observations(log.read_bytes())
                    check(info["visible"] and not info["visible"]["panel"], "Expected the plain Stress Lab window")
                    check(not any(k.startswith("reply") for k in info["observations"]), "Unexpected initial reply")
                    info["answer"] = reply_target(child, win)
                    win.snapshot(out/"reply.png")
                    cap.verify(child, cmd)
                    p.mapped(child.pid, app)
                    info["observations"] = observations(log.read_bytes())
                    validate(count, info["observations"])
                    check(info["answer"], "No visible reply accessory")
                except Exception:
                    if child.poll() is None and not (out/"window.png").is_file():
                        win.snapshot(out/"failed.png")
                    raise
    except Exception as exc:
        info["errors"].append(type(exc).__name__+" "+str(exc)[:155])
    data = log.read_bytes() if log.is_file() else b""
    info.update(exit_code=child.poll() if child else None,
                seeded=b"TodoSampleSeed|2|" in data,
                trap=any(t in data for t in (b"Illegal instruction", b"arithmetic overflow", b"Signal 4")),
                mentions_formatter=any(t in data for t in (b"todoText",b"TodoServiceText",b"quotedTodoItems")))
    if (cache/"fallback.log").exists():
        info["fallback_lines"] = len((cache/"fallback.log").read_bytes().splitlines())
    p.save(out/"result.json", info)
    p.save(cache/"sample.json", info)


def run(args):
    source, out = args.source.resolve(), args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    apps = dict(before=args.before.resolve(), after=args.after.resolve())
    builds = {}
    for label, app in apps.items():
        check(app.name == "Telegram" and os.access(app, os.X_OK), "Expected executable Telegram")
        builds[label] = dict(app=p.sha(app), loom=p.sha(app.parent/"libloom_gpui.so"))
    check(builds["before"]["app"] != builds["after"]["app"] and builds["before"]["loom"] == builds["after"]["loom"],
          "Expected distinct Telegram binaries and identical Loom")
    key = "Chat.Service.Todo.Added.Multi"
    for label, app in apps.items():
        resource = app.parent/"en.lproj/Localizable.strings"
        check(resource.resolve() == resource and resource.is_file(), "Expected an unpacked catalog")
        data = resource.read_bytes()
        table = plistlib.loads(data)
        check(data.startswith(b"bplist00") and key+"_computer" not in table and table.get(key) == "{author} added new tasks {values} to {task}.", "Unexpected translation")
        after = table | {key:"{author} updated {task}."}
        resource.write_bytes(plistlib.dumps(after, fmt=plistlib.FMT_BINARY))
        check(plistlib.loads(resource.read_bytes())==after and len(after)==len(table), "Wrong catalog mutation")
        builds[label]["catalog"]=p.sha(resource)
    check(builds["before"]["catalog"] == builds["after"]["catalog"], "Different catalogs")
    fixture = cap.load_tools(source).fixtures
    fixture.CONTENT["text"].update(author=AUTHOR, qaTitle=TITLE, todoQA="f0852e191")
    fixture.CONTENT["topics"] = ["General"]
    summary = dict(builds=builds, cases={}, errors=[])
    with tempfile.TemporaryDirectory(prefix="todo-sample-") as root:
        seed = Path(root)/"input"
        for case, count in CASES.items():
            fixture.prepare(seed, [dict(kind="text", author=1, reactions=1, text=f"Channel sample {i+1}")
                                  for i in range(count)])
            pair = summary["cases"][case] = dict(seed=p.sha(seed/"stress.json"), tgs=p.sha(seed/"sticker.tgs"))
            for label, app in apps.items():
                name = label+"-"+case
                home = Path(root)/("run-"+name)
                home.mkdir(mode=0o700)
                check(p.sha(seed/"stress.json") == pair["seed"] and p.sha(seed/"sticker.tgs") == pair["tgs"],
                      "Seed mutated between trials")
                try:
                    pair[label] = cap.run_one(home, dict(case=case, app=str(app), source=str(source),
                                                       seed=str(seed), out=str(out/name)))
                except Exception as exc:
                    pair[label] = dict(errors=[str(exc)[:112]], observations={})
                problems = pair[label]["errors"]
                if label == "after":
                    summary["errors"].extend(name+" "+error for error in problems)
                print(name, problems or sorted(pair[label]["observations"]), flush=True)
            a, b = pair["before"], pair["after"]
            pair["trapped"] = a.get("seeded") and a.get("exit_code") == -int(signal.SIGILL)
            pair["fixed"] = not b["errors"] and b.get("seeded") and bool(b.get("answer")) and set(b["observations"]) == required(2)|{"reply2"}
            print("Original",str({k:a.get(k) for k in ("seeded","exit_code","trap","mentions_formatter")}))
            print("Fixed", pair["fixed"], sorted(b["observations"]))
            print(json.dumps(b["observations"],ensure_ascii=False))
            if not (pair["trapped"] and pair["fixed"]):
                summary["errors"].append(case+" inspect the exit signal or observations")
            p.save(out/"summary.json", summary)
    check(not summary["errors"], "Inspect the saved cases in summary.json")


def main():
    global p, cap
    import PanelFocus as p
    cap = p.cap
    cap.SCRIPT, cap.TOOLS = Path(__file__).resolve(), TOOLS
    check(sys.platform == "linux" and os.getuid() != 0, "Unprivileged Linux only")
    cap.offline()
    if sys.argv[1:2] == ["--one"]:
        one(json.loads(sys.argv[2]))
    else:
        parser=argparse.ArgumentParser()
        for arg in ("source", "before", "after", "output"):
            parser.add_argument(arg, type=Path)
        run(parser.parse_args())


if __name__ == "__main__":
    main()
