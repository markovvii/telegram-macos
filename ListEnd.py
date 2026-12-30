#!/usr/bin/python3
"""ListEnd.py SOURCE BUNDLE/Telegram NEW_OUTPUT [--chats 100] [--strict 0|1]

Run as an unprivileged user under unshare --net. Put Capture.py, PanelFocus.py
and SpokenFixture.py beside this script. Only the sample window receives keys.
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
from SpokenFixture import TOOLS as SPOKEN_TOOLS

cap = panel.cap
cap.SCRIPT = Path(__file__).resolve()
TOOLS = {
    **SPOKEN_TOOLS,
    "fixtures.py": "b1d5be73be163c3ef758ce85adb23b6794dec267",
    "launcher.py": "4d2b1618956bd7a9639d0119c31b759b88075710",
}
FIRST = {"Lab Channel", "Lab Group", "Alice Cooper", "Saved Messages", "My Notes"}
NUMBER = re.compile(r"[A-Za-z]+,? Number (\d+)(?=,|$)")


def tools(source):
    for version in (TOOLS, SPOKEN_TOOLS):
        cap.TOOLS = version
        try:
            return cap.load_tools(source)
        except RuntimeError as error:
            if not str(error).startswith("Unexpected stress-chat input"):
                raise
    raise RuntimeError("Expected stress-chat at fc7be706 or f124ef21")


def tree(pid):
    a = panel.Atspi
    for _ in range(64):
        if not panel.GLib.MainContext.default().iteration(False):
            break
    nodes = []

    def visit(node, parent):
        check(len(nodes) < 5000, "Unexpected sample tree size")
        role = node.get_role_name()
        comp = node.get_component_iface()
        rect = comp.get_extents(a.CoordType.WINDOW) if comp else None
        bounds = [rect.x, rect.y, rect.width, rect.height] if rect else None
        states = node.get_state_set()
        flags = [key.lower() for key in ("FOCUSED", "EDITABLE", "SELECTED", "CHECKED", "VISIBLE", "SHOWING")
                 if states.contains(getattr(a.StateType, key))]
        index = len(nodes)
        nodes.append(dict(parent=parent, role=role, name=(node.get_name() or "")[:224], box=bounds, states=flags))
        for i in range(node.get_child_count()):
            child = node.get_child_at_index(i)
            if child:
                visit(child, index)

    desktop = a.get_desktop(0)
    for i in range(desktop.get_child_count()):
        app = desktop.get_child_at_index(i)
        if app and app.get_process_id() == pid:
            app.clear_cache()
            visit(app, None)
            break
    return nodes


def title(node):
    name = node["name"].strip()
    numbered = NUMBER.match(name)
    return numbered.group() if numbered else name.split(",", 1)[0]


def in_window(node):
    x, y, w, h = node["box"] or [0] * 4
    return w > 0 and h > 0 and x < panel.W and y < panel.H and x+w > 0 and y+h > 0


def inspect(nodes):
    visible = [node for node in nodes if in_window(node)]
    search = [node for node in visible if node["role"] in ("entry", "text")
              and node["name"].startswith("Search") and node["box"][0] < panel.W // 2]
    top = sum(search[0]["box"][1::2]) if len(search) == 1 else 0
    tabs = [node["box"][1] for node in visible if node["role"] == "page tab list" and node["name"] == "Tabs"]
    controls = [node["box"][1] - 12 for node in visible if node["role"] == "push button"
                and node["name"] == "Scroll Up" and 0 <= node["box"][0] < 300]
    bottom = min(tabs + controls, default=panel.H)
    named = [node for node in visible if node["role"] == "push button"
             and (title(node) in FIRST or NUMBER.fullmatch(title(node)))]
    rows = sorted([node for node in named if node["box"][0] < 30 and node["box"][2] >= 140],
                  key=lambda node: node["box"][1])
    rail = max((node["box"][0]+node["box"][2] for node in rows), default=300)
    heads = [title(node) for node in named if node["box"][0] >= rail and node["box"][1] < 50]
    frames = [node["name"] for node in visible if node["role"] == "frame"]
    inputs = [node for node in visible if node["role"] in ("entry", "password text")
              or "editable" in node["states"]]
    focus = [node for node in nodes if "focused" in node["states"]]
    typing = any(node["role"] in ("entry", "text", "password text") or "editable" in node["states"]
                 for node in focus)
    editor = any(node["box"][0] >= rail and node["box"][1] > panel.H // 2 for node in inputs)
    empty = (len(search) == 1 and not typing and not editor and not heads
             and not any("selected" in node["states"] for node in rows)
             and not any(name in FIRST or NUMBER.fullmatch(name) for name in frames))
    exposed = [title(node) for node in rows if node["box"][1] >= top and sum(node["box"][1::2]) <= bottom]
    return dict(rows=rows, titles=list(map(title, rows)), unobstructed=exposed, band=[top, bottom],
                headers=heads, frames=frames, focus=focus, inputs=inputs, empty=empty, editor=editor)


def initial(data):
    titles = data["titles"]
    return (data["empty"] and len(titles) == len(set(titles)) and titles[:2] == ["Lab Channel", "Lab Group"]
            and "Alice Cooper" in titles and "The Number 0" in titles and "Samples Number 1" in data["unobstructed"])


def opened(data):
    heads = data["headers"]
    return len(heads) == 1 and (data["editor"] or heads[0] in data["frames"])


def experiment(child, cmd, win, out, info):
    start = time.monotonic()

    def capture(label, ready, timeout, delay):
        time.sleep(delay)
        deadline = time.monotonic() + timeout
        previous = None
        stable = 0
        nodes = []
        samples = []
        while time.monotonic() < deadline:
            cap.verify(child, cmd)
            panel.active(win)
            try:
                nodes = tree(child.pid)
            except panel.GLib.Error:
                time.sleep(.15)
                continue
            data = inspect(nodes)
            shape = ([(title(row), row["box"]) for row in data["rows"]], data["headers"],
                     data["frames"], data["empty"], data["editor"])
            stable = stable + 1 if ready(data) and shape == previous else 0
            previous = shape
            samples.append(dict(t=round(time.monotonic()-start, 3), rows=data["titles"], headers=data["headers"]))
            if stable >= 2:
                break
            time.sleep(.22)
        data = inspect(nodes)
        data.update(stable=stable >= 2, t=round(time.monotonic()-start, 3))
        info[label] = data
        cap.verify(child, cmd)
        panel.active(win)
        win.snapshot(out/(label+".png"))
        panel.save(out/(label+".json"), dict(nodes=nodes, state=data, samples=samples))
        check(data["stable"], "No stable "+label+" state. Inspect the tree, focus and window")
        return data

    def key(name):
        cap.verify(child, cmd)
        panel.active(win)
        info["keys"].append(dict(name=name, t=round(time.monotonic()-start, 3)))
        subprocess.run(["xdotool", "key", "--clearmodifiers", name], check=True, timeout=5)

    before = capture("start", initial, 25, .6)
    if info["case"] == "end":
        key("End")
    else:
        for _ in range(before["titles"].index("Samples Number 1")+1):
            key("Down")
            time.sleep(.16)
    selected = capture("before-enter", lambda state: state["empty"] and bool(state["rows"]), 9, 1.8)
    confirm = inspect(tree(child.pid))
    check(confirm["empty"] and confirm["rows"] == selected["rows"], "Focus or rows changed before Return")
    key("Return")
    result = capture("opened", opened, 12, .5)
    name = result["headers"][0]
    info["openedTitle"] = name
    saved = json.loads((out/"before-enter.json").read_text())
    info["beforeEnterRows"] = [node for node in saved["nodes"] if node["role"] == "push button" and title(node) == name]
    info["beforeEnterVisible"] = name in selected["titles"]
    info["beforeEnterClear"] = name in selected["unobstructed"]
    info["scrollChanged"] = before["titles"] != selected["titles"]
    if info["case"] == "down":
        check(name == "Samples Number 1" and info["beforeEnterClear"], "Visible Down control failed")
    else:
        check(NUMBER.fullmatch(name) and name not in before["titles"], "End did not open a distant sample row")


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
    cmd = [str(app), "--root", str(home/profile), "--sample", str(launcher.SEED), "--day", "--size", f"{panel.W},{panel.H}"]
    log = cache/"app.log"
    out.mkdir()
    info = dict(case=spec["case"], keys=[], errors=[])
    try:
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
                experiment(child, cmd, win, out, info)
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
                   strict=args.strict, cases={}, verdict="inconclusive")
    with tempfile.TemporaryDirectory(prefix="list-end-") as root:
        seed = Path(root)/"input"
        fixtures.media(seed)
        check(not (seed/"stress.json").exists(), "Expected plain media only")
        for name in ("end", "down"):
            home = Path(root)/("run-"+name)
            home.mkdir(mode=0o700)
            try:
                data = cap.run_one(home, dict(case=name, app=str(app), source=str(source), seed=str(seed),
                                              out=str(out/name), chats=args.chats, strict=args.strict))
            except Exception as exc:
                data = dict(errors=[str(exc)[:140]])
            summary["cases"][name] = data
            panel.save(out/"summary.json", summary)
            print(name, data.get("openedTitle"), data.get("beforeEnterVisible"), data["errors"], flush=True)
    end, down = summary["cases"]["end"], summary["cases"]["down"]
    if not end["errors"] and not down["errors"] and end["start"]["titles"] == down["start"]["titles"]:
        summary["verdict"] = ("visible" if end["beforeEnterClear"] else
                              "edge-review" if end["beforeEnterVisible"] or any(map(in_window, end["beforeEnterRows"]))
                              else "not-in-visible-tree")
    panel.save(out/"summary.json", summary)
    print(summary["verdict"])
    check(summary["verdict"] != "inconclusive", "Inspect summary.json before drawing conclusions")


if __name__ == "__main__":
    os.umask(0o077)
    check(sys.platform == "linux" and os.getuid() != 0, "Unprivileged Linux only")
    cap.offline()
    if sys.argv[1:2] == ["--one"]:
        one(json.loads(sys.argv[2]))
    else:
        run()
