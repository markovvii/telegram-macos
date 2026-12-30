#!/usr/bin/python3
"""ListEdges.py SOURCE BUNDLE/Telegram NEW_OUTPUT [--chats 100] [--strict 0|1] [--fast] [--require-visible]

Use the unprivileged, offline ListEnd.py environment. Each case gets a fresh
profile. The selected peer is identified only after Return opens its header.
"""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

sys.dont_write_bytecode = True
import ListEnd as base
from ListEnd import cap, check, panel, title

cap.SCRIPT = Path(__file__).resolve()
CASES = ("end-home", "end-up", "return-end", "short-end", "page-down", "visible-up")
FAST = ("fast-end-up", "fast-pages")


def number(name):
    match = base.NUMBER.fullmatch(name)
    return int(match.group(1)) if match else None


def state(nodes, size=None):
    data = base.inspect(nodes)
    if not data["rows"]:
        return dict(data, full=[], clip=None)
    if size is None:
        counts = Counter(tuple(row["box"][2:]) for row in data["rows"])
        size = counts.most_common(1)[0][0]
    left = data["rows"][0]["box"][0]
    bars = [node["box"] for node in nodes if node["role"] == "scroll bar" and base.in_window(node)
            and node["box"][0] == left and node["box"][2] == size[0]]
    top, bottom = data["band"]
    if bars:
        _, y, _, height = max(bars, key=lambda b: b[3])
        top, bottom = max(top, y), min(bottom, y+height)
    full = []
    for row in data["rows"]:
        x, y, w, h = row["box"]
        if (w, h) == size and 0 <= x and x+w <= panel.W and top <= y and y+h <= bottom:
            full.append(title(row))
    return dict(data, full=full, clip=[top, bottom], rowSize=size)


def shape(data):
    return ([(title(row), row["box"]) for row in data["rows"]], data["clip"],
            data["headers"], data["frames"], data["empty"], data["editor"])


def experiment(child, cmd, win, out, info):
    case = info["case"]
    clock = time.monotonic()
    size = None

    def elapsed():
        return round(time.monotonic()-clock, 3)

    def active():
        cap.verify(child, cmd)
        panel.active(win)

    def key(name):
        active()
        info["keys"].append(dict(name=name, t=elapsed()))
        subprocess.run(["xdotool", "key", "--clearmodifiers", name], check=True, timeout=5)

    def capture(label, ready, delay, timeout=10):
        time.sleep(delay)
        deadline = time.monotonic()+timeout
        previous, good, samples, nodes = None, 0, [], []
        while time.monotonic() < deadline:
            active()
            try:
                nodes = base.tree(child.pid)
            except panel.GLib.Error:
                good = 0
                time.sleep(.15)
                continue
            data = state(nodes, size)
            now = shape(data)
            good = (good+1 if previous == now else 1) if ready(data) else 0
            previous = now
            samples.append(dict(t=elapsed(), rows=now[0], headers=data["headers"], empty=data["empty"]))
            if good >= 3:
                break
            time.sleep(.22)
        active()
        win.snapshot(out/(label+".png"))
        data = dict(state(nodes, size), stable=good >= 3, t=elapsed())
        panel.save(out/(label+".json"), dict(nodes=nodes, state=data, samples=samples))
        info[label] = data
        check(data["stable"], "No stable "+label+" state")
        return data

    def browsing(data):
        return data["empty"] and bool(data["rows"]) and len(set(data["titles"])) == len(data["titles"])

    first = capture("start", base.initial, .6, 25)
    size = first["rowSize"]
    check(len(first["full"]) >= 3 and first["full"][0] == first["titles"][0], "No full first row")
    if case in ("end-home", "end-up", "fast-end-up", "return-end", "short-end"):
        key("End")
        if case == "fast-end-up":
            time.sleep(.06)
        else:
            end = capture("after-end", browsing, 1.8)
            info["endViewportChanged"] = shape(end)[0] != shape(first)[0]
        if case in ("return-end", "short-end"):
            key("Home")
            home = capture("returned-to-top", browsing, 1.8)
            info["homeReached"] = first["titles"][0] in home["full"]
            key("End")
        else:
            key("Home" if case == "end-home" else "Up")
    else:
        anchor = first["full"][-1]
        check(number(anchor) is not None, "No numbered peer at the lower edge")
        steps = first["titles"].index(anchor)+1
        info["anchor"] = anchor
        for _ in range(steps):
            key("Down")
            time.sleep(.16)
        edge = capture("at-edge", browsing, .7)
        info["anchorFull"] = anchor in edge["full"]
        if case == "visible-up":
            key("Up")
        else:
            key("Page_Down")
            if case == "fast-pages":
                for _ in range(2):
                    time.sleep(.06)
                    key("Page_Down")

    selected = capture("before-enter", browsing, 1.8)
    nodes = base.tree(child.pid)
    confirm = state(nodes, size)
    check(browsing(confirm) and shape(selected) == shape(confirm), "List or focus changed before Return")
    key("Return")
    result = capture("opened", base.opened, .5, 14)
    name = result["headers"][0]
    targets = [node for node in nodes if node["role"] == "push button" and title(node) == name]
    full = name in selected["full"]
    partial = any(map(base.in_window, targets))
    info.update(openedTitle=name, beforeEnterRows=targets, beforeEnterVisible=partial, beforeEnterClear=full,
                scrollChanged=shape(first)[0] != shape(selected)[0],
                visibility="visible" if full else "edge-review" if partial else "not-in-visible-tree")
    if case == "end-home":
        check(name == first["titles"][0], "Home did not open the first chat")
    elif case in ("return-end", "short-end"):
        info["firstFull"] = name in end["full"]
        info["sameBounds"] = shape(end) == shape(selected)
        check(number(name) is not None and name not in first["titles"], "No distant numbered peer after second End")
    elif case == "visible-up":
        check(name == first["titles"][steps-2], "Up did not open the preceding chat")
        check(info["anchorFull"] and full, "Visible arrow control failed")
    elif case in ("page-down", "fast-pages"):
        check(number(name) is not None and number(name) > number(anchor)+1, "Page Down did not advance beyond one row")
    else:
        check(number(name) is not None and name not in first["titles"], "No distant numbered chat after End and Up")
        if case == "end-up":
            info["nextPeerFullAfterEnd"] = any(number(row) == number(name)+1 for row in end["full"])


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("source", "app", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--chats", type=int, default=100)
    parser.add_argument("--strict", choices=["0", "1"], default="0")
    parser.add_argument("--fast", action="store_true", help="Also test consecutive keys 60 ms apart")
    parser.add_argument("--require-visible", action="store_true", help="Fail for a partial or missing target")
    args = parser.parse_args()
    check(30 <= args.chats <= 500, "Use 30 to 500 numbered peers")
    source, app, out = args.source.resolve(), args.app.resolve(), args.output.resolve()
    check(app.name == "Telegram" and os.access(app, os.X_OK), "Expected executable Telegram")
    fixtures = base.tools(source).fixtures
    out.mkdir(parents=True, exist_ok=False)
    cases = {}
    summary = dict(app=panel.sha(app), loom=panel.sha(app.parent/"libloom_gpui.so"), chats=args.chats,
                   strict=args.strict, cases=cases, verdict="inconclusive")
    with tempfile.TemporaryDirectory(prefix="list-edges-") as root:
        seed = Path(root)/"input"
        fixtures.media(seed)
        check(not (seed/"stress.json").exists(), "Expected plain media only")
        for name in CASES + (FAST if args.fast else ()):
            home = Path(root)/("run-"+name)
            home.mkdir(mode=0o700)
            try:
                data = cap.run_one(home, dict(case=name, app=str(app), source=str(source), seed=str(seed),
                                              out=str(out/name), chats=30 if name=="short-end" else args.chats, strict=args.strict))
            except Exception as exc:
                data = dict(errors=[str(exc)[:155]])
            cases[name] = data
            panel.save(out/"summary.json", summary)
            print(name, data.get("openedTitle"), data.get("visibility"), data["errors"], flush=True)
    if not any(case["errors"] for case in cases.values()):
        summary["verdict"] = "visible" if all(case["beforeEnterClear"] for case in cases.values()) else "review"
        summary["endMoved"] = all(cases[name]["endViewportChanged"] for name in ("end-home", "end-up"))
    panel.save(out/"summary.json", summary)
    check(summary["verdict"] != "inconclusive", "Inspect summary.json and the saved controls")
    if args.require_visible:
        check(summary["verdict"] == "visible" and summary["endMoved"], "Missing full reveal or no movement after End")


if __name__ == "__main__":
    os.umask(0o077)
    check(sys.platform == "linux" and os.getuid() != 0, "Unprivileged Linux only")
    cap.offline()
    if sys.argv[1:2] == ["--one"]:
        base.experiment = experiment
        base.one(json.loads(sys.argv[2]))
    else:
        run()
