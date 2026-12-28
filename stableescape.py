"""Check #6518 on two visits to Message Lab in the same Linux --sample process.

Run alongside stripcycle.py in a fresh Xvfb and dbus-run-session, once per build.
    PHASE=before python3 -Bu stableescape.py /path/to/Telegram /tmp/before-escape
    PHASE=after  python3 -Bu stableescape.py /path/to/Telegram /tmp/after-escape
    python3 -B stableescape.py --compare /tmp/before-escape /tmp/after-escape
"""
import json
import os
import subprocess as sp
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path


CHAT = "Message Lab"
EMPTY = "Select a chat to start messaging"
PREVIEW = "Thanks, see the list"
NEIGHBOR = "Lab Channel"


def snapshot(ui, pid):
    """Keep row identity separate from the identically named conversation header."""
    ax = ui.Atspi
    desktop = ax.get_desktop(0)
    nodes, targets = [], []
    for i in range(desktop.get_child_count()):
        app = desktop.get_child_at_index(i)
        if not app or app.get_process_id() != pid:
            continue
        app.clear_cache()
        for node in ui.walk(app):
            node.clear_cache()
            role = node.get_role_name()
            if role not in ("push button", "entry", "frame", "label", "page tab list", "radio button"):
                continue
            name = node.get_name() or ""
            if role == "label" and name != EMPTY:
                continue
            if role == "push button" and not name.startswith((CHAT + ",", NEIGHBOR + ",")):
                continue
            box = node.get_component_iface()
            b = box.get_extents(ax.CoordType.WINDOW) if box else None
            states = node.get_state_set()
            info = dict(name=name, role=role, box=[b.x, b.y, b.width, b.height] if b else [0]*4,
                        selected=states.contains(ax.StateType.SELECTED), focus=states.contains(ax.StateType.FOCUSED))
            nodes.append(info)
            if role == "push button" and name.startswith(CHAT + ",") and PREVIEW in name and min(info["box"][2:]) > 0:
                targets.append(node)
        break
    return nodes, targets


def state(nodes, opened):
    visible = [n for n in nodes if min(n["box"][2:]) > 0]
    rows = [n for n in visible if n["role"] == "push button"]
    target = [n for n in rows if n["name"].startswith(CHAT + ",") and PREVIEW in n["name"]]
    control = [n for n in rows if n["name"].startswith(NEIGHBOR + ",")]
    frames = [n["name"] for n in visible if n["role"] == "frame"]
    empty = any(n["role"] == "label" and n["name"] == EMPTY for n in visible)
    search = [n for n in visible if n["role"] == "entry" and n["name"].startswith("Search")]
    filters = any(n["role"] == "page tab list" and n["name"] == "Search Filters" for n in nodes)
    if len(target) != 1 or len(control) != 1 or len(search) != 1 or search[0]["focus"] or filters:
        return None
    if frames != ([CHAT] if opened else ["Telegram"]) or empty == opened:
        return None
    composers = [n for n in visible if n["role"] == "entry" and n["name"] == "Write a message..."]
    if opened and (len(composers) != 1 or not composers[0]["focus"]) or not opened and composers:
        return None
    return dict(frame=frames[0], empty=empty, row=target[0], neighbor=control[0])


def capture(ui, pid, window, label, opened=False):
    """Require the same complete view twice, separated by at least 800 ms."""
    start = time.monotonic()
    last, nodes, since, reads = None, [], start, []

    def read():
        nonlocal last, nodes, since
        began = time.monotonic()
        try:
            nodes, _ = snapshot(ui, pid)
        except ui.GLib.Error as error:
            last = None
            reads.append(dict(ms=round(1000 * (time.monotonic() - start)), error=str(error)[:160]))
            return
        now = state(nodes, opened)
        ended = time.monotonic()
        if now != last:
            last, since = now, ended
        reads.append(dict(ms=round(1000 * (ended - start)), read_ms=round(1000 * (ended - began)),
                          frames=[n["name"] for n in nodes if n["role"] == "frame"],
                          focused=[n["name"] for n in nodes if n["focus"]],
                          valid=bool(now), stable_ms=round(1000 * (ended - since)) if now else 0))
        if now and ended - since >= .8:
            return now

    try:
        result = ui.wait(read, "unexpected chat or search state at " + label, 45 if opened else 20)
    finally:
        (ui.out / (label + ".reads.json")).write_text(json.dumps(reads, indent=2, ensure_ascii=False))
        (ui.out / (label + ".json")).write_text(json.dumps(nodes, indent=2, ensure_ascii=False))
        ensure_active(ui, pid, window, label)
        ui.run("import", "-silent", "-window", window, str(ui.out / (label + ".png")))
    first = next(sample["ms"] for sample in reads if sample.get("valid"))
    ui.log("chat", label=label, first_valid_ms=first, last_read=reads[-1], samples=len(reads), **result)
    return result


def ensure_active(ui, pid, window, label):
    if (ui.run("xdotool", "getactivewindow") != window or
            ui.run("xdotool", "getwindowpid", window, optional=True) != str(pid)):
        raise RuntimeError("sample lost foreground at " + label)


def open_chat(ui, pid, window, expected):
    nodes, targets = snapshot(ui, pid)
    ensure_active(ui, pid, window, "row activation")
    if len(targets) != 1 or state(nodes, False) != expected:
        raise RuntimeError("the visible chat list changed before activation")
    action = targets[0].get_action_iface()
    names = [ui.Atspi.Action.get_action_name(action, i) for i in range(ui.Atspi.Action.get_n_actions(action))] if action else []
    if names.count("click") != 1 or not ui.Atspi.Action.do_action(action, names.index("click")):
        raise RuntimeError(f"could not activate {CHAT} via AT-SPI: {names}")
    ui.log("activate", target=expected["row"]["name"], action="click")


def pixels(image, box):
    # AT-SPI bounds are only used for reading the screenshot. Exclude the avatar
    # and rounded edges. The large flat fill is robust to glyph and clock changes.
    x, y, width, height = box
    if min(x, y) < 0 or width < 100 or height < 30:
        raise RuntimeError(f"invalid row bounds {box}")
    left = width // 4
    w, h = width - left - 8, height - 12
    crop = f"{w}x{h}+{x + left}+{y + 6}"
    rgb = sp.check_output(["convert", str(image), "-crop", crop, "+repage", "-alpha", "off",
                           "-depth", "8", "rgb:-"], timeout=10)
    if len(rgb) != 3*w*h:
        raise RuntimeError(f"clipped row in {image}")
    return list(zip(rgb[0::3], rgb[1::3], rgb[2::3]))


def distance(a, b):
    return max(abs(x-y) for x, y in zip(a, b))


def background(samples):
    (color, count), = Counter(samples).most_common(1)
    return color, round(count / len(samples), 4)


def visual(rows, controls):
    colors, coverage = zip(*(background(sample) for sample in rows))
    neighbors = [background(sample)[0] for sample in controls]
    idle, active, closed = colors
    # Calibrate on pixels known to change from idle fill to the open fill.
    mask = [z for x, y, z in zip(*rows) if distance(x, idle) <= 5 and distance(y, active) <= 5]
    restored = sum(distance(z, idle) <= 8 for z in mask) / max(1, len(mask))
    retained = sum(distance(z, active) <= 8 for z in mask) / max(1, len(mask))
    match = (min(coverage) >= .4 and distance(idle, active) >= 48 and distance(idle, closed) <= 8
             and max(distance(idle, c) for c in neighbors) <= 8
             and len(mask) >= .4 * len(rows[0]) and restored >= .95 and retained <= .01)
    return dict(rgb=colors, neighbor_rgb=neighbors, coverage=coverage, mask_pixels=len(mask),
                restored=round(restored, 4), retained=round(retained, 4), match=match)


def visit(ui, pid, window, case):
    labels = [case + "-" + key for key in ("list", "open", "closed")]
    start = capture(ui, pid, window, labels[0])
    open_chat(ui, pid, window, start)
    active = capture(ui, pid, window, labels[1], opened=True)
    ensure_active(ui, pid, window, "before Escape")
    ui.press(window, "Escape")
    end = capture(ui, pid, window, labels[2])
    states = [start, active, end]
    selected = [s["row"]["selected"] for s in states]
    control = [s["neighbor"]["selected"] for s in states]
    images = [ui.out / (label + ".png") for label in labels]
    for key in ("row", "neighbor"):
        if any(s[key]["box"] != start[key]["box"] for s in states):
            raise RuntimeError(f"{case}: {key} moved between pictures")
    result = visual(*[[pixels(image, start[key]["box"]) for image in images] for key in ("row", "neighbor")])
    x, y, w, h = start["row"]["box"]
    ui.run("convert", *(str(image) for image in images), "-crop", f"{w}x{h}+{x}+{y}", "+repage",
           "-append", "-strip", str(ui.out / (case + "-rows.png")))
    ok = selected == [False, True, False] and not any(control) and result["match"]
    return dict(case=case, selected=selected, neighbor_selected=control, visual=result, match=ok)


def exercise(ui, pid, window, report):
    report["visits"].append(visit(ui, pid, window, "direct"))
    for label, key in [("search", "Tab"), ("channels", "Tab"), ("reverse", "shift+Tab")]:
        ensure_active(ui, pid, window, label)
        ui.press(window, key)
        step = ui.observe(pid, window, label)
        if not step["visible"] or not step["focus"]:
            raise RuntimeError(f"filter lost visibility or search focus at {label}")
        report["filters"].append(step["selected"])
    ensure_active(ui, pid, window, "close search")
    ui.press(window, "Escape")
    # The second visit starts only after the search strip and focus have gone.
    report["visits"].append(visit(ui, pid, window, "after-search"))
    expected = ["Chats", "Channels", "Apps" if report["phase"] == "before" else "Chats"]
    report["match"] = report["filters"] == expected and all(v["match"] for v in report["visits"])


def main():
    if len(sys.argv) == 4 and sys.argv[1] == "--compare":
        reports = [json.loads((Path(arg) / "escape.json").read_text()) for arg in sys.argv[2:]]
        for report in reports:
            print(report["phase"], report["filters"], [(v["case"], v["selected"], v["visual"]["retained"])
                                                       for v in report["visits"]], "pass" if report["match"] else "FAIL")
        return [r["phase"] for r in reports] == ["before", "after"] and all(r["match"] for r in reports)
    phase = os.environ.get("PHASE")
    if len(sys.argv) != 3 or phase not in ("before", "after"):
        raise SystemExit(__doc__)
    out = Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        raise SystemExit("use a new, empty output directory")
    import stripcycle as ui
    report = dict(phase=phase, chat=CHAT, skin="fresh profile default", filters=[], visits=[], match=False,
                  sha256=sp.check_output(["sha256sum", str(ui.exe)], text=True).split()[0])
    # stripcycle owns the exact same launch, initial view, bus and teardown.
    ui.measure = lambda pid, window: exercise(ui, pid, window, report)
    wm = sp.Popen(["openbox", "--sm-disable"], stdout=sp.DEVNULL, stderr=sp.DEVNULL)
    try:
        with tempfile.TemporaryDirectory(prefix="telegram-escape-") as home:
            ui.sample(Path(home))
    except Exception as error:
        report.update(match=False, error=str(error))
        raise
    finally:
        (ui.out / "escape.json").write_text(json.dumps(report, indent=2) + "\n")
        ui.log("escape", **report)
        wm.terminate()
        wm.wait(5)
    return report["match"]


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
