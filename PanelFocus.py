#!/usr/bin/python3
"""Offline visible-window comparison for the two sample bundles of run 52514802211.

Run as the runner user inside unshare --net. Put Capture.py beside this file.
PanelFocus.py SOURCE A/Telegram B/Telegram NEW_OUTPUT [--order ABBA] [--seconds 10]
Uses Ubuntu python3-xlib, python3-psutil, python3-pil, python3-gi, gir1.2-atspi-2.0,
at-spi2-core, dbus-x11, openbox, xauth, xvfb, xdotool, x11-utils and ffmpeg.
"""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import statistics
import subprocess
import sys
import tempfile
import time

sys.dont_write_bytecode = True
import Capture as cap
from Capture import check

# Reuse the private Xvfb/dbus launcher and X11 ownership checks. Only the child
# entry point and client area differ. This width fits the 358 px trailing pane.
cap.SCRIPT = Path(__file__).resolve()
cap.SIZE = W, H = (1160, 800)
COUNT = 300
CHANNEL = "Stress Channel"
PACK = "Lab Emoji"
PHASES = ("idle", "picker", "scroll", "history")
TIMES = (0, .173, .381, .634, .879, 1.063, 1.285, 1.599, 1.825, 2.071, 2.33)


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def seed_rows(fixtures):
    # One plain preview in the left rail so it cannot animate in the idle run.
    rows = fixtures.history(COUNT - 1, only=("custom",)) + fixtures.history(1, only=("code",))
    check(len(rows) == COUNT and rows[-1]["text"].startswith("struct Orbit"), "Wrong preview")
    for row in rows[:-1]:
        entities = row.get("entities", [])
        check(len(entities) == 32 and all(e.get("f") == 8820001 and e.get("_rawValue") == 18
                                       for e in entities), "Expected custom emoji entities")
    return rows


def pixels(win, box):
    x, y, w, h = box
    check(0 <= x < x+w <= W and 0 <= y < y+h <= H and win.sized(), "Bad sample geometry")
    shot = win.win.get_image(x, y, w, h, win.x.ZPixmap, 0xffffffff)
    check(shot and len(shot.data) == w*h*4, "Missing X11 pixels")
    return shot.data


def picture(path, raw, size=(W, H), limit=760):
    from PIL import Image
    image = Image.frombytes("RGB", size, raw, "raw", "BGRX")
    image.thumbnail((limit, limit))
    image.save(path)


def changed(a, b):
    # Count changed RGB pixels, ignoring the unused X11 alpha byte.
    check(len(a) == len(b), "Different sample sizes")
    if a == b:
        return 0
    bits = int.from_bytes(a, "little") ^ int.from_bytes(b, "little")
    diff = (bits | (bits >> 8) | (bits >> 16)).to_bytes(len(a), "little")[::4]
    return len(diff) - diff.count(0)


def mask(raw, bands):
    # BGRX ranges from tools/stress-chat/fixtures.py's 30 fps sticker.tgs.
    # Keep one byte per pixel. The bitwise AND avoids a Python loop over the window.
    flags = -1
    for i, (low, high) in enumerate(bands):
        lut = bytes(int(low <= v <= high) for v in range(256))
        flags &= int.from_bytes(raw[i::4].translate(lut), "little")
    return {match.start() for match in re.finditer(b"\x01", flags.to_bytes(len(raw)//4, "little"))}


def orbits(raw, width):
    """Blue discs with an orange satellite. Position identifies a cell, angle its frame."""
    blues = mask(raw, ((204, 255), (152, 208), (8, 74)))
    oranges = mask(raw, ((22, 99), (87, 161), (218, 255)))
    marks = []
    while blues:
        group = [blues.pop()]
        for p in group:
            for q in (p-1, p+1, p-width, p+width):
                if q in blues:
                    group.append(q)
                    blues.remove(q)
        if not 9 <= len(group) <= 460:
            continue
        xs, ys = zip(*((p % width, p // width) for p in group))
        diameter = max(xs) - min(xs) + 1
        if not 4 <= diameter <= 24 or abs((max(ys)-min(ys)+1) - diameter) > 3:
            continue
        x, y = (max(xs)+min(xs))//2, (max(ys)+min(ys))//2
        radius = math.ceil(diameter*1.16)
        offsets = [(u-x, v-y) for v in range(max(y-radius, 0), y+radius+1)
                   for u in range(max(x-radius, 0), min(x+radius+1, width))
                   if v*width+u in oranges]
        if len(offsets) < 2:
            continue
        dx, dy = (sum(a)/len(offsets) for a in zip(*offsets))
        if .26*diameter < math.hypot(dx, dy) < 1.25*diameter:
            marks.append((x, y, round(math.atan2(dy, dx), 3)))
    return sorted(marks, key=lambda m: (m[1], m[0]))


def motion(frames, width):
    tracks = [orbits(raw, width) for raw in frames]
    live = []
    # The first topic frame often precedes the asynchronous file decode.
    for x, y, _ in max(tracks, key=len):
        angles = [a for marks in tracks for u, v, a in marks if abs(x-u) <= 2 and abs(y-v) <= 2]
        if len(angles) >= max(3, len(tracks)*.6) and len({round(a*2) for a in angles}) >= 3:
            live.append((x, y))
    widest = max((sum(abs(y-v) <= 2 for _, v in live) for _, y in live), default=0)
    return dict(counts=[len(row) for row in tracks], moving=len(live), widest_row=widest, sample=live[:16])


def burst(win, box, out, name, schedule=TIMES):
    frames, stamps = [], []
    start = time.monotonic()
    for dt in schedule:
        time.sleep(max(0, start+dt-time.monotonic()))
        frames.append(pixels(win, box))
        stamps.append(round(time.monotonic()-start, 3))
    info = motion(frames, box[2])
    info.update(box=box, seconds=stamps)
    if info["sample"]:
        from PIL import Image
        x, y = info["sample"][0]
        strip = Image.new("RGB", (44*len(frames), 44))
        for i, raw in enumerate(frames):
            image = Image.frombytes("RGB", box[2:], raw, "raw", "BGRX")
            strip.paste(image.crop((x-22, y-22, x+22, y+22)), (44*i, 0))
        strip.save(out / (name+"-motion.png"))
    return info


def enable():
    global Atspi, GLib
    import gi
    gi.require_version("Atspi", "2.0")
    from gi.repository import Atspi, Gio, GLib
    bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    def call(method, args):
        return bus.call_sync("org.a11y.Bus", "/org/a11y/bus", "org.freedesktop.DBus.Properties",
                             method, args, None, 0, 5000, None)
    for prop, value in (("ScreenReaderEnabled", False), ("IsEnabled", True)):
        call("Set", GLib.Variant("(ssv)", ("org.a11y.Status", prop, GLib.Variant("b", value))))
    check(call("Get", GLib.Variant("(ss)", ("org.a11y.Status", "IsEnabled"))).unpack()[0],
          "AT-SPI bus disabled")
    Atspi.init()


def inspect(pid):
    # Never inspect any other application's accessible contents. Only these
    # in-memory labels from the isolated sample are used for named actions.
    for _ in range(64):
        if not GLib.MainContext.default().iteration(False):
            break
    nodes = []
    def visit(node):
        role = node.get_role_name()
        if role in ("push button", "radio button", "toggle button", "tab", "page tab", "panel", "frame"):
            comp = node.get_component_iface()
            if comp:
                b = comp.get_extents(Atspi.CoordType.WINDOW)
                if b.width > 0 and b.height > 0 and b.x < W and b.y < H and b.x+b.width > 0 and b.y+b.height > 0:
                    nodes.append((role, (node.get_name() or "")[:192], (b.x, b.y, b.width, b.height), node))
        for i in range(node.get_child_count()):
            child = node.get_child_at_index(i)
            if child:
                visit(child)
    root = Atspi.get_desktop(0)
    for i in range(root.get_child_count()):
        app = root.get_child_at_index(i)
        if app and app.get_process_id() == pid:
            app.clear_cache()
            visit(app)
            break
    return nodes


def observe(pid, fn, seconds=8):
    end = time.monotonic()+seconds
    while time.monotonic() < end:
        try:
            match = fn(inspect(pid))
            if match:
                return match
        except GLib.Error:
            pass
        time.sleep(.17)
    return None


def single(nodes, predicate):
    found = [n for n in nodes if predicate(*n[:3])]
    return found[0] if len(found) == 1 else None


def toggle(nodes):
    return single(nodes, lambda r, n, b: r == "push button" and n in ("Emoji", "Stickers")
                  and b[0] > W//2 and b[1] > H-80 and b[2] >= 35 and b[3] >= 35)


def channel_row(nodes):
    return single(nodes, lambda r, n, b: r == "push button" and n.startswith(CHANNEL+",") and b[0] < 30)


def pack_tab(nodes):
    return single(nodes, lambda r, n, b: r in ("radio button", "toggle button", "page tab", "push button")
                  and n.casefold() == PACK.casefold() and b[2] <= 65)


def active(win):
    check(cap.command("xdotool", "getactivewindow") == win.wid and
          cap.command("xdotool", "getwindowpid", win.wid) == win.pid, "Lost private window")


def press(win, node, label):
    active(win)
    check(node is not None, "Missing unique target "+label)
    a = node[3].get_action_iface()
    names = [Atspi.Action.get_action_name(a, j) for j in range(Atspi.Action.get_n_actions(a))] if a else []
    check(names.count("click") == 1 and Atspi.Action.do_action(a, names.index("click")),
          "AT-SPI did not accept "+label)
    return node[2]


def wheel(win, direction):
    from Xlib.ext import xtest
    # Wheel events only. Every control is activated through its accessible action.
    for kind in (win.x.ButtonPress, win.x.ButtonRelease):
        xtest.fake_input(win.d, kind, direction)
    win.d.flush()


def memory(pid):
    try:
        with open(f"/proc/{pid}/smaps_rollup") as stream:
            for line in stream:
                if line.startswith("Pss:"):
                    return int(line.split()[1])/1024
    except (PermissionError, FileNotFoundError, ProcessLookupError):
        pass
    return None


def sample(proc):
    import psutil
    processes = {}
    for p in (proc, *proc.children(recursive=True)):
        try:
            with p.oneshot():
                t = p.cpu_times()
                ident = f"{p.pid}@{p.create_time():.2f}"
                try:
                    name = Path(p.exe()).name
                except psutil.AccessDenied:
                    name = p.name()
                processes[ident] = dict(pid=p.pid, name=name, cpu=t.user+t.system,
                                        waited=t.children_user+t.children_system,
                                        rss=p.memory_info().rss/(1 << 20), pss=memory(p.pid))
        except psutil.NoSuchProcess:
            check(p.pid != proc.pid, "Telegram exited during measurement")
    fields = Path(f"/proc/{proc.pid}/task/{proc.pid}/stat").read_text().rsplit(")", 1)[1].split()
    main = (int(fields[11])+int(fields[12]))/os.sysconf("SC_CLK_TCK")
    return dict(at=time.monotonic(), main=main, processes=processes)


def summarize(samples):
    start, stop = samples[0], samples[-1]
    seconds = stop["at"]-start["at"]
    def usage(cpu, series):
        def summarize_mem(key):
            readings = [row[key] for row in series]
            if None in readings:
                return None, None, None
            return tuple(round(v, 2) for v in (statistics.median(readings), max(readings), readings[-1]))
        rss, peak_rss, end_rss = summarize_mem("rss")
        pss, peak_pss, end_pss = summarize_mem("pss")
        return dict(cpu_seconds=round(cpu, 4), cpu_pct=round(100*cpu/seconds, 3),
                    rss=rss, peak_rss=peak_rss, end_rss=end_rss,
                    pss=pss, peak_pss=peak_pss, end_pss=end_pss)
    def total(s):
        rows = list(s["processes"].values())
        # A reaped helper's CPU transfers to its parent on Linux. Summing this
        # counter over the live subtree accounts for such work exactly once.
        return dict(cpu=sum(p["cpu"]+p["waited"] for p in rows),
                    rss=sum(p["rss"] for p in rows),
                    pss=sum(p["pss"] for p in rows) if all(p["pss"] is not None for p in rows) else None)
    totals = [total(s) for s in samples]
    per_process = []
    for ident in sorted({i for s in samples for i in s["processes"]}):
        series = [s["processes"][ident] for s in samples if ident in s["processes"]]
        first = series[0]
        cpu = series[-1]["cpu"]-(first["cpu"] if ident in start["processes"] else 0)
        per_process.append(dict(pid=first["pid"], process=first["name"], observations=len(series),
                                **usage(cpu, series)))
    cpu = totals[-1]["cpu"]-totals[0]["cpu"]
    stable = all(s["processes"].keys() == start["processes"].keys() for s in samples)
    check(cpu >= -.0001, "Process tree changed at a CPU boundary")
    return dict(seconds=round(seconds, 4), main_pct=round(100*(stop["main"]-start["main"])/seconds, 3),
                samples=len(samples), stable_process_set=stable, processes=per_process, total=usage(cpu, totals))


def measure(win, proc, seconds, out, phase, viewport=None, hold=None):
    # AT-SPI is on for both builds. Do not query it, encode images or poll broad
    # regions during the interval. Both picker trials sample a small viewport.
    active(win)
    # Transient focus/overlay events while the picker was being opened belong
    # to setup. The owner, mapping and new events are checked for every trial.
    win.d.sync()
    while win.d.pending_events():
        win.d.next_event()
    check(win.sized() and win.win.get_attributes().map_state == win.x.IsViewable, "Lost sample surface")
    win.previous = None
    win.gaps.clear()
    frames, stamps, lateness = [], [], []
    anchor = (360, H-207, 240, 132)
    before = pixels(win, anchor) if viewport else None
    samples = [sample(proc)]
    start = samples[0]["at"]
    damage = 0
    for tick in range(seconds*10):
        if viewport:
            # One second up followed by one second down. End each pair at the pack.
            due = start+tick*.1
            lateness.append(max(0, time.monotonic()-due))
            wheel(win, 4 if tick//10 % 2 == 0 else 5)
        damage += win.until(start+(tick+1)*.1) or 0
        if (viewport or hold) and tick % 2 == 1:
            frames.append(pixels(win, viewport or hold[0]))
            stamps.append(round(time.monotonic()-start, 3))
        if (tick+1) % 10 == 0:
            samples.append(sample(proc))
    stats = summarize(samples)
    stats.update(damage_rectangles=damage if win.valid else None, damage_timestamps=1+len(win.gaps) if damage else 0)
    if hold:
        box, centers = hold
        info = tracks_at(frames, box, centers)
        info.update(box=box, seconds=stamps)
        mid = len(frames)//2
        info["halves"] = [tracks_at(half, box, centers) for half in (frames[:mid], frames[mid:])]
        contact(out, "picker-measured", frames, box, info["centers"])
        stats["cells"] = info
    if viewport:
        after = pixels(win, anchor)
        visible = [quad(orbits(frame, viewport[2]), viewport) for frame in frames]
        counts = [len(row or []) for row in visible]
        differences = [changed(a, b) for a, b in zip(frames, frames[1:])]
        stats.update(scroll=dict(wheel_events=len(lateness), late_50ms=sum(t > .05 for t in lateness),
                                 viewport=viewport, seconds=stamps, visible_orbits=counts,
                                 first_cell_xy=[r[0] if r else None for r in visible],
                                 changed_pixels=differences, anchor=anchor, anchor_changes=changed(before, after)))
        for label, fn in (("away", min), ("return", max)):
            i = counts.index(fn(counts))
            picture(out / ("scroll-"+label+".png"), frames[i], viewport[2:])
    active(win)
    print(phase, stats["total"], "stable", stats["stable_process_set"], flush=True)
    return stats


def fail_if(result, condition, why):
    if condition:
        result["errors"].append(why)


def idle(win, proc, seconds, out, result):
    # The topic title should finish two loops after opening. Sample both the
    # initial playback and the full window at rest, including the preview rail.
    box = (300, 0, 100, 72)
    proof = result["proof"]
    proof["title"] = burst(win, box, out, "title", tuple(i*.214 for i in range(25)))
    time.sleep(.8)
    base = win.pixels(H)
    picture(out/"idle.png", base)
    diffs = []
    for delay in (.19, .37, .51, .28, .42):
        time.sleep(delay)
        diffs.append(changed(base, win.pixels(H)))
    result["measurements"]["idle"] = measure(win, proc, seconds, out, "idle")
    for delay in (.13, .39, .53):
        time.sleep(delay)
        diffs.append(changed(base, win.pixels(H)))
    proof["idle"] = dict(window_pixel_changes=diffs, equal_to_start=diffs.count(0))
    fail_if(result, proof["title"]["moving"] < 1, "No moving topic icon observed on startup")
    # Allow a minor status/timestamp update, but always expose the raw differences.
    fail_if(result, max(diffs[:5]) > 48 or max(diffs[5:])-min(diffs[5:]) > 48 or max(diffs) > 400,
            "Visible changes during the idle check")


def choose_picker(win, pid, out, proof):
    button = observe(pid, toggle)
    proof["button"] = press(win, button, "composer Emoji")
    time.sleep(.65)
    tab = observe(pid, pack_tab, 2)
    if not tab:
        # An existing choice of Stickers or GIFs can select a different page.
        def emoji_tab(nodes):
            return single(nodes, lambda r, n, b: r in ("radio button", "page tab", "tab")
                          and n.casefold() in ("emoji", "emojis") and b[0] > W//2)
        page = observe(pid, emoji_tab, .6)
        if page:
            proof["emoji_tab"] = press(win, page, "Emoji tab")
        tab = observe(pid, pack_tab, 2)
    if tab:
        proof["pack"] = press(win, tab, PACK)
    else:
        # Some embedded pages do not expose their descendants over AT-SPI.
        # Never activate a guessed cell. Only scroll an opened, visible picker.
        proof["pack"] = None
    time.sleep(1.1)
    picture(out/"picker-open.png", win.pixels(H))


def move(win, x, y):
    active(win)
    subprocess.run(["xdotool", "mousemove", "--window", win.wid, str(x), str(y)], check=True, timeout=4)
    pointer = win.win.query_pointer()
    check(abs(pointer.win_x-x) <= 2 and abs(pointer.win_y-y) <= 2, "Pointer did not reach sample grid")


# The installed Lab Emoji pack is the last four-button row in a 350 px pane.
# Distinguish it both from the Unicode flags above it and from the animated tab
# at y=31. Positions come from the live tree and the rendered pixels, never a click.
PICKER = (W-370, 80, 352, H-140)
FACES = ("😀", "🎂", "👍", "🔥")


def aligned(points):
    if len(points) != 4:
        return False
    xs, ys = zip(*points)
    steps = [b-a for a, b in zip(xs, xs[1:])]
    return max(ys)-min(ys) <= 3 and min(steps) >= 36 and max(steps) <= 47 and max(steps)-min(steps) <= 3


def named_row(nodes):
    seen = [(name.replace("\ufe0f", ""), (x+w//2, y+h//2)) for role, name, (x, y, w, h), _ in nodes
            if role == "push button" and W-370 <= x < W-12 and 96 < y < H-80
            and 34 <= w <= 49 and 30 <= h <= 38]
    for name, first in seen:
        if name != FACES[0]:
            continue
        row = sorted([(p, s) for s, p in seen if abs(p[1]-first[1]) <= 3 and s in FACES])
        centers = [p for p, _ in row]
        if tuple(s for _, s in row) == FACES and aligned(centers):
            return centers
    return None


def quad(marks, box):
    # A stationary four-cell row has three equal gaps, not just four blue pixels.
    for _, y, _ in marks:
        row = sorted((box[0]+u, box[1]+v) for u, v, _ in marks if abs(v-y) <= 3)
        if aligned(row) and W-359 < row[0][0] < W-290:
            return row
    return None


def same_row(a, b, tol=4):
    return bool(a and b and len(a) == len(b) == 4 and
                all(abs(x-u) <= tol and abs(y-v) <= tol for (x, y), (u, v) in zip(a, b)))


def tracks_at(frames, box, centers):
    # The first/last frames can be blank. Keep missing frames in the denominator
    # and demand at least three angular positions per *fixed* cell.
    tracks = [orbits(raw, box[2]) for raw in frames]
    rows = [quad(m, box) for m in tracks]
    found = [r for r in rows if r]
    if not centers and found:
        centers = max(found, key=lambda a: sum(same_row(a, r, 2) for r in found))
    coverage, counts = [], []
    for x, y in centers or []:
        angles = []
        for marks in tracks:
            a = next((a for u, v, a in marks
                      if abs(box[0]+u-x) <= 4 and abs(box[1]+v-y) <= 4), None)
            if a is not None:
                angles.append(round(a*2))
        coverage.append(len(angles))
        counts.append(len(set(angles)))
    visible = [int(same_row(centers, row)) for row in rows]
    moving = sum(present >= max(3, .6*len(frames)) and angles >= 3
                 for present, angles in zip(coverage, counts))
    return dict(centers=centers, moving=moving, visible=visible, per_cell_frames=coverage,
                per_cell_angles=counts, simultaneous=sum(visible), frames=len(frames))


def good_row(info):
    return (info["moving"] == 4 and info["simultaneous"] >= .60*info["frames"])


def contact(out, label, frames, box, centers):
    # Keep one small lossless strip even for an empty row. This distinguishes
    # a failed visual matcher from an actually blank pack.
    from PIL import Image
    if not centers:
        picture(out/(label+"-area.png"), frames[-1], box[2:])
        return
    width, height = box[2:]
    x, y = centers[0]
    x, y = max(0, x-box[0]-21), max(0, y-box[1]-22)
    sheet = Image.new("RGB", (172*3, 44*4), "white")
    for slot in range(12):
        i = round((len(frames)-1)*slot/11)
        image = Image.frombytes("RGB", (width, height), frames[i], "raw", "BGRX")
        sheet.paste(image.crop((x, y, x+172, y+44)), (172*(slot%3), 44*(slot//3)))
    sheet.save(out/(label+"-cells.png"))


def probe_row(win, pid, out, label, box=PICKER):
    named = observe(pid, named_row, .52)
    frames, stamps = [], []
    start = time.monotonic()
    for dt in TIMES:
        time.sleep(max(0, start+dt-time.monotonic()))
        frames.append(pixels(win, box))
        stamps.append(round(time.monotonic()-start, 3))
    info = tracks_at(frames, box, named)
    info.update(box=box, seconds=stamps, named=named)
    contact(out, label, frames, box, info["centers"])
    return info


def find_cells(win, pid, proof, baseline, out):
    check(proof.get("pack") and changed(baseline, pixels(win, PICKER)) > 24000,
          "The named Lab Emoji picker did not open")
    def grid_cells(nodes):
        cells = [b for role, name, b, _ in nodes if role == "push button" and b[0] >= W-408
                 and 100 < b[1] < H-104 and 24 <= b[2] <= 62 and 26 <= b[3] <= 44
                 and len(name) <= 10 and any(ord(c) > 127 for c in name)]
        return cells if len(cells) >= 4 else None
    cells = observe(pid, grid_cells, 3)
    check(cells, "No accessible picker grid")
    x = int(statistics.median(a+w/2 for a, _, w, _ in cells))
    y = int(statistics.median(b+h/2 for _, b, _, h in cells))
    proof.update(grid_cells=len(cells), pointer=[x, y], seek=[], preparation_wheel_events=0)
    move(win, x, y)
    last = None
    wrote = False
    # selectPackTab can initially stop among the flags. Scroll in small steps and
    # record the transition, then let the pane settle with no pointer activity.
    for attempt in range(9):
        if attempt:
            for _ in range(3):
                wheel(win, 5)
                proof["preparation_wheel_events"] += 1
                time.sleep(.075)
        samples = []
        for delay in (.05, .095, .155, .205):
            time.sleep(delay)
            raw = pixels(win, PICKER)
            row = quad(orbits(raw, PICKER[2]), PICKER)
            samples.append(row)
            if row:
                last = row
                if not wrote:
                    picture(out/"picker-first-row.png", raw, PICKER[2:])
                    wrote = True
        named = observe(pid, named_row, .3)
        proof["seek"].append(dict(positions=[r[0] if r else None for r in samples], named=named))
        if named or last:
            last = named or last
            break
    proof["first_position"] = last
    picture(out/"picker-reached.png", win.pixels(H))
    proof["before"] = probe_row(win, pid, out, "picker")
    if not good_row(proof["before"]):
        # A remount after the long jump may lose all four images. Move one
        # detent away from the limit. Observe the settled frame again rather
        # than accepting an image caught in the middle of the wheel event.
        proof["initial_probe"] = proof["before"]
        wheel(win, 4)
        time.sleep(.7)
        proof["before"] = probe_row(win, pid, out, "picker-offset")
        proof["offset_wheel_events"] = [4]
        if not good_row(proof["before"]):
            wheel(win, 5)
            time.sleep(.8)
            proof["offset_wheel_events"].append(5)
            proof["offset_probe"] = proof["before"]
            proof["before"] = probe_row(win, pid, out, "picker-bottom")
    # Never infer movement from a named row. If rendering failed, retain the
    # measured cost of that state and its screenshots, but fail the comparison.
    row = proof["before"]["centers"] or last
    proof["pack_row"] = row
    if row:
        cx, cy = row[0]
        return (max(0, min(cx-22, W-320)), max(80, min(cy-140, H-194)), 320, 190)
    return (PICKER[0], H-258, 352, 200)


def panel(win, proc, seconds, out, result):
    pid = proc.pid
    proof = result["proof"]["picker"] = {}
    measured = result["measurements"]
    baseline = pixels(win, PICKER)
    choose_picker(win, pid, out, proof)
    viewport = find_cells(win, pid, proof, baseline, out)
    picture(out/"picker.png", win.pixels(H))
    fail_if(result, not good_row(proof["before"]), "Four moving Lab Emoji cells were not sustained at rest")
    measured["picker"] = measure(win, proc, seconds, out, "picker", hold=(viewport, proof["pack_row"]))
    held = measured["picker"]["cells"]
    fail_if(result, not good_row(held) or any(not good_row(h) for h in held["halves"]),
            "Animated pack not maintained during both halves of the picker CPU window")
    measured["scroll"] = measure(win, proc, seconds, out, "scroll", viewport)
    time.sleep(.8)
    scroll = measured["scroll"]["scroll"]
    counts = scroll["visible_orbits"]
    cycles = [counts[i:i+10] for i in range(0, len(counts), 10)]
    scroll["confirmed_round_trips"] = sum(min(c[:5]) == 0 and max(c[5:]) == 4 for c in cycles)
    fail_if(result, scroll["confirmed_round_trips"] < 2 or
            sum(v > 800 for v in scroll["changed_pixels"]) < seconds//2,
            "No repeated displacement and return of the rendered picker rows")
    fail_if(result, scroll["anchor_changes"] > 160, "History moved together with picker")
    fail_if(result, scroll["late_50ms"] > seconds, "Wheel schedule was not sustained")
    picture(out/"returned.png", win.pixels(H))
    proof["after"] = probe_row(win, pid, out, "return")
    fail_if(result, not good_row(proof["after"]) or not same_row(proof["pack_row"], proof["after"]["centers"]),
            "Four moving cells did not return to their starting positions")


def close_panel(win, pid, proof):
    # A sidebar moves the original input button left. A popover keeps it at the
    # old location. Do not send Escape if the open action was never observed.
    if "button" not in proof:
        return
    button = observe(pid, toggle, 1)
    if button and proof["button"][0] - button[2][0] > 200:
        press(win, button, "close sidebar")
    elif proof.get("pack") or proof.get("pack_row") or observe(pid, pack_tab, .45):
        active(win)
        subprocess.run(["xdotool", "key", "--clearmodifiers", "Escape"], check=True, timeout=5)
    time.sleep(.65)
    move(win, 280, 45)


def history(win, proc, seconds, out, result):
    pid = proc.pid
    proof = result["proof"]["history"] = {}
    proof["row"] = press(win, observe(pid, channel_row), "Stress Channel row")
    def visible(nodes):
        title = any((r == "frame" or r == "push button" and b[0] > 280 and b[1] < 80)
                    and n.startswith(CHANNEL) for r, n, b, _ in nodes)
        return title and not pack_tab(nodes)
    check(observe(pid, visible, 15), "Stress Channel did not replace Guidance")
    proof["channel_header"] = True
    body = (310, 76, W-320, H-139)
    deadline = time.monotonic()+7
    while time.monotonic() < deadline and len(orbits(pixels(win, body), body[2])) < 10:
        time.sleep(.25)
    time.sleep(1)
    picture(out/"history.png", win.pixels(H))
    proof["before"] = burst(win, body, out, "history")
    result["measurements"]["history"] = measure(win, proc, seconds, out, "history")
    proof["after"] = burst(win, body, out, "history-end", TIMES[:6])
    for key in ("before", "after"):
        m = proof[key]
        # A few animated reactions are not evidence of animated message bodies.
        fail_if(result, m["moving"] < 10 or m["widest_row"] < 6,
                "Insufficient inline emoji motion "+key+" history measurement")
    check(observe(pid, visible), "Lost channel while measuring")


def mapped(pid, app):
    paths = {Path(row.split(maxsplit=5)[5]) for row in Path(f"/proc/{pid}/maps").read_text().splitlines()
             if row.endswith("/libloom_gpui.so")}
    check(len(paths) == 1 and next(iter(paths)).samefile(app.parent/"libloom_gpui.so"),
          "Unexpected Loom shared library")


def one(spec):
    import psutil
    cache = Path.home()
    check(Path.cwd() == cache and cache.name.startswith("run-") and os.environ.get("DISPLAY"),
          "Expected private Xvfb home")
    os.environ["STRESS_CHAT_CACHE"] = str(cache)
    launcher = cap.load_tools(spec["source"])
    launcher.SEED = Path(spec["seed"])
    profile, home, peer, env = launcher.isolated(
        argparse.Namespace(channel=False, count=COUNT, night=False, action="check"), 0)
    check(home.is_relative_to(cache) and peer == cap.PEER and profile.startswith("stress-"),
          "Bad isolated profile")
    app, out = Path(spec["app"]), Path(spec["out"])
    out.mkdir()
    log, fallback = cache/"app.log", cache/"fallback.log"
    env.update(TG_SAMPLE_HEADERS="topic", TG_SAMPLE_TINT="0", TG_RUST_ONLY=spec["strict"],
               TG_RUST_UI_FALLBACK=str(fallback), LD_LIBRARY_PATH=str(app.parent), LOOM_TIMING_ONLY="1")
    check("TG_HEADER_FIXTURE" not in env and env["TG_OFFLINE_SEED_STRESS_RATE"] == "0",
          "Unexpected fixture override")
    cmd = launcher.desktop_command(app, home, profile, peer, False)
    check(cmd[1:] == ["--root", str(home/profile), "--sample", str(launcher.SEED), "--open",
                      "chat.screen", "--peer", str(cap.PEER), "--day"], "Unexpected sample arguments")
    # Give Openbox the final size up front so it can center the whole window.
    cmd.extend(["--size", f"{W},{H}"])
    result = dict(run=spec["run"], side=spec["side"], strict=spec["strict"], errors=[],
                  measurements={}, proof={})
    def finish():
        save(out/"result.json", result)
        save(cache/"sample.json", result)
    with cap.process(["openbox", "--sm-disable"]):
        cap.wait_until(lambda: "window id #" in cap.command("xprop", "-root", "_NET_SUPPORTING_WM_CHECK"),
                       "No window manager")
        enable()
        with log.open("wb") as stream, cap.process(cmd, env, stream) as child:
            cap.verify(child, cmd)
            win = cap.Window(child.pid)
            proc = psutil.Process(child.pid)
            try:
                cap.wait_ready(child, log, lambda: launcher.opened(home/profile, peer), COUNT, 0)
                mapped(child.pid, app)
                result["proof"]["library_verified"] = True
                win.start()
                idle(win, proc, spec["seconds"], out, result)
                with log.open("rb") as lines:
                    check(any(b"HeaderFixture: topic 2" in line for line in lines), "No topic fixture marker")
                result["proof"]["topic_2"] = True
                check(observe(child.pid, channel_row, 12), "Missing seeded channel in the list")
                finish()
                try:
                    panel(win, proc, spec["seconds"], out, result)
                except Exception as exc:
                    result["errors"].append(f"picker: {type(exc).__name__} {str(exc)[:152]}")
                    if child.poll() is None:
                        picture(out/"picker-failure.png", win.pixels(H))
                finish()
                close_panel(win, child.pid, result["proof"]["picker"])
                history(win, proc, spec["seconds"], out, result)
                cap.verify(child, cmd)
                mapped(child.pid, app)
            except Exception as exc:
                result["errors"].append(f"sample: {type(exc).__name__} {str(exc)[:152]}")
                if child.poll() is None:
                    picture(out/"sample-failure.png", win.pixels(H))
            finally:
                result["fallback_lines"] = None
                if fallback.is_file():
                    with fallback.open("rb") as file:
                        result["fallback_lines"] = sum(1 for _ in file)
                finish()


def report(out, info):
    rows = info["runs"]
    lines = ["# Offline emoji load", "",
             "A is the original bundle. B has the header change. AT-SPI is active in both.",
             "CPU is percent of one logical core. Memory is the median of simultaneous samples in MiB.",
             "RSS includes shared pages counted in every process. PSS is blank if any helper denied access.",
             "The JSON includes process details, sampled peaks, wheel timing and visible motion checks.",
             "", "| Run | Phase | Wall s | CPU s | CPU % | Main % | RSS | PSS | Damage events |",
             "|---|---|---:|---:|---:|---:|---:|---:|---:|"]
    problems = []
    def fmt(x):
        return "" if x is None else f"{x:.2f}"
    for row in rows:
        for phase in PHASES:
            v = row["measurements"].get(phase)
            if not v:
                continue
            t = v["total"]
            values = [v["seconds"], t["cpu_seconds"], t["cpu_pct"], v["main_pct"], t["rss"], t["pss"]]
            damage = v.get("damage_rectangles")
            lines.append("| "+row["run"]+" | "+phase+" | "+" | ".join(map(fmt, values))
                         +" | "+("" if damage is None else str(damage))+" |")
        problems += [row["run"]+" "+message for message in row["errors"]]
    ready = len(rows) == len(info["order"]) and not problems
    if ready:
        lines += ["", "## Median of each build across all passes", "",
                  "| Phase | A CPU % | B CPU % | A RSS | B RSS | A PSS | B PSS |",
                  "|---|---:|---:|---:|---:|---:|---:|"]
        info["medians"] = {}
        for phase in PHASES:
            summary = info["medians"][phase] = {}
            for key in ("cpu_pct", "rss", "pss"):
                for side in "AB":
                    seq = [r["measurements"][phase]["total"][key] for r in rows if r["side"] == side]
                    summary[side+"_"+key] = statistics.median(seq) if None not in seq else None
            lines.append("| "+phase+" | "+" | ".join(map(fmt, summary.values()))+" |")
    lines += ["", "## Visible sample checks", "",
              "| Run | Moving title | Moving picker cells | During CPU | Returned | Wheel round trips | Moving in chat |",
              "|---|---:|---:|---:|---:|---:|---:|"]
    for row in rows:
        proof, observed = row.get("proof", {}), row["measurements"]
        picker = proof.get("picker", {})
        values = [proof.get("title", {}).get("moving"),
                  picker.get("before", {}).get("moving"),
                  observed.get("picker", {}).get("cells", {}).get("moving"),
                  picker.get("after", {}).get("moving"),
                  observed.get("scroll", {}).get("scroll", {}).get("confirmed_round_trips"),
                  proof.get("history", {}).get("before", {}).get("moving")]
        lines.append("| "+row["run"]+" | "+" | ".join("" if n is None else str(n) for n in values)+" |")
    if problems:
        lines += ["", "## Incomplete checks", ""]+["- "+p for p in problems]
    info["complete"] = ready
    save(out/"summary.json", info)
    (out/"summary.md").write_text("\n".join(lines)+"\n")


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("source", "before", "after", "out"):
        parser.add_argument(key, type=Path)
    parser.add_argument("--order", choices=("AB", "BA", "ABBA", "BAAB"), default="ABBA")
    parser.add_argument("--seconds", type=int, choices=range(6, 15, 2), default=10)
    parser.add_argument("--strict", action="store_true", help="set TG_RUST_ONLY=1 in both processes")
    args = parser.parse_args()
    cap.offline()
    source, out = args.source.resolve(), args.out.resolve()
    launcher = cap.load_tools(source)
    binaries = {"A": args.before.resolve(), "B": args.after.resolve()}
    info = dict(order=args.order, seconds=args.seconds, size=[W, H], count=COUNT, custom_per_row=32,
                custom_rows=COUNT-1, strict=int(args.strict), atspi=True, peer=cap.PEER, builds={}, runs=[])
    for key, app in binaries.items():
        check(app.name == "Telegram" and os.access(app, os.X_OK), "Expected executable Telegram")
        info["builds"][key] = dict(telegram=sha(app), loom=sha(app.parent/"libloom_gpui.so"))
    a, b = info["builds"].values()
    check(a["telegram"] != b["telegram"] and a["loom"] == b["loom"], "Expected distinct binaries with identical Loom")
    out.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="panel-sample-") as root:
        seed = Path(root)/"input"
        launcher.fixtures.prepare(seed, seed_rows(launcher.fixtures))
        info["seed"] = {name: sha(seed/name) for name in ("stress.json", "sticker.tgs")}
        for i, side in enumerate(args.order):
            name = f"{i+1:02d}-{side}"
            home = Path(root)/("run-"+name)
            home.mkdir(mode=0o700)
            spec = dict(run=name, side=side, app=str(binaries[side]), out=str(out/name),
                        seed=str(seed), source=str(source), seconds=args.seconds, strict=str(int(args.strict)))
            print("Starting", name, flush=True)
            check(all(sha(seed/k) == h for k, h in info["seed"].items()), "Seed changed between runs")
            try:
                result = cap.run_one(home, spec)
            except Exception as exc:
                result = dict(run=name, side=side, measurements={}, errors=[])
                if (out/name/"result.json").exists():
                    result = json.loads((out/name/"result.json").read_text())
                result["errors"].append("runner "+str(exc)[:140])
            if set(result["measurements"]) != set(PHASES):
                result["errors"].append("Missing phase measurements")
            print(name, result["errors"] or "complete", flush=True)
            info["runs"].append(result)
            report(out, info)
    check(info["complete"], "Inspect summary.md for incomplete measurements")


if __name__ == "__main__":
    os.umask(0o077)
    check(sys.platform == "linux" and os.getuid() != 0, "Unprivileged Linux only")
    if sys.argv[1:2] == ["--one"]:
        cap.offline()
        one(json.loads(sys.argv[2]))
    else:
        run()
