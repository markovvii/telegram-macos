#!/usr/bin/python3
"""Compare the stock emoji page on its own or in the narrow chat popover.

Keep Capture.py and PanelFocus.py alongside this driver. Use a new output
directory for each surface. Run as the runner user inside unshare --net.
PanelVerify.py SOURCE A/Telegram B/Telegram OUT --surface screen --order AB --seconds 8
PanelVerify.py SOURCE A/Telegram B/Telegram OUT --surface popover --order AB --seconds 8
"""
import argparse
import json
import os
from pathlib import Path
import statistics
import sys
import tempfile
import time

sys.dont_write_bytecode = True
import PanelFocus as p
from Capture import check

cap = p.cap
cap.SCRIPT = Path(__file__).resolve()
PAGE = "entertainment.emojies"


def configure(surface):
    p.W, p.H = cap.SIZE = (900, 640) if surface == "popover" else (1160, 800)
    p.PHASES = ("idle", "picker", "scroll", "history") if surface == "popover" else ("picker", "scroll")


def grid(nodes):
    # Find the longest horizontally contiguous row of ordinary emoji in the
    # actual picker, independently of the position of its header or tab.
    rows = {}
    for role, name, (x, y, w, h), _ in nodes:
        if (role == "push button" and len(name) <= 15 and any(ord(c) > 127 for c in name)
                and 0 <= x < p.W-30 and 56 < y < p.H-72 and 33 <= w <= 54 and 27 <= h <= 43):
            rows.setdefault(y+h//2, set()).add(x+w//2)
    runs = []
    for y, row in rows.items():
        cols = []
        for x in sorted(row):
            if cols and not 36 <= x-cols[-1] <= 47:
                cols = []
            cols.append(x)
            if len(cols) >= 6:
                runs.append((tuple(cols), y))
    if not runs:
        return None
    best = max(len(row) for row, _ in runs)
    visible = [(row, y) for row, y in runs if len(row) == best]
    if len(visible) < 2:
        return None
    xs = [row[0] for row, _ in visible]
    if max(xs)-min(xs) > 3:
        return None
    return dict(first_x=int(statistics.median(xs)), columns=best, rows=len(visible),
                pointer=(int(statistics.median(visible[0][0])), int(statistics.median(y for _, y in visible))))


class Pack:
    def __init__(self, geometry):
        self.x = geometry["first_x"]
        self.box = (max(0, self.x-24), 50, 280, p.H-62)
        check(self.box[0]+self.box[2] <= p.W, "Unusable grid origin")

    def named(self, nodes):
        choices = [(s.replace("\ufe0f", ""), (x+w//2, y+h//2))
                   for role, s, (x, y, w, h), _ in nodes
                   if role == "push button" and 34 <= w <= 49 and 30 <= h <= 38
                   and 54 < y < p.H-42 and s.replace("\ufe0f", "") in p.FACES]
        for face, pos in choices:
            if face == p.FACES[0] and abs(pos[0]-self.x) <= 5:
                row = sorted((point, label) for label, point in choices if abs(pos[1]-point[1]) <= 3)
                points = [point for point, _ in row]
                if tuple(label for _, label in row) == p.FACES and p.aligned(points):
                    return points

    def quad(self, marks, box):
        # Same four physical objects as the sidebar check. Only their origin
        # moves when the page fills the chat column or sits in the popover.
        for _, py, _ in marks:
            row = sorted((box[0]+u, box[1]+v) for u, v, _ in marks if abs(v-py) <= 3)
            if p.aligned(row) and abs(row[0][0]-self.x) <= 5:
                return row

    def reach(self, win, proc, proof, out):
        # Anchor to the actual scroll limit, not the first partly exposed row.
        # One detent at 1160x800 already exceeds the lower margin under the row.
        proof["seek"] = []
        previous = None
        for group in range(10):
            if group:
                for _ in range(3):
                    p.wheel(win, 5)
                    time.sleep(.075)
            time.sleep(.30)
            named = p.observe(proc.pid, self.named, .35)
            raw = p.pixels(win, self.box)
            marks = self.quad(p.orbits(raw, self.box[2]), self.box)
            proof["seek"].append(dict(wheel_events=group*3, named=named, rendered=marks))
            if marks and not (out/"first-visible.png").exists():
                p.picture(out/"first-visible.png", raw, self.box[2:])
            if p.same_row(named, previous):
                return named
            previous = named
        return None


def scroll(win, proc, seconds, out, viewport, start_row):
    # Keep wheel input over the grid. A slightly longer return leg compensates
    # for variable wheel acceleration. Verify travel on every two-second pair.
    p.active(win)
    guard = (14, 100, 196, 124)
    check(viewport[0] > guard[0]+guard[2], "No independent chat-list control region")
    before = p.pixels(win, guard)
    win.d.sync()
    while win.d.pending_events():
        win.d.next_event()
    samples = [p.sample(proc)]
    start = samples[0]["at"]
    frames, stamps, late = [], [], []
    damage = 0
    for tick in range(seconds*10):
        late.append(max(0, time.monotonic()-(start+tick/10)))
        p.wheel(win, 4 if tick % 20 < 8 else 5)
        damage += win.until(start+(tick+1)/10) or 0
        if tick % 2:
            frames.append(p.pixels(win, viewport))
            stamps.append(round(time.monotonic()-start, 3))
        if tick % 10 == 9:
            samples.append(p.sample(proc))
    after = p.pixels(win, guard)
    p.active(win)
    stats = p.summarize(samples)
    rows = [p.quad(p.orbits(frame, viewport[2]), viewport) for frame in frames]
    differences = [p.changed(a, b) for a, b in zip(frames, frames[1:])]
    steps = [rows[i:i+10] for i in range(0, len(rows), 10)]
    trips = sum(any(r is None for r in leg[:4]) and any(p.same_row(r, start_row) for r in leg[4:])
                for leg in steps)
    stats["damage_rectangles"] = damage if win.valid else None
    stats["scroll"] = dict(viewport=viewport, seconds=stamps, changed_pixels=differences,
                           wheel_events=len(late), up_per_pair=8, down_per_pair=12,
                           visible_orbits=[len(row or []) for row in rows],
                           first_cell_xy=[row[0] if row else None for row in rows],
                           anchor=guard, anchor_changes=p.changed(before, after),
                           confirmed_round_trips=trips, late_50ms=sum(t > .05 for t in late))
    for label, test in (("away", lambda r: not r), ("return", lambda r: p.same_row(r, start_row))):
        index = next((i for i, row in enumerate(rows) if test(row)), None)
        if index is not None:
            p.picture(out/("scroll-"+label+".png"), frames[index], viewport[2:])
    return stats


def picker(win, proc, seconds, out, result):
    proof = result["proof"]["picker"] = {}
    if result["surface"] == "popover":
        proof["button"] = p.press(win, p.observe(proc.pid, p.toggle), "composer Emoji")
    time.sleep(.7)
    tab = p.observe(proc.pid, p.pack_tab, 10)
    proof["pack"] = p.press(win, tab, p.PACK)
    time.sleep(1.2)
    p.picture(out/"picker-open.png", win.pixels(p.H))
    geometry = p.observe(proc.pid, grid, 6)
    check(geometry, "No accessible emoji grid")
    proof["grid"] = geometry
    if result["surface"] == "popover":
        check(geometry["columns"] <= 10 and geometry["first_x"] > p.W//2, "Unexpected popover layout")
        button = p.observe(proc.pid, p.toggle, .5)
        check(not button or abs(button[2][0]-proof["button"][0]) < 8, "Unexpected sidebar")
    p.move(win, *geometry["pointer"])
    pack = Pack(geometry)
    # PanelFocus retains all pixel, angle, coverage and process checks. Bind
    # the two position lookups to this surface for this isolated child only.
    p.named_row, p.quad = pack.named, pack.quad
    points = pack.reach(win, proc, proof, out)
    proof["pack_row"] = points
    p.picture(out/"picker.png", win.pixels(p.H))
    proof["before"] = p.probe_row(win, proc.pid, out, "picker", pack.box)
    row = points or proof["before"]["centers"]
    p.fail_if(result, not (points and p.good_row(proof["before"]) and
                          p.same_row(points, proof["before"]["named"])), "No stable named animated pack")
    check(row, "No Lab Emoji row to measure")
    viewport = (pack.box[0], max(50, min(row[0][1]-144, p.H-196)), 280, 192)
    measured = result["measurements"]
    measured["picker"] = p.measure(win, proc, seconds, out, "picker", hold=(viewport, row))
    held = measured["picker"]["cells"]
    p.fail_if(result, not p.good_row(held) or any(not p.good_row(h) for h in held["halves"]),
              "Four moving cells not maintained in both CPU halves")
    measured["scroll"] = scroll(win, proc, seconds, out, viewport, row)
    trace = measured["scroll"]["scroll"]
    p.fail_if(result, trace["confirmed_round_trips"] < 2 or
              sum(d > 800 for d in trace["changed_pixels"]) < seconds//2,
              "No repeated displacement and return of the pack")
    p.fail_if(result, trace["late_50ms"] > seconds or trace["anchor_changes"] > 160,
              "Wheel timing or list position changed")
    time.sleep(.75)
    p.picture(out/"returned.png", win.pixels(p.H))
    proof["after"] = p.probe_row(win, proc.pid, out, "return", pack.box)
    p.fail_if(result, not p.good_row(proof["after"]) or not p.same_row(points, proof["after"]["named"]),
              "Four moving cells did not return to the same named row")


def one(spec):
    import psutil
    configure(spec["surface"])
    cache = Path.home()
    check(Path.cwd() == cache and cache.name.startswith("run-") and os.environ.get("DISPLAY"),
          "Expected private Xvfb home")
    os.environ["STRESS_CHAT_CACHE"] = str(cache)
    launcher = cap.load_tools(spec["source"])
    launcher.SEED = Path(spec["seed"])
    profile, home, peer, env = launcher.isolated(
        argparse.Namespace(channel=False, count=p.COUNT, night=False, action="check"), 0)
    check(home.is_relative_to(cache) and peer == cap.PEER and profile.startswith("stress-"),
          "Bad isolated profile")
    app, out = Path(spec["app"]), Path(spec["out"])
    out.mkdir()
    log, fallback = cache/"app.log", cache/"fallback.log"
    env.update(TG_SAMPLE_HEADERS="topic", TG_SAMPLE_TINT="0", TG_RUST_ONLY=spec["strict"],
               TG_RUST_UI_FALLBACK=str(fallback), LD_LIBRARY_PATH=str(app.parent), LOOM_TIMING_ONLY="1")
    check("TG_HEADER_FIXTURE" not in env and env["TG_OFFLINE_SEED_STRESS_RATE"] == "0",
          "Unexpected fixture override")
    chat = spec["surface"] == "popover"
    target = ["chat.screen", "--peer", str(peer)] if chat else [PAGE]
    cmd = [str(app), "--root", str(home/profile), "--sample", str(launcher.SEED), "--open",
           *target, "--day", "--size", f"{p.W},{p.H}"]
    result = dict(run=spec["run"], side=spec["side"], surface=spec["surface"], errors=[],
                  measurements={}, proof={})
    def finish():
        p.save(out/"result.json", result)
        p.save(cache/"sample.json", result)
    with cap.process(["openbox", "--sm-disable"]):
        cap.wait_until(lambda: "window id #" in cap.command("xprop", "-root", "_NET_SUPPORTING_WM_CHECK"),
                       "No window manager")
        p.enable()
        with log.open("wb") as stream, cap.process(cmd, env, stream) as child:
            cap.verify(child, cmd)
            win = cap.Window(child.pid)
            proc = psutil.Process(child.pid)
            try:
                # Only chat.screen writes stress-peer. On the direct route,
                # require the named Lab Emoji tab in the exact sample process.
                def opened():
                    if chat:
                        return launcher.opened(home/profile, peer)
                    return bool(p.observe(child.pid, p.pack_tab, .35))
                cap.wait_ready(child, log, opened, p.COUNT, 0)
                p.mapped(child.pid, app)
                result["proof"]["library_verified"] = True
                win.start()
                if chat:
                    p.idle(win, proc, spec["seconds"], out, result)
                    with log.open("rb") as lines:
                        check(any(b"HeaderFixture: topic 2" in line for line in lines), "No topic fixture marker")
                    result["proof"]["topic_2"] = True
                try:
                    picker(win, proc, spec["seconds"], out, result)
                except Exception as exc:
                    result["errors"].append(f"picker: {type(exc).__name__} {str(exc)[:152]}")
                    if child.poll() is None:
                        p.picture(out/"picker-failure.png", win.pixels(p.H))
                finish()
                if chat:
                    p.close_panel(win, child.pid, result["proof"]["picker"])
                    p.history(win, proc, spec["seconds"], out, result)
                cap.verify(child, cmd)
                p.mapped(child.pid, app)
            except Exception as exc:
                result["errors"].append(f"sample: {type(exc).__name__} {str(exc)[:152]}")
                if child.poll() is None:
                    p.picture(out/"sample-failure.png", win.pixels(p.H))
            finally:
                result["fallback_lines"] = None
                if fallback.is_file():
                    with fallback.open("rb") as file:
                        result["fallback_lines"] = sum(1 for _ in file)
                finish()


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("source", "before", "after", "out"):
        parser.add_argument(key, type=Path)
    parser.add_argument("--surface", choices=("screen", "popover"), default="screen")
    parser.add_argument("--order", choices=("AB", "BA", "ABBA", "BAAB"), default="AB")
    parser.add_argument("--seconds", type=int, choices=range(6, 15, 2), default=8)
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args()
    configure(args.surface)
    source, out = args.source.resolve(), args.out.resolve()
    launcher = cap.load_tools(source)
    binaries = {"A": args.before.resolve(), "B": args.after.resolve()}
    info = dict(order=args.order, surface=args.surface, seconds=args.seconds, size=[p.W, p.H],
                count=p.COUNT, custom_rows=p.COUNT-1, strict=int(args.strict), atspi=True, builds={}, runs=[])
    for key, app in binaries.items():
        check(app.name == "Telegram" and os.access(app, os.X_OK), "Expected executable Telegram")
        info["builds"][key] = dict(telegram=p.sha(app), loom=p.sha(app.parent/"libloom_gpui.so"))
    a, b = info["builds"].values()
    check(a["telegram"] != b["telegram"] and a["loom"] == b["loom"], "Expected distinct binaries with identical Loom")
    out.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="verify-panel-") as root:
        seed = Path(root)/"input"
        launcher.fixtures.prepare(seed, p.seed_rows(launcher.fixtures))
        info["seed"] = {name: p.sha(seed/name) for name in ("stress.json", "sticker.tgs")}
        for i, side in enumerate(args.order):
            name = f"{i+1:02d}-{side}"
            home = Path(root)/("run-"+name)
            home.mkdir(mode=0o700)
            spec = dict(run=name, side=side, app=str(binaries[side]), out=str(out/name),
                        seed=str(seed), source=str(source), seconds=args.seconds, strict=str(int(args.strict)),
                        surface=args.surface)
            check(all(p.sha(seed/k) == h for k, h in info["seed"].items()), "Seed changed between runs")
            try:
                row = cap.run_one(home, spec)
            except Exception as exc:
                row = dict(run=name, side=side, measurements={}, errors=[])
                if (out/name/"result.json").exists():
                    row = json.loads((out/name/"result.json").read_text())
                row["errors"].append("runner "+str(exc)[:140])
            if set(row["measurements"]) != set(p.PHASES):
                row["errors"].append("Missing phase measurements")
            print(args.surface, name, row["errors"] or "complete", flush=True)
            info["runs"].append(row)
            p.report(out, info)
            path = out/"summary.md"
            note = ("Direct entertainment.emojies page. Title and chat checks are separate."
                    if args.surface == "screen" else "Chat with a narrow-window emoji popover.")
            path.write_text(path.read_text().replace("# Offline emoji load", "# Offline emoji load\n\n"+note))
    check(info["complete"], "Inspect summary.md for incomplete measurements")


if __name__ == "__main__":
    os.umask(0o077)
    check(sys.platform == "linux" and os.getuid() != 0, "Unprivileged Linux only")
    cap.offline()
    if sys.argv[1:2] == ["--one"]:
        one(json.loads(sys.argv[2]))
    else:
        run()
