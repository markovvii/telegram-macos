#!/usr/bin/python3
"""Compare the spoken edit and AT-SPI author targets in two isolated Release apps.

AuthorLinks.py run SOURCE BEFORE/Telegram AFTER/Telegram NEW_OUTPUT

Only an unambiguous link under the edit may be activated. The conversation
preview, ordinary message and a generic message action are never substitutes.
"""
import argparse
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time

sys.dont_write_bytecode = True
import SlotFixture as fixture
import PanelFocus as panel

cap, check = panel.cap, panel.check
cap.SCRIPT, cap.TOOLS = Path(__file__).resolve(), fixture.TOOLS
TAG, = re.findall(r'env\["TG_TOPIC_FIXTURE"\] == "([0-9a-f]{8})"', fixture.INPUT)
COUNT = fixture.CASES["edited"]
TOKEN = f"~~{fixture.IDS[COUNT]}~~"
TEXT = TOKEN + " changed topic icon to " + TOKEN
DOC = "chat.service.presentation.loom"
# Byte-for-byte source at 98795241 and after applying the pinned history.patch.
SOURCES = {
    "before": "957b0167327904acc5c1eed7a50fd4ded55026025442557e338e619e8c3cb69c",
    "after": "b2cf58b305af80f9dadc5c881669f76bc9de58d94b0e47dc99984a52a7fb1203",
}


def build_pair(apps):
    builds = {}
    for label, app in apps.items():
        sources = list(app.parent.rglob(DOC))
        binaries = list(app.parent.rglob(DOC+"b"))
        check(len(sources) == 1 and len(binaries) <= 1, "Ambiguous or missing topic resource")
        src = sources[0]
        check(src.is_file() and not src.is_symlink() and panel.sha(src) == SOURCES[label],
              "Packaged topic text differs from expected " + label + " source")
        if binaries:
            check(binaries[0] == src.with_name(DOC+"b") and binaries[0].is_file()
                  and not binaries[0].is_symlink() and binaries[0].stat().st_size > 0,
                  "Bad compiled service resource")
        builds[label] = dict(app=panel.sha(app), loom=panel.sha(app.parent/"libloom_gpui.so"),
                             document=str(src.relative_to(app.parent)), source=panel.sha(src),
                             compiled=panel.sha(binaries[0]) if binaries else None)
    a,b = builds["before"],builds["after"]
    check(a["loom"] == b["loom"] and a["document"] == b["document"]
          and bool(a["compiled"]) == bool(b["compiled"]), "Different Loom or incompatible resource layout")
    check(a["app"] != b["app"] or a["compiled"] != b["compiled"],
          "Neither the executable nor the compiled service resource changed")
    return builds


PHRASE = "changed topic icon to"
EXPECTED = {"before": PHRASE + " " + TOKEN, "after": TOKEN + " " + PHRASE}
PREVIEW = "Stress Lab, " + TEXT
SENDER = TOKEN + ", General sample"
DATE = re.compile(r"\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]* \d{1,2}(?:,? \d{4})?(?: at)?\b"
                  r"|\b(?:\d{1,2}:\d{2}(?::\d{2})?(?:\s*[AP]M)?|\d{4}-\d\d-\d\d)\b", re.I)


def clean(value):
    return " ".join(DATE.sub("", value or "").split()).strip(" ,")[:384]


def actions(obj):
    iface = obj.get_action_iface()
    A = panel.Atspi.Action
    names = [A.get_action_name(iface, i) for i in range(A.get_n_actions(iface))] if iface else []
    return iface, names


def snapshot(pid):
    A = panel.Atspi
    for _ in range(64):
        if not panel.GLib.MainContext.default().iteration(False):
            break
    desktop = A.get_desktop(0)
    roots = [desktop.get_child_at_index(i) for i in range(desktop.get_child_count())]
    roots = [obj for obj in roots if obj and obj.get_process_id() == pid]
    if len(roots) != 1:
        return []
    root = roots[0]
    root.clear_cache()
    rows = []

    def walk(obj, parent):
        idx = len(rows)
        role, name = obj.get_role_name(), obj.get_name() or ""
        _, names = actions(obj)
        row = dict(index=idx, parent=parent, role=role, name=clean(name), actions=names,
                   _obj=obj, _raw=name)
        rows.append(row)
        if hasattr(obj, "get_interfaces"):
            try:
                row["interfaces"] = sorted(map(str, obj.get_interfaces() or []))
            except (TypeError, panel.GLib.Error):
                row["interfaces_unavailable"] = True
        if hasattr(obj, "get_accessible_id"):
            try:
                aid = obj.get_accessible_id()
                if aid:
                    row["id"] = clean(aid)
            except panel.GLib.Error:
                row["id_unavailable"] = True
        text = obj.get_text_iface()
        if text:
            try:
                count = A.Text.get_character_count(text)
                if count > 0:
                    raw = A.Text.get_text(text, 0, min(512, count)) or ""
                    row["text"] = clean(raw)
                    row["_raw"] = raw
            except panel.GLib.Error:
                row["text_unavailable"] = True
        for i in range(obj.get_child_count()):
            child = obj.get_child_at_index(i)
            if child:
                walk(child, idx)

    walk(root, None)
    return rows


def inspect(pid, require_chat=False):
    def attempt():
        try:
            rows = snapshot(pid)
            if require_chat:
                buttons = [r["name"] for r in rows if r["role"] == "push button"]
                if (buttons.count(PREVIEW) != 1 or not {"Emoji", "Stickers"}.intersection(buttons)
                        or not any(r["name"].startswith(SENDER) for r in rows)):
                    return None
            return rows
        except panel.GLib.Error:
            return None
    return cap.wait_until(attempt, "No stable AT-SPI tree for the isolated sample", 12)


def public(rows):
    return [{k: v for k, v in row.items() if not k.startswith("_")} for row in rows]


def under(rows, row, parent):
    while row["parent"] is not None:
        row = rows[row["parent"]]
        if row is parent:
            return True
    return False


def service_rows(rows):
    result = []
    for row in rows:
        # The rail has exactly the same words and both markers. It cannot
        # stand in for the message, even if a nested label repeats the text.
        if row["name"].startswith("Stress Lab,") or any(
                n["name"] == PREVIEW and under(rows, row, n) for n in rows):
            continue
        for value in (row["name"], row.get("text", "")):
            if PHRASE in value and "Stress Lab" not in value and "General sample" not in value:
                row["line"] = value
                result.append(row)
                break
    return result


def activation(obj, pid):
    if obj.get_process_id() != pid:
        return None
    iface, names = actions(obj)
    choices = [i for i, name in enumerate(names) if name.casefold() in ("click", "activate", "open", "press")]
    if len(choices) == 1:
        i = choices[0]
        return iface, i, names[i]


def ranges(row, pid):
    obj = row["_obj"]
    getter = getattr(obj, "get_hypertext_iface", None) or getattr(obj, "get_hypertext", None)
    offered = any(s.rsplit(".", 1)[-1].lower() == "hypertext" for s in row.get("interfaces", []))
    row["links"] = []
    if not getter:
        row["hypertext"] = "binding-unavailable"
        return []
    h = getter()
    if not h:
        row["hypertext"] = "advertised-but-unreadable" if offered else "not-offered"
        return []
    row["hypertext"] = "offered"
    A, raw = panel.Atspi, row["_raw"]
    found = []
    for i in range(A.Hypertext.get_n_links(h)):
        link = A.Hypertext.get_link(h, i)
        if not link:
            row["links"].append({"unreadable": True})
            continue
        start, end = link.get_start_index(), link.get_end_index()
        value = raw[start:end] if 0 <= start < end <= len(raw) else ""
        entry = dict(start=start, end=end, value=clean(value), valid=bool(link.is_valid()), anchors=[])
        row["links"].append(entry)
        count = link.get_n_anchors()
        for j in range(count):
            anchor = link.get_object(j)
            if not anchor or anchor == obj or anchor.get_process_id() != pid:
                entry["anchors"].append({"separate_local_target": False})
                continue
            name, role = clean(anchor.get_name()), anchor.get_role_name()
            entry["anchors"].append(dict(name=name, role=role, actions=actions(anchor)[1]))
            if (count == 1 and entry["valid"] and value == TOKEN and name in ("", TOKEN)
                    and role == "link" and PHRASE in raw
                    and (raw.count(TOKEN) == 1 or (clean(raw) == TEXT and not raw[:start].strip()))):
                target = activation(anchor, pid)
                if target:
                    found.append((target, dict(method="Hypertext", index=i, start=start, end=end)))
    return found


def target(rows, pid, info):
    candidates = service_rows(rows)
    info["history"] = [c["index"] for c in candidates]
    info["lines"] = [c["line"] for c in candidates]
    info["all_named_author_links"] = [r["index"] for r in rows if r["role"] == "link" and r["name"] == TOKEN]
    if len(candidates) != 1:
        info["status"] = "ambiguous-history" if candidates else "history-not-exposed"
        return None
    row, = candidates
    info["line"] = row["line"]
    info["row_role"] = row["role"]
    info["row_actions"] = row["actions"]
    info["expected_line"] = EXPECTED[info["side"]]
    info["matches_spoken_text"] = row["line"] == info["expected_line"]
    children = [r for r in rows if under(rows, r, row)]
    info["children"] = [r["index"] for r in children]
    named = [r for r in children if r["role"] == "link" and r["name"] == TOKEN]
    info["named_links"] = [r["index"] for r in named]
    try:
        by_range = ranges(row, pid)
    except (AttributeError, TypeError, panel.GLib.Error) as exc:
        row["hypertext"] = "unreadable-" + type(exc).__name__
        by_range = []
    info.update(hypertext=row["hypertext"], links=row["links"])
    if row["line"] not in (*EXPECTED.values(), TEXT):
        info["status"] = "unrecognized-line"
    elif len(by_range) == 1:
        return by_range[0]
    elif len(named) == 1 and not by_range and not row["links"] and row["line"].count(TOKEN) == 1:
        link = named[0]
        choice = activation(link["_obj"], pid)
        if choice:
            return choice, dict(method="child-link", index=link["index"])
        info["status"] = "link-without-action"
    elif row["hypertext"] not in ("not-offered", "offered"):
        info["status"] = "hypertext-unverified"
    elif not named and not row["links"]:
        info["status"] = "no-separate-author-link"
    else:
        info["status"] = "no-unambiguous-author-action"


def profile(rows, old):
    fresh = {r["name"] for r in rows if r["name"] and (r["role"], r["name"]) not in old}
    title = any(n == TOKEN or n.startswith(TOKEN + ", ") for n in fresh if "General sample" not in n)
    cues = {"user info", "profile", "add to contacts", "shared media", "block user",
            "send message", "notifications", "mute", "unmute"}
    found = sorted({n.casefold() for n in fresh} & cues)
    return dict(new_author=title, new_profile_labels=found, verified=bool(title and len(found) >= 2))


def trial(win, child, cmd, out, info):
    pid = child.pid
    def verify():
        cap.verify(child, cmd)
        panel.mapped(pid, Path(cmd[0]))
        panel.active(win)

    verify()
    inspect(pid, True)
    time.sleep(1)
    rows = inspect(pid, True)
    info["preview"] = PREVIEW
    info["ordinary_sender"] = SENDER
    info["nodes"] = len(rows)
    info["action_controls"] = [r["index"] for r in rows if r["actions"] and r["role"] == "push button"
                               and r["name"] in (PREVIEW, "Emoji", "Stickers")]
    verify()
    win.snapshot(out/"window.png")
    try:
        selected = target(rows, pid, info)
    finally:
        panel.save(out/"tree.json", public(rows))
    check(info["action_controls"], "No AT-SPI actions on the known controls")
    if not selected:
        return
    (iface, i, name), via = selected
    verify()
    check(panel.Atspi.Action.get_action_name(iface, i) == name, "Author action changed")
    info["attempt"] = dict(via, action=name)
    # One action on the identified link. Never retry an action on a changed tree.
    info["accepted"] = bool(panel.Atspi.Action.do_action(iface, i))
    info["status"] = "unconfirmed" if info["accepted"] else "action-rejected"
    info["observations"] = []
    old = {(r["role"], r["name"]) for r in rows}
    for phase in ("opened", "settled"):
        time.sleep(1.2)
        verify()
        current = inspect(pid)
        panel.save(out/(phase+".json"), public(current))
        win.snapshot(out/(phase+".png"))
        info["observations"].append(profile(current, old))
    if info["accepted"] and all(v["verified"] for v in info["observations"]):
        info["status"] = "profile-confirmed"


def one(spec):
    cache, app, out = Path.home(), Path(spec["app"]), Path(spec["out"])
    check(cache == Path.cwd() and cache.name.startswith("run-") and os.environ.get("DISPLAY"), "Private Xvfb required")
    os.environ["STRESS_CHAT_CACHE"] = str(cache)
    launcher = cap.load_tools(spec["source"])
    launcher.SEED = Path(spec["seed"])
    profile, home, peer, env = launcher.isolated(argparse.Namespace(channel=False,count=COUNT,night=False,action="check"),0)
    check(home.is_relative_to(cache) and peer == cap.PEER and profile.startswith("stress-"), "Bad sample profile")
    env.update(TG_TOPIC_FIXTURE=TAG, TG_RUST_ONLY="0", LD_LIBRARY_PATH=str(app.parent),
               TG_RUST_UI_FALLBACK=str(cache/"fallback.log"))
    cmd = launcher.desktop_command(app, home, profile, peer, False)
    check(cmd[1:] == ["--root",str(home/profile),"--sample",str(launcher.SEED),"--open",
                      "chat.screen","--peer",str(cap.PEER),"--day"], "Unexpected sample arguments")
    out.mkdir()
    log = cache/"app.log"
    info = dict(status="unknown", side=spec["side"], profile_confirmed=False)
    try:
        with cap.process(["openbox","--sm-disable"]):
            cap.wait_until(lambda: "window id #" in cap.command("xprop","-root","_NET_SUPPORTING_WM_CHECK"), "No WM")
            panel.enable()
            with log.open("wb") as stream, cap.process(cmd,env,stream) as child:
                cap.verify(child,cmd)
                win = cap.Window(child.pid)
                cap.wait_ready(child, log, lambda: launcher.opened(home/profile,peer), COUNT,0)
                panel.mapped(child.pid,app)
                cap.wait_until(lambda: f"TopicSampleSeed|{COUNT}|".encode() in log.read_bytes(), "Seed guard failed",4)
                trial(win, child, cmd, out, info)
                cap.verify(child, cmd)
                panel.mapped(child.pid, app)
    except Exception as exc:
        info["error"] = error(exc)
    info["profile_confirmed"] = info["status"] == "profile-confirmed" and not info.get("error")
    panel.save(out/"result.json", info)
    panel.save(cache/"sample.json", info)


def error(exc):
    import traceback
    frames = traceback.extract_tb(exc.__traceback__)
    return dict(type=type(exc).__name__, at=[Path(f.filename).name + ":" + str(f.lineno) for f in frames],
                reason=str(exc)[:155] if isinstance(exc, RuntimeError) else "")


def run(args):
    source, out = args.source.resolve(), args.output.resolve()
    apps = dict(before=args.before.resolve(), after=args.after.resolve())
    check(all(a.name=="Telegram" and os.access(a, os.X_OK) for a in apps.values()), "Expected Telegram executables")
    builds = build_pair(apps)
    out.mkdir(parents=True, exist_ok=False)
    fixtures = cap.load_tools(source).fixtures
    fixtures.CONTENT["text"].update(author=fixture.AUTHOR, qaCreated=fixture.TITLES[2],
                                    qaRenamed=fixture.TITLES[3], topicQA=TAG)
    fixtures.CONTENT["topics"] = ["General", fixture.TITLES[3]]
    summary = dict(builds=builds, fixture=TAG, status="incomplete", errors=[])
    with tempfile.TemporaryDirectory(prefix="history-links-") as directory:
        seed = Path(directory)/"input"
        fixtures.prepare(seed, [dict(kind="text", author=1, reactions=1, text=f"Channel sample {i+1}")
                                for i in range(COUNT)])
        summary["seed"] = cap.seed_digest(seed)
        for side, app in apps.items():
            check(cap.seed_digest(seed) == summary["seed"], "Fixture changed")
            home = Path(directory)/("run-"+side)
            home.mkdir(mode=0o700)
            try:
                result = cap.run_one(home, dict(source=str(source), app=str(app), seed=str(seed),
                                                 out=str(out/side), side=side))
            except Exception as exc:
                result = dict(status="unknown", error=error(exc), profile_confirmed=False)
            summary[side] = result
            if result.get("error"):
                summary["errors"].append(side)
            print(side, result["status"], result.get("line"), result.get("error", ""), flush=True)
            panel.save(out/"summary.json", summary)
        check(cap.seed_digest(seed) == summary["seed"], "Fixture changed after last run")
    check(build_pair(apps) == builds, "Executable, engine or resource changed during inspection")
    pair = [summary[side] for side in apps]
    old, new = pair
    summary["spoken_change_confirmed"] = all(r.get("matches_spoken_text") for r in pair)
    summary["profile_confirmed"] = new["profile_confirmed"]
    if not summary["errors"]:
        if old.get("line") and not new.get("line"):
            summary["errors"].append("Accessible history line disappeared or became ambiguous")
        if old["profile_confirmed"] and not new["profile_confirmed"]:
            summary["errors"].append("Author navigation no longer confirmed")
        if new.get("line") == EXPECTED["before"]:
            summary["errors"].append("Accessible author still follows the edit")
        if new.get("status") in ("action-rejected", "unconfirmed"):
            summary["errors"].append("Author action did not confirm the intended profile")
        if summary["errors"]:
            summary["status"] = "needs-review"
        elif new["profile_confirmed"]:
            summary["status"] = "profile-confirmed"
        elif summary["spoken_change_confirmed"]:
            summary["status"] = "spoken-change-only"
        else:
            summary["status"] = "tree-only"
    panel.save(out/"summary.json", summary)
    print("Paired AT-SPI observation", summary["status"], flush=True)
    return 1 if summary["errors"] else 0


if __name__ == "__main__":
    os.umask(0o077)
    check(sys.platform == "linux" and os.getuid() != 0, "Unprivileged Linux only")
    cap.offline()
    if sys.argv[1:2] == ["--one"]:
        one(json.loads(sys.argv[2]))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("action", choices=["run"])
        for arg in ("source", "before", "after", "output"):
            parser.add_argument(arg, type=Path)
        sys.exit(run(parser.parse_args()))
