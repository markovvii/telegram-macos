#!/usr/bin/python3
"""Offline Linux sample, Capture.py and PanelFocus.py beside this file.

Wallpaper.py SOURCE BUNDLE/Telegram NEW_OUTPUT [--theme day|night|both]
             [--stage discover|cancel|full] [--strict 0|1]
"""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

sys.dont_write_bytecode = True
import PanelFocus as panel
from Capture import check

cap = panel.cap
cap.SCRIPT = Path(__file__).resolve()
cap.TOOLS = {
    "fixtures.py": "8f9340d579ec535b5b672289c4cbd2c4f8ea849d",
    "launcher.py": "4a4aeaf396ba7bb4a3e525897a84e7f212c63c35",
    "history.json": "0a32411d3550b8ed1404716de863f10a34fc5677",
    "content.json": "53892536222f1131a8bea318ab6ccdbad08a4086",
}
ROW, BUBBLES, DARK = "Chat Wallpaper", "Bubble Mode", "Dark Mode"
BUTTONS = {"push button", "radio button", "toggle button", "switch", "check box", "link", "list item"}
TILE = re.compile(r"^Wallpaper (\d+),\s*(.+)")


def title(node):
    match = TILE.match(node["name"])
    return int(match[1]) if match else node["name"].split(",", 1)[0].strip()


def controls(nodes, key):
    return [n for n in nodes if n["role"] in BUTTONS and title(n) == key]


def find(nodes, key):
    hits = controls(nodes, key)
    return hits[0] if len(hits) == 1 else None


def toggle(node):
    if node:
        if "checked" in node["states"] or node["name"].lower().endswith(", on"):
            return True
        if node["role"] in {"toggle button", "check box", "switch"} or node["name"].lower().endswith(", off"):
            return False
    return None


def on_screen(node):
    if not node:
        return False
    x, y, w, h = node["box"]
    return 0 <= x and x+w <= panel.W and 0 <= y and y+h <= panel.H


def selected(nodes):
    return sorted(title(n) for n in nodes if n["role"] in BUTTONS and isinstance(title(n), int)
                  and ({"selected", "checked"}.intersection(n["states"]) or
                       re.search(r"\bSelected\b", n["name"] + " " + n.get("description", ""))))


def page(nodes):
    if find(nodes, "Apply") and find(nodes, "Close"):
        return "preview"
    if find(nodes, 1) and find(nodes, 2):
        return "picker"
    if find(nodes, BUBBLES) or find(nodes, DARK) or find(nodes, ROW) and find(nodes, "Your Name Color"):
        return "settings"
    return None


def visible(box):
    x, y, w, h = box
    return w > 0 and h > 0 and x < panel.W and y < panel.H and x+w > 0 and y+h > 0


def inspect_bus(pid, out):
    """Ask the current process only, directly on its private test accessibility bus."""
    from gi.repository import Gio, GLib
    seat=Gio.bus_get_sync(Gio.BusType.SESSION)
    name=seat.call_sync("org.a11y.Bus","/org/a11y/bus","org.a11y.Bus","GetAddress",None,None,0,5000,None).unpack()[0]
    bus=Gio.DBusConnection.new_for_address_sync(name, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT|Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,None,None)
    def call(target,path,face,op,args=None):
        return bus.call_sync(target,path,face,op,args,None,0,2100,None).unpack()[0]
    def owns(target):
        return call("org.freedesktop.DBus","/org/freedesktop/DBus","org.freedesktop.DBus","GetConnectionUnixProcessID",GLib.Variant("(s)",(target,)))==pid
    R="/org/a11y/atspi/accessible/root"
    A="org.a11y.atspi.Accessible"
    def children(s,path):
        return call(s,path,A,"GetChildren")
    logged=[]
    def visit(s,path,depth):
        if len(logged)>360 or depth>14:return
        try:
            row=dict(depth=depth,role=call(s,path,A,"GetRoleName"),label=call(s,path,"org.freedesktop.DBus.Properties","Get",GLib.Variant("(ss)",(A,"Name")))[:80])
            logged.append(row)
            kids=children(s,path);row["children"]=len(kids)
            for service,obj in kids:
                if service in (s,"") and obj!=path:visit(s,obj,depth+1)
        except Exception as e: logged.append(dict(depth=depth,error=str(e)[:108]))
    try:
        for s,path in children("org.a11y.atspi.Registry",R):
            if s.startswith(":") and owns(s): visit(s,path,0)
    finally:
        panel.save(out,logged)
        bus.close_sync()
    return len(logged)


def wake_reader(probe):
    import gi
    from gi.repository import Gio, GLib
    def talk(on):
        bus=Gio.bus_get_sync(Gio.BusType.SESSION)
        bus.call_sync("org.a11y.Bus","/org/a11y/bus","org.freedesktop.DBus.Properties","Set",
            GLib.Variant("(ssv)",("org.a11y.Status","ScreenReaderEnabled",GLib.Variant("b",on))),None,0,5000,None)
    data=probe.info
    results=[]
    for i,step in enumerate(("settle","tab","reader_on","reader_off","restore")):
        if step=="tab":probe.key("Tab")
        if step=="reader_on":talk(True)
        if step=="reader_off":talk(False)
        if step=="restore":probe.key("ISO_Left_Tab")
        time.sleep(2.4 if i==0 else .7)
        probe.verify()
        try:
            count=inspect_bus(probe.child.pid,probe.out/("direct-"+str(i)+".json"))
        except Exception as e:
            count=type(e).__name__+": "+str(e)[:120]
        nodes=probe.read()
        row=dict(step=step,count=count,named=len(nodes),page=page(nodes))
        results.append(row)
        print(row,flush=True)
        if page(nodes)=="settings":break
    data["access"]=results
    panel.save(probe.out/"wakeup.json",results)


def tree(pid):
    a = panel.Atspi
    for _ in range(64):
        if not panel.GLib.MainContext.default().iteration(False):
            break
    nodes = []

    def visit(node):
        node.clear_cache()
        role = node.get_role_name()
        name = (node.get_name() or "").strip()[:180]
        comp = node.get_component_iface() if name and role != "application" else None
        if comp:
            rect = comp.get_extents(a.CoordType.WINDOW)
            box = [rect.x, rect.y, rect.width, rect.height]
            if visible(box):
                states = node.get_state_set()
                flags = [s.lower() for s in ("FOCUSED", "CHECKED", "SELECTED", "VISIBLE", "SHOWING", "MODAL")
                         if states.contains(getattr(a.StateType, s))]
                row = dict(name=name, role=role, box=box, states=flags, ref=node)
                if TILE.match(name):
                    row["description"] = (node.get_description() or "")[:120]
                nodes.append(row)
        for i in range(node.get_child_count()):
            child = node.get_child_at_index(i)
            if child:
                visit(child)

    desktop = a.get_desktop(0)
    for i in range(desktop.get_child_count()):
        app = desktop.get_child_at_index(i)
        if app and app.get_process_id() == pid:
            if hasattr(a,"Cache") and hasattr(a.Cache,"NONE") and hasattr(app,"set_cache_mask"):
                app.set_cache_mask(a.Cache.NONE)
            app.clear_cache()
            visit(app)
            break
    return nodes


class Probe:
    def __init__(self, child, cmd, win, out, info):
        self.child, self.cmd, self.win, self.out, self.info = child, cmd, win, out, info
        self.start = time.monotonic()
        self.last = []

    def verify(self):
        cap.verify(self.child, self.cmd)
        panel.active(self.win)

    def read(self):
        self.verify()
        for attempt in range(6):
            try:
                self.last = tree(self.child.pid)
                return self.last
            except panel.GLib.Error as error:
                if attempt == 5 or "Unknown object" not in str(error):
                    raise
                self.info["retiredNodes"] += 1
                time.sleep(.15)
                self.verify()

    def save(self, label, nodes):
        self.verify()
        self.win.snapshot(self.out / (label + ".png"))
        panel.save(self.out / (label + ".json"),
                   [{k: v for k, v in n.items() if k != "ref"} for n in nodes])
        record = dict(label=label, time=round(time.monotonic()-self.start, 3), page=page(nodes),
                      selected=selected(nodes), focus=[n["name"] for n in nodes if "focused" in n["states"]],
                      tiles=[n["name"] for n in nodes if TILE.match(n["name"])],
                      row=[n["box"] for n in controls(nodes, ROW)],
                      bubbles=[n["states"] for n in controls(nodes, BUBBLES)],
                      dark=[n["states"] for n in controls(nodes, DARK)])
        self.info["stages"].append(record)
        panel.save(self.out / "result.json", self.info)
        print(self.info["theme"], label, record["page"], record["tiles"][:3], flush=True)

    def wait(self, label, expected, key=None, timeout=9):
        time.sleep(.55)
        deadline = time.monotonic() + timeout
        previous = None
        while time.monotonic() < deadline:
            nodes = self.read()
            if page(nodes) == expected and (key is None or find(nodes, key)):
                signature = [(n["name"], n["box"], n["states"]) for n in nodes
                             if title(n) in (1, 2, ROW, BUBBLES, DARK, "Apply", "Close")]
                if signature and signature == previous:
                    self.save(label, nodes)
                    if expected in ("picker", "preview"):
                        check(not controls(nodes, BUBBLES) and not controls(nodes, ROW),
                              "Appearance controls still exposed under " + label)
                    if expected == "preview":
                        check(not controls(nodes, 1) and not controls(nodes, 2),
                              "Picker controls still exposed under preview")
                    if expected == "picker":
                        check("Default" in find(nodes, 1)["name"], "First local tile is not Default")
                        check(len(selected(nodes)) <= 1, "Multiple selected wallpapers")
                    return nodes
                previous = signature
            else:
                previous = None
            time.sleep(.22)
        self.save(label + "-timeout", self.last)
        raise RuntimeError("Missing stable " + label)

    def key(self, key):
        self.verify()
        self.info["actions"].append(dict(method="key", key=key))
        subprocess.run(["xdotool", "key", "--clearmodifiers", key], timeout=4, check=True)

    def press(self, expected, key):
        nodes = self.read()
        target = find(nodes, key)
        check(page(nodes) == expected and target, f"Expected a unique {key} in {expected}")
        check(on_screen(target), "Clipped control " + str(key))
        action = target["ref"].get_action_iface()
        api = panel.Atspi.Action
        names = [api.get_action_name(action, i) for i in range(api.get_n_actions(action))] if action else []
        record = dict(page=expected, role=target["role"], name=target["name"], actions=names)
        self.info["actions"].append(record)
        for name in ("click", "press", "activate", "toggle"):
            if names.count(name) == 1:
                self.verify()
                record["method"] = "AT-SPI " + name
                if api.do_action(action, names.index(name)):
                    return
                break
        record["method"] = "focused keyboard"
        self.verify()
        check(target["ref"].get_component_iface().grab_focus(), "Could not focus " + str(key))
        time.sleep(.3)
        current = self.read()
        focused = find(current, key)
        check(page(current) == expected and focused and "focused" in focused["states"],
              "Keyboard target changed")
        self.key("space")

    def appearance(self):
        nodes = self.wait("00-appearance", "settings", timeout=22)
        for step in range(4):
            anchor = next((n for k in (BUBBLES, DARK, ROW) if on_screen(n := find(nodes, k))), None)
            check(anchor, "No unique row to scroll")
            x, y, w, h = anchor["box"]
            self.verify()
            panel.move(self.win, x+w//2, y+h//2)
            panel.wheel(self.win, 5)
            self.info["actions"].append(dict(method="wheel down", over=anchor["name"]))
            nodes = self.wait("01-scroll-" + str(step+1), "settings")
            shifted = find(nodes, title(anchor))
            if shifted and shifted["box"][1] < y:
                self.info["scrolled"] = True
            if on_screen(find(nodes, ROW)):
                break
            bubble = find(nodes, BUBBLES)
            if (not find(nodes, ROW) and on_screen(bubble) and toggle(bubble) is not True
                    and (toggle(bubble) is False or find(nodes, "Your Name Color"))):
                self.press("settings", BUBBLES)
                nodes = self.wait("02-bubbles", "settings", ROW)
                if on_screen(find(nodes, ROW)):
                    break
        check(on_screen(find(nodes, ROW)), "Chat Wallpaper row unavailable")
        dark = toggle(find(nodes, DARK))
        self.info.update(darkMode=dark, themeVerified=dark == (self.info["theme"] == "night"))

    def open(self, label):
        self.press("settings", ROW)
        return self.wait(label, "picker")

    def run(self, stage):
        self.appearance()
        first = self.open("03-picker")
        if stage == "discover":
            return
        self.press("picker", 2)
        self.wait("04-preview", "preview")
        self.press("preview", "Close")
        returned = self.wait("05-cancel-preview", "picker")
        self.key("Escape")
        self.wait("06-cancel-picker", "settings", ROW)
        again = self.open("07-reopened")
        baseline = selected(first)
        check(baseline == selected(returned) == selected(again), "Cancel changed the selected wallpaper")
        self.info["cancelVerified"] = bool(baseline)
        if stage == "full":
            if baseline == [2] or not baseline:
                self.press("picker", 1)
                self.wait("08-default", "settings", ROW)
                again = self.open("09-default-reopened")
                check(selected(again) in ([], [1]), "Default was not applied")
            self.press("picker", 2)
            self.wait("10-preview", "preview")
            self.press("preview", "Apply")
            self.wait("11-applied", "settings", ROW)
            final = self.open("12-saved")
            check(selected(final) in ([], [2]), "The saved wallpaper is not the local accent")
            self.info["saveVerified"] = bool(selected(again)) and selected(final) == [2]
        if find(self.last, "Close"):
            self.press("picker", "Close")
        else:
            self.key("Escape")
        self.wait("13-return", "settings", ROW)


def one(spec):
    cache = Path.home()
    check(cache == Path.cwd() and cache.name.startswith("run-") and os.environ.get("DISPLAY"),
          "Private Xvfb session required")
    os.environ["STRESS_CHAT_CACHE"] = str(cache)
    launcher = cap.load_tools(spec["source"])
    launcher.SEED = Path(spec["seed"])
    app, out = Path(spec["app"]), Path(spec["out"])
    theme, stage = spec["theme"], spec["stage"]
    profile, home, _, env = launcher.isolated(
        argparse.Namespace(channel=False, count=1, night=theme == "night", action="check"), 0)
    check(home.is_relative_to(cache) and profile.startswith("stress-") and not (home/profile).exists(),
          "Fresh synthetic profile required")
    env = {k: v for k, v in env.items() if not k.startswith("TG_OFFLINE_SEED_STRESS")}
    env.update(TG_RUST_ONLY=spec["strict"], LD_LIBRARY_PATH=str(app.parent))
    cmd = [str(app), "--root", str(home/profile), "--sample", str(launcher.SEED),
           "--open", "settings.appearance", "--" + theme, "--size", f"{panel.W},{panel.H}"]
    log = cache / "app.log"
    out.mkdir()
    info = dict(theme=theme, stage=stage, actions=[], stages=[], errors=[], retiredNodes=0, scrolled=False)
    try:
        with cap.process(["openbox", "--sm-disable"]):
            cap.wait_until(lambda: "window id #" in cap.command("xprop", "-root", "_NET_SUPPORTING_WM_CHECK"),
                           "Window manager unavailable")
            panel.enable()
            events=panel.Atspi.EventListener.new(lambda event: None)
            for kind in ("object:children-changed","object:state-changed:focused","window:activate"):
                events.register(kind)
            with log.open("wb") as stream, cap.process(cmd, env, stream) as child:
                cap.verify(child, cmd)
                win = cap.Window(child.pid)
                panel.mapped(child.pid, app)
                cap.wait_until(lambda: b"OfflineAccountSeed: switched to the offline account" in log.read_bytes(),
                               "No ordinary sample account", 75)
                check(b"StressChat: seeded" not in log.read_bytes(), "Unexpected stress history")
                probe = Probe(child, cmd, win, out, info)
                try:
                    wake_reader(probe)
                    probe.run(stage)
                    panel.mapped(child.pid, app)
                except Exception:
                    try:
                        probe.save("failure", probe.read())
                    except Exception:
                        pass
                    raise
    except Exception as error:
        info["errors"].append(type(error).__name__ + " " + str(error)[:155])
    panel.save(out / "result.json", info)
    panel.save(cache / "sample.json", info)


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("source", "app", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--strict", choices=["0", "1"], default="0")
    parser.add_argument("--theme", choices=["day", "night", "both"], default="both")
    parser.add_argument("--stage", choices=["discover", "cancel", "full"], default="full")
    args = parser.parse_args()
    source, app, out = args.source.resolve(), args.app.resolve(), args.output.resolve()
    check(app.name == "Telegram" and os.access(app, os.X_OK), "Expected executable Telegram")
    fixtures = cap.load_tools(source).fixtures
    out.mkdir(parents=True, exist_ok=False)
    summary = dict(app=panel.sha(app), loom=panel.sha(app.parent / "libloom_gpui.so"),
                   strict=args.strict, stage=args.stage, cases={}, verdict="incomplete")
    with tempfile.TemporaryDirectory(prefix="wallpaper-") as root:
        seed = Path(root) / "input"
        fixtures.media(seed)
        check(not (seed / "stress.json").exists(), "Expected plain media only")
        for theme in (("day", "night") if args.theme == "both" else (args.theme,)):
            home = Path(root) / ("run-" + theme)
            home.mkdir(mode=0o700)
            try:
                data = cap.run_one(home, dict(theme=theme, stage=args.stage, app=str(app),
                    source=str(source), seed=str(seed), out=str(out / theme), strict=args.strict))
            except Exception as error:
                data = dict(errors=[str(error)[:140]])
            summary["cases"][theme] = data
            panel.save(out / "summary.json", summary)
            print(theme, "errors", data["errors"], flush=True)
    cases = list(summary["cases"].values())
    failed = any(case["errors"] for case in cases)
    manual = [key for key in ("themeVerified", "scrolled", "cancelVerified", "saveVerified")
              if any(case.get(key) is False for case in cases)]
    summary.update(manual=manual, verdict="failed" if failed else "inspect" if manual else args.stage)
    panel.save(out / "summary.json", summary)
    print(summary["verdict"], "manual", manual, flush=True)
    check(not failed, "A transition failed, inspect summary.json and the sample screenshots")


if __name__ == "__main__":
    os.umask(0o077)
    check(sys.platform == "linux" and os.getuid() != 0, "Unprivileged Linux only")
    cap.offline()
    if sys.argv[1:2] == ["--one"]:
        one(json.loads(sys.argv[2]))
    else:
        run()
