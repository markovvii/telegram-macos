#!/usr/bin/python3
"""Open Profile Photo with verified keyboard focus, then check named controls on an offline sample."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

sys.dont_write_bytecode = True
from ListEnd import cap, check, in_window, panel, tools

cap.SCRIPT = Path(__file__).resolve()
BUTTON, RADIO, MENU = "push button", "radio button", "menu item"
MODES = ("Emoji", "Sticker", "Monogram")
PACKS = {"Emoji": (RADIO, "Lab Emoji"), "Sticker": (BUTTON, "Lab Stickers")}
PICKS = {"Emoji": "👍", "Sticker": "🔥"}


def read_tree(pid):
    a = panel.Atspi
    for _ in range(64):
        if not panel.GLib.MainContext.default().iteration(False):
            break
    nodes = []

    def visit(node):
        role = node.get_role_name()
        name = (node.get_name() or "").strip()[:224]
        component = node.get_component_iface() if name and role != "application" else None
        if component:
            area = component.get_extents(a.CoordType.WINDOW)
            states = node.get_state_set()
            flags = [key.lower() for key in ("FOCUSED", "FOCUSABLE", "EDITABLE", "CHECKED", "SELECTED", "VISIBLE", "SHOWING")
                     if states.contains(getattr(a.StateType, key))]
            row = dict(name=name, role=role, states=flags, box=[area.x, area.y, area.width, area.height], ref=node)
            if in_window(row) and "showing" in flags and "visible" in flags:
                nodes.append(row)
        for i in range(node.get_child_count()):
            child = node.get_child_at_index(i)
            if child:
                visit(child)

    desktop = a.get_desktop(0)
    for i in range(desktop.get_child_count()):
        app = desktop.get_child_at_index(i)
        if app and app.get_process_id() == pid:
            app.clear_cache()
            visit(app)
            break
    return nodes


def unique(nodes, role, name):
    hits = [n for n in nodes if n["role"] == role and n["name"] == name]
    return hits[0] if len(hits) == 1 else None


def screen(nodes):
    def has(role, name):
        return unique(nodes, role, name) is not None
    if has("label", "Discard Changes") and has(BUTTON, "Cancel") and has(BUTTON, "Discard"):
        return "confirm"
    if has(MENU, "Sticker or Emoji") and has(MENU, "Photo or Video"):
        return "menu"
    if has(BUTTON, "Close") and has("page tab list", "Avatar Options") and has(BUTTON, "Set"):
        # The checked sidebar item and the current option can have the same title.
        checked = {n["name"] for n in nodes if n["role"] == RADIO and n["name"] in MODES and "checked" in n["states"]}
        if len(checked) == 1:
            mode = next(iter(checked))
            if (all(unique(nodes, RADIO, other) for other in MODES if other != mode)
                    and all("checked" in n["states"] for n in nodes if n["role"] == RADIO and n["name"] == mode)):
                return mode
        return None
    if has(BUTTON, "Profile Photo") and has("label", "Edit Profile") and has(BUTTON, "Back"):
        return "account"
    if has("page tab list", "Tabs") and has(BUTTON, "Chats"):
        return "chats"


def embedded(nodes, mode):
    return bool(mode in PACKS and unique(nodes, *PACKS[mode]) and unique(nodes, "entry", "Search")
                and any(n["role"] == BUTTON and n["name"] == PICKS[mode] for n in nodes))


def experiment(child, cmd, win, out, info):
    profile = info["case"].startswith("profile")
    stages, actions = info["stages"], info["actions"]

    def verify():
        cap.verify(child, cmd)
        panel.active(win)

    def inspect():
        for attempt in range(6):
            verify()
            try:
                return read_tree(child.pid)
            except panel.GLib.Error as error:
                if attempt == 5 or "Unknown object" not in str(error):
                    raise
                info["stale_reads"] += 1
                time.sleep(.15)

    def record(label, nodes):
        verify()
        win.snapshot(out / (label + ".png"))
        panel.save(out / (label + ".json"), [{k: v for k, v in n.items() if k != "ref"} for n in nodes])
        stages[label] = dict(page=screen(nodes), count=len(nodes),
                             checked=[n["name"] for n in nodes if "checked" in n["states"]],
                             focus=[n["name"] for n in nodes if "focused" in n["states"]],
                             packs=[v[1] for v in PACKS.values() if unique(nodes, *v)],
                             search=bool(unique(nodes, "entry", "Search")),
                             cells=[n["name"] for n in nodes if n["role"] == BUTTON and n["name"] in PICKS.values()],
                             picker=embedded(nodes, screen(nodes)))
        panel.save(out / "result.json", info)

    def matches(nodes, expected):
        if screen(nodes) != expected:
            return False
        if expected == "Monogram":
            return bool(unique(nodes, "entry", "Enter Symbols"))
        return not profile or expected not in PACKS or embedded(nodes, expected)

    def wait(label, expected, timeout=10):
        time.sleep(.6)
        previous = None
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            nodes = inspect()
            if matches(nodes, expected):
                signature = [(n["role"], n["name"], n["states"], n["box"]) for n in nodes
                             if n["role"] in (RADIO, MENU, "entry") or n["name"] in
                             ("Profile Photo", "Close", "Discard", "Cancel", "Chats", "Lab Stickers", "👍", "🔥")]
                if signature and signature == previous:
                    record(label, nodes)
                    return
                previous = signature
            else:
                previous = None
            time.sleep(.22)
        record(label + "-timeout", nodes)
        raise RuntimeError("Missing stable " + expected + " at " + label)

    def press(expected, role, name):
        nodes = inspect()
        hit = unique(nodes, role, name)
        check(matches(nodes, expected) and hit and name != "Set", "No unique " + role + " " + name + " in " + expected)
        api = panel.Atspi.Action
        action = hit["ref"].get_action_iface()
        names = [api.get_action_name(action, i) for i in range(api.get_n_actions(action))] if action else []
        entry = dict(page=expected, role=role, name=name, offered=names)
        actions.append(entry)
        photo = (expected, role, name) == ("account", BUTTON, "Profile Photo")
        if not photo:
            for verb in ("click", "press", "activate", "toggle", "select"):
                if names.count(verb) == 1:
                    verify()
                    entry.update(method="AT-SPI", action=verb)
                    entry["accepted"] = bool(api.do_action(action, names.index(verb)))
                    check(entry["accepted"], "AT-SPI refused " + name)
                    return

        def send(key):
            verify()
            check(cap.command("xdotool", "getwindowfocus") == win.wid, "Keyboard focus left the sample window")
            subprocess.run(["xdotool", "key", key], timeout=4, check=True)

        def focus():
            rows = inspect()
            target = unique(rows, role, name)
            check(matches(rows, expected) and target, "Target changed before keyboard input")
            active = [n for n in rows if "focused" in n["states"]]
            entry["focus"].append([[n["role"], n["name"]] for n in active])
            controls = [n for n in active if n["role"] != "frame"]
            check(len(controls) <= 1, "Ambiguous keyboard focus")
            return rows, target, bool(controls and controls[0] is target)

        entry.update(method="keyboard", focus=[], tabs=0)
        nodes, hit, ready = focus()
        if not ready and ("focusable" in hit["states"] or not photo):
            verify()
            entry["grabFocus"] = bool(hit["ref"].get_component_iface().grab_focus())
            time.sleep(.35)
            nodes, hit, ready = focus()
        while photo and not ready and entry["tabs"] < 6:
            check(any("focused" in n["states"] for n in nodes), "No focused element on the account page")
            send("Tab")
            entry["tabs"] += 1
            time.sleep(.35)
            nodes, hit, ready = focus()
        if not ready:
            record("focus-missing", nodes)
            raise RuntimeError("Keyboard target not verified for " + name)
        if photo:
            record("photo-focus-" + str(len(actions)), nodes)
        time.sleep(.12)
        _, _, ready = focus()
        check(ready, "Focus changed before pressing " + name)
        # Return inside avatar.constructor submits the entire editor.
        key = "Return" if role == MENU and expected == "menu" else "space"
        entry.update(key=key, focused=True)
        send(key)
        entry["sent"] = True

    def open_editor(prefix):
        press("account", BUTTON, "Profile Photo")
        wait(prefix + "choices", "menu")
        press("menu", MENU, "Sticker or Emoji")
        wait(prefix + "editor", "Sticker", 16)

    def activate(current, target, label):
        check(current != target, "Already selected " + target)
        press(current, RADIO, target)
        wait(label, target)
        info["selected"].append([target, stages[label]["picker"]])

    if profile:
        wait("account", "account", 20)
        open_editor("")
    else:
        wait("editor", "Sticker", 20)
    current = "Sticker"
    for i, target in enumerate(("Monogram", "Emoji", "Sticker", "Emoji"), 1):
        activate(current, target, str(i) + "-" + target)
        current = target
    time.sleep(2.4)
    wait("settled", "Emoji")
    if not profile:
        child_controls = any(s["packs"] or s["search"] or s["cells"] for s in stages.values())
        info["control"] = {
            "route": "avatar.constructor",
            "observedPickers": sorted({s["page"] for s in stages.values() if s["picker"]}),
            "observation": "Child controls visible" if child_controls else "Tabs switch, no sample packs, Search or named cells exposed",
            "scope": "Direct opening bypasses the profile route. Child selections are verified from Edit Profile only."
        }
        press("Emoji", BUTTON, "Close")
        wait("closed", "chats")
        return

    for mode, other in (("Emoji", "Sticker"), ("Sticker", "Emoji")):
        prefix = mode.lower() + "-"
        press(mode, BUTTON, PICKS[mode])
        wait(prefix + "choice", mode)
        activate(mode, other, prefix + "away")
        activate(other, mode, prefix + "back")
        press(mode, BUTTON, "Close")
        wait(prefix + "confirm", "confirm")
        press("confirm", BUTTON, "Cancel")
        wait(prefix + "kept", mode)
        press(mode, BUTTON, "Close")
        wait(prefix + "confirm-again", "confirm")
        press("confirm", BUTTON, "Discard")
        wait(prefix + "account", "account")
        open_editor(prefix + "again-")
        info["discarded"].append(mode)
    press("Sticker", BUTTON, "Close")
    wait("returned", "account")
    photos = [a for a in actions if a["name"] == "Profile Photo"]
    check(len(photos) == 3 and all(a.get("method") == "keyboard" and a.get("key") == "space"
                                   and a.get("focused") and a.get("sent") for a in photos),
          "Incomplete keyboard route")
    info["profileVerified"] = True


def one(spec):
    cache = Path.home()
    check(cache == Path.cwd() and cache.name.startswith("run-") and os.environ.get("DISPLAY"), "Private Xvfb required")
    os.environ["STRESS_CHAT_CACHE"] = str(cache)
    launcher = tools(spec["source"])
    launcher.SEED = Path(spec["seed"])
    app, out = Path(spec["app"]), Path(spec["out"])
    profile, home, _, env = launcher.isolated(argparse.Namespace(channel=False, count=1, night=False, action="check"), 0)
    check(home.is_relative_to(cache) and profile.startswith("stress-") and not (home/profile).exists(),
          "Fresh synthetic profile required")
    env = {k: v for k, v in env.items() if not k.startswith("TG_OFFLINE_SEED_STRESS")}
    env.update(TG_OFFLINE_SEED_CHATS=str(spec["chats"]), TG_RUST_ONLY=spec["strict"], LD_LIBRARY_PATH=str(app.parent))
    cmd = [str(app), "--root", str(home/profile), "--sample", str(launcher.SEED), "--open", "settings.editAccountInfo" if spec["case"].startswith("profile") else "avatar.constructor", "--night" if spec["case"].endswith("night") else "--day", "--size", f"{panel.W},{panel.H}"]
    log = cache/"app.log"
    out.mkdir()
    info = dict(case=spec["case"], actions=[], stages={}, errors=[], discarded=[], selected=[], stale_reads=0)
    try:
        check(env.get("TG_ISOLATED_PROFILE") == profile and env.get("TG_OFFLINE_SEED") == str(launcher.SEED),
              "Missing isolated sample environment")
        with cap.process(["openbox", "--sm-disable"]):
            cap.wait_until(lambda: "window id #" in cap.command("xprop", "-root", "_NET_SUPPORTING_WM_CHECK"),
                           "Window manager unavailable")
            panel.enable()
            with log.open("wb") as stream, cap.process(cmd, env, stream) as child:
                cap.verify(child, cmd)
                win = cap.Window(child.pid)
                panel.mapped(child.pid, app)
                cap.wait_until(lambda: b"OfflineAccountSeed: switched to the offline account" in log.read_bytes(),
                               "No ordinary sample account", 75)
                check(b"StressChat: seeded" not in log.read_bytes(), "Unexpected stress history")
                try:
                    experiment(child, cmd, win, out, info)
                except Exception:
                    cap.verify(child, cmd)
                    win.snapshot(out / "stopped.png")
                    raise
                panel.mapped(child.pid, app)
    except Exception as exc:
        info["errors"].append(type(exc).__name__+" "+str(exc)[:155])
    panel.save(out/"result.json", info)
    panel.save(cache/"sample.json", info)


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("source", "app", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--chats", type=int, default=100)
    parser.add_argument("--strict", choices=["0", "1"], default="0")
    args = parser.parse_args()
    check(30 <= args.chats <= 500, "Use 30 to 500 numbered peers")
    source, app, out = args.source.resolve(), args.app.resolve(), args.output.resolve()
    check(app.name == "Telegram" and os.access(app, os.X_OK), "Expected executable Telegram")
    fixtures = tools(source).fixtures
    out.mkdir(parents=True, exist_ok=False)
    summary = dict(app=panel.sha(app), loom=panel.sha(app.parent/"libloom_gpui.so"), chats=args.chats,
                   strict=args.strict, cases={}, verdict="inconclusive",
                   scope="Profile Photo uses focused Space exclusively. Its AT-SPI click remains unverified.")
    with tempfile.TemporaryDirectory(prefix="avatar-flow-") as root:
        seed = Path(root)/"input"
        fixtures.media(seed)
        check(not (seed/"stress.json").exists(), "Expected plain media only")
        for name in ("profile-day","direct-day","profile-night","direct-night"):
            home = Path(root)/("run-"+name)
            home.mkdir(mode=0o700)
            try:
                data = cap.run_one(home, dict(case=name, app=str(app), source=str(source), seed=str(seed),
                                              out=str(out/name), chats=args.chats, strict=args.strict))
            except Exception as exc:
                data = dict(errors=[str(exc)[:140]])
            summary["cases"][name] = data
            panel.save(out/"summary.json", summary)
            print(name, data.get("discarded"), data.get("control"), data["errors"], flush=True)
    profiles = [summary["cases"]["profile-" + theme] for theme in ("day", "night")]
    controls = [summary["cases"]["direct-" + theme] for theme in ("day", "night")]
    passed = all(not case["errors"] and case.get("profileVerified") and
                 case["discarded"] == ["Emoji", "Sticker"] for case in profiles)
    observed = all(not case["errors"] and "control" in case for case in controls)
    summary.update(verdict="keyboard-profile-verified" if passed and observed else "inspect", directControlComplete=observed)
    panel.save(out / "summary.json", summary)
    check(passed, "Inspect profile actions and states in summary.json")
    check(observed, "Profile verified, direct-page control incomplete")

if __name__ == "__main__":
    os.umask(0o077)
    check(sys.platform == "linux" and os.getuid() != 0, "Unprivileged Linux only")
    cap.offline()
    if sys.argv[1:2] == ["--one"]:
        one(json.loads(sys.argv[2]))
    else:
        run()
