#!/usr/bin/python3
"""Guidance topic in two isolated release bundles. Keep Capture.py and PanelFocus.py alongside.

FrameReason.py SOURCE A/Telegram B/Telegram NEW_OUTPUT [--order ABBA] [--seconds 8]
    [--panel-seed] [--interrupt]
Use the unprivileged unshare --net wrapper and Ubuntu dependencies of panel-isolation.yml.
The default six plain rows match Capture.py. The optional panel seed instead uses the
300 rows of PanelFocus.py for BOTH builds. Each extra interruption trial leaves early
in a fresh profile and is reported separately from the complete playback trials.
"""
import argparse
import re
from collections import Counter
import hashlib
import json
import math
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time

sys.dont_write_bytecode = True
import PanelFocus as p
from Capture import check

cap = p.cap
cap.SCRIPT = Path(__file__).resolve()
cap.SIZE = p.W, p.H = (900, 640)
HEADER = (300, 0, 248, 64)
ICON = (316, 16, 32, 32)
HZ = 30


def icon(frame):
    stride = HEADER[2] * 4
    return b"".join(frame[y*stride+64:y*stride+192] for y in range(16, 48))


def angle(raw):
    # Track only the orange moon around the known blue centre of the 8820001 TGS.
    found = [a for x, y, a in p.orbits(raw, 32) if abs(x-15) <= 2 and abs(y-15) <= 2]
    return found[0] if len(found) == 1 else None


def arc(a, b):
    return math.remainder(b-a, math.tau)


def trajectory(times, angles, interrupt=False):
    """Unwrap signed angles, so jitter, repeated stills and a single turn cannot qualify."""
    seen = [i for i, a in enumerate(angles) if a is not None]
    check(len(seen) >= 18, "No sustained 8820001 orbit at the title")
    first, end = seen[0], seen[-1]
    check(end == len(times)-1 and len(seen) == len(times)-first, "Title disappeared during playback")
    if not interrupt:
        moving = [i for i in seen if abs(arc(angles[i], angles[-1])) > .065]
        check(moving, "Stationary title")
        end = moving[-1]+1
    deltas = [arc(angles[i-1], angles[i]) for i in range(first+1, end+1)]
    turns = sum(deltas)/math.tau
    duration = times[end]-times[first]
    check(max(deltas) < 1.65 and min(deltas) > -.23, "Discontinuous or reversed motion")
    check(max(b-a for a, b in zip(times[first:end], times[first+1:end+1])) < .38,
          "Capture gap too long for reliable timing")
    proof = dict(first=first, last_motion=end, turns=round(turns, 4), duration=round(duration, 4),
                 first_angle=angles[first], last_angle=angles[end], stopped_for=round(times[-1]-times[end], 4))
    if interrupt:
        check(.35 < turns < 1.0 and .85 < duration < 1.85, "Early exit must be inside the first turn")
    else:
        check(1.81 <= turns <= 2.08 and 3.52 <= duration <= 4.52,
              f"Expected two 2s turns, observed {turns:.3f} in {duration:.3f}s")
        check(abs(arc(-math.pi/2, angles[-1])) < .26 and times[-1]-times[end] > 1.2,
              "Unexpected final frame or no steady tail")
        split = next(i for i in range(first, end) if times[i] >= (times[first]+times[end])/2)
        halves = [sum(ds)/math.tau for ds in (deltas[:split-first], deltas[split-first:])]
        check(all(.82 < v < 1.13 for v in halves), "Uneven or incomplete cycles")
        proof["half_turns"] = [round(v, 4) for v in halves]
    return proof


def begin(win):
    p.active(win)
    win.d.sync()
    win.drain()
    check(win.valid and win.sized() and win.win.get_attributes().map_state == win.x.IsViewable,
          "Expected a visible, instrumented X11 surface")
    win.previous = None
    win.gaps.clear()


def counters(proc, win, damage):
    item = p.sample(proc)
    item.update(rectangles=damage, updates=len(win.gaps)+int(win.previous is not None))
    return item


def summary(rows, pid):
    data = p.summarize(rows)
    app, = [r for r in data["processes"] if r["pid"] == pid]
    check(app["observations"] == len(rows) and app["pss"] is not None, "Missing Telegram process metrics")
    a, b = rows[0], rows[-1]
    data.update(app=app, main_seconds=round(b["main"]-a["main"], 4),
                rectangles=b["rectangles"]-a["rectangles"], updates=b["updates"]-a["updates"])
    return data


def playback(win, proc, out, result, frames, interrupt):
    begin(win)
    samples = [counters(proc, win, 0)]
    start = samples[0]["at"]
    stamps, damage, appeared = [], 0, None
    timeline = Path.home()/"app.log"
    positions = [timeline.stat().st_size]
    # Capture a small slice of the real window. Decode and encode outside the CPU interval.
    for i in range(HZ*7):
        damage += win.until(start+i/HZ)
        frames.append(p.pixels(win, HEADER))
        stamps.append(time.monotonic()-start)
        positions.append(timeline.stat().st_size)
        if i and i % 6 == 0:
            samples.append(counters(proc, win, damage))
            if interrupt and appeared is None and angle(icon(frames[-1])) is not None:
                appeared = i
        if appeared is not None and i-appeared >= HZ:
            break
    p.active(win)
    angles = [angle(icon(frame)) for frame in frames]
    p.save(out/"track.json", dict(seconds=[round(t, 5) for t in stamps], radians=angles,
                                  header_xywh=HEADER, title_xywh=ICON))
    proof = trajectory(stamps, angles, interrupt)
    result["proof"]["play"] = proof
    record = timeline.read_bytes()
    windows = list(range(0, len(stamps), HZ//2)) + [len(stamps)]
    counts = []
    for first, last in zip(windows,windows[1:]):
        log = record[positions[first]:positions[last]]
        calls = Counter(m.decode("ascii") for m in re.findall(rb"Loom w=\d+ why=(Swift q=[A-Z]*|\[[A-Z]*\])", log))
        events = re.findall(rb"Loom w=\d+ why=\[[A-Z]*\] m=(\d+) a=(\d+) r=(\d+) e=(\d+) p=(\d+) d=(-?\d+)", log)
        sums = [sum(map(int, col)) for col in zip(*events)]
        counts.append([round(stamps[first],3),round(stamps[last-1],3),calls,sums])
    p.save(out/"frame-causes.json",counts)
    check(any(group[2] for group in counts), "Missing frame log")
    print("frame causes", counts,flush=True)
    if interrupt:
        return start+stamps[proof["first"]]
    # Same 3.2 s window on either side, anchored to visible pixels. Drop decoding,
    # startup and the final still. No CPU sample spans the playback boundary.
    offset = next(i for i, row in enumerate(samples) if row["at"]-start >= stamps[proof["first"]]+.10)
    rows = samples[offset:offset+17]
    measure = summary(rows, proc.pid)
    check(len(rows) == 17 and abs(measure["seconds"]-3.2) < .09 and
          rows[-1]["at"]-start <= stamps[proof["last_motion"]], "Unmatched playback interval")
    proof["measured"] = [round(row["at"]-start, 4) for row in (rows[0], rows[-1])]
    check(measure["updates"] >= 20, "No matching XDamage during playback")
    result["measurements"]["play"] = measure


def hold(win, proc, seconds, out, result, phase, final=None):
    before = win.pixels(p.H)
    begin(win)
    rows = [counters(proc, win, 0)]
    raw, damage = [], 0
    for i in range(1, seconds*5+1):
        damage += win.until(rows[0]["at"]+i/5)
        raw.append(p.pixels(win, ICON))
        if i % 5 == 0:
            rows.append(counters(proc, win, damage))
    after = win.pixels(p.H)
    p.active(win)
    stats = summary(rows, proc.pid)
    stats["intervals"] = []
    for previous, current in zip(rows, rows[1:]):
        part = summary([previous, current], proc.pid)
        stats["intervals"].append(dict(seconds=part["seconds"], app_pct=part["app"]["cpu_pct"],
                                       main_pct=part["main_pct"], updates=part["updates"],
                                       rss=part["app"]["end_rss"], pss=part["app"]["end_pss"]))
    result["measurements"][phase] = stats
    p.picture(out/(phase+".png"), after, cap.SIZE, p.W)
    proof = result["proof"][phase] = dict(samples=len(raw), window_changed=p.changed(before, after),
                                         icon_present=sum(angle(f) is not None for f in raw),
                                         icon_changes=sum(p.changed(a, b) > 0 for a, b in zip(raw, raw[1:])))
    if final is not None:
        check(proof["icon_present"] == len(raw) and all(p.changed(final, f) == 0 for f in raw),
              "Final title frame changed or disappeared during rest")
    else:
        check(not proof["icon_present"], "Orbit icon is still visible after leaving the topic")
    print(phase, stats["app"]["cpu_pct"], stats["main_pct"], stats["updates"], flush=True)


def header(nodes):
    return p.toggle(nodes) and p.channel_row(nodes) and p.single(nodes, lambda r, n, b:
        r == "push button" and n.split(",")[0] in ("Guidance", "Stress Lab")
        and 300 <= b[0] <= 345 and b[1] < 30 and b[2] > 100)


def destination(nodes):
    if (p.toggle(nodes) or not p.channel_row(nodes) or
            not any(r == "frame" and n == "Telegram" for r, n, *_ in nodes)):
        return None
    back = p.single(nodes, lambda r, n, b: r == "push button" and n == "Back to Chats")
    chats = p.single(nodes, lambda r, n, b: r == "push button" and n == "Chats")
    if back and not chats:
        return back
    return "chats" if chats and not back else None


def leave(win, pid, proof, first):
    p.active(win)
    if first is not None:
        proof["exit_at"] = round(time.monotonic()-first, 4)
        check(proof["exit_at"] < 1.9 and angle(p.pixels(win, ICON)) is not None,
              "Could not leave during active playback")
    subprocess.run(["xdotool", "key", "--clearmodifiers", "Escape"], check=True, timeout=4)
    proof["route"] = ["Escape"]
    next_page = p.observe(pid, destination)
    check(next_page, "Escape did not leave history")
    if next_page != "chats":
        p.press(win, next_page, "Back to Chats")
        proof["route"].append("Back to Chats")
    check(p.observe(pid, lambda ns: destination(ns) == "chats"), "Expected Chats")
    time.sleep(.65)
    check(destination(p.inspect(pid)) == "chats", "Unstable Chats screen")
    if first is not None:
        proof["hidden_at"] = round(time.monotonic()-first, 4)
        check(proof["hidden_at"] < 3.7, "No overlap with remaining playback time")


def film(out, frames, proof):
    if not frames:
        return
    from PIL import Image
    path = out/"header.mp4"
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-f", "rawvideo", "-pix_fmt", "bgr0",
           "-s", "248x64", "-framerate", str(HZ), "-i", "pipe:0", "-an", "-threads", "1",
           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "10", "-preset", "veryfast",
           "-movflags", "+faststart", str(path)]
    with subprocess.Popen(cmd, stdin=subprocess.PIPE) as pipe:
        for raw in frames:
            pipe.stdin.write(raw)
        pipe.stdin.close()
        check(pipe.wait(12) == 0 and path.stat().st_size > 1000, "Missing screencast")
    if "play" in proof:
        for label, i in [("first", proof["play"]["first"]), ("last", -1)]:
            raw = frames[i]
            image = Image.frombytes("RGB", HEADER[2:], raw, "raw", "BGRX")
            image.save(out/(label+".png"))
            rgb = image.crop((16, 16, 48, 48)).tobytes()
            proof[label+"_sha256"] = hashlib.sha256(rgb).hexdigest()


def one(spec):
    import psutil
    cache = Path.home()
    check(Path.cwd() == cache and cache.name.startswith("run-") and os.environ.get("DISPLAY"),
          "Private Xvfb home required")
    os.environ["STRESS_CHAT_CACHE"] = str(cache)
    launcher = cap.load_tools(spec["source"])
    launcher.SEED = Path(spec["seed"])
    profile, home, peer, env = launcher.isolated(
        argparse.Namespace(channel=False, count=spec["count"], night=False, action="check"), 0)
    check(home.is_relative_to(cache) and peer == cap.PEER and profile.startswith("stress-"),
          "Unexpected sample profile")
    app, out = Path(spec["app"]), Path(spec["out"])
    out.mkdir()
    log, fallback = cache/"app.log", cache/"fallback.log"
    env.update(LOOM_GPUI_FRAME_LOG="1", TG_SAMPLE_HEADERS="topic", TG_SAMPLE_TINT="0", TG_RUST_ONLY="0",
               TG_RUST_UI_FALLBACK=str(fallback), LD_LIBRARY_PATH=str(app.parent), LOOM_TIMING_ONLY="1")
    check("TG_HEADER_FIXTURE" not in env and env["TG_OFFLINE_SEED_STRESS_RATE"] == "0"
          and env["TG_OFFLINE_SEED_STRESS_PEER"] == str(peer), "Bad topic fixture")
    cmd = launcher.desktop_command(app, home, profile, peer, False)
    check(cmd[1:] == ["--root", str(home/profile), "--sample", str(launcher.SEED), "--open",
                      "chat.screen", "--peer", str(cap.PEER), "--day"], "Unexpected sample arguments")
    frames = []
    result = dict(run=spec["run"], side=spec["side"], interrupt=spec["interrupt"],
                  proof={}, measurements={}, errors=[])
    proof = result["proof"]
    try:
        with cap.process(["openbox", "--sm-disable"]):
            cap.wait_until(lambda: "window id #" in cap.command("xprop", "-root", "_NET_SUPPORTING_WM_CHECK"),
                           "Window manager unavailable")
            p.enable()
            with log.open("wb") as stream, cap.process(cmd, env, stream) as child:
                cap.verify(child, cmd)
                win = cap.Window(child.pid)
                proc = psutil.Process(child.pid)
                try:
                    cap.wait_ready(child, log, lambda: launcher.opened(home/profile, peer), spec["count"], 0)
                    p.mapped(child.pid, app)
                    win.start()
                    first = playback(win, proc, out, result, frames, spec["interrupt"])
                    with log.open("rb") as lines:
                        check(any(b"HeaderFixture: topic 2" in line for line in lines), "No Guidance fixture marker")
                    proof["topic"] = 2
                    title = p.observe(proc.pid, header, 3)
                    check(title, "Missing topic header and editor")
                    proof["title_bounds"] = title[2]
                    if not spec["interrupt"]:
                        hold(win, proc, spec["seconds"], out, result, "rest", icon(frames[-1]))
                        check(p.observe(proc.pid, header), "Topic lost during rest")
                    leave(win, proc.pid, proof, first)
                    hold(win, proc, spec["seconds"], out, result, "interrupted" if first else "hidden")
                    check(destination(p.inspect(proc.pid)) == "chats", "Chats lost after leaving the topic")
                    cap.verify(child, cmd)
                    p.mapped(child.pid, app)
                except Exception:
                    if child.poll() is None:
                        win.snapshot(out/"failed.png")
                    raise
    except Exception as exc:
        result["errors"].append(type(exc).__name__+" "+str(exc)[:155])
    if fallback.is_file():
        with fallback.open("rb") as stream:
            result["fallback_lines"] = sum(1 for _ in stream)
    try:
        film(out, frames, proof)
    except Exception as exc:
        result["errors"].append("video "+type(exc).__name__)
    p.save(out/"result.json", result)
    p.save(cache/"sample.json", result)


def report(out, info):
    runs = info["runs"]
    complete = len(runs) == len(info["plan"]) and all(not row["errors"] for row in runs)
    lines = ["# Guidance, topic 2", "",
             f"Linux X11, 900×640, TG_RUST_ONLY=0, AT-SPI on, {info['count']} seeded rows per history.",
             "A is before, B is after. Playback is a 3.2 s interval entirely within the two observed turns.",
             "Rest keeps the final icon. Hidden is Chats after completion. Interrupted leaves in turn one.",
             "CPU % is relative to one core. Memory is median MiB. Damage counts cover the entire window.",
             "The main thread and app belong to Telegram. Tree includes its descendants.",
             "A missing PSS means the kernel denied access to at least one process.", "",
             "|Run|Phase|s|App CPU s|App %|Main %|RSS|PSS|Tree %|Tree RSS|Tree PSS|Damage times|",
             "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    def row(label, phase, stats):
        def values(s):
            app, tree = s["app"], s["total"]
            return (s["seconds"], app["cpu_seconds"], app["cpu_pct"], s["main_pct"],
                    app["rss"], app["pss"], tree["cpu_pct"], tree["rss"], tree["pss"], s["updates"])
        def show(series):
            return "—" if None in series else str(round(statistics.median(series), 4))
        lines.append("|"+label+"|"+phase+"|"+"|".join(show(x) for x in zip(*(values(s) for s in stats)))+"|")
    for run in runs:
        for phase, stats in run["measurements"].items():
            row(run["run"], phase, [stats])
    if complete:
        for side in "AB":
            for phase in ("play", "rest", "hidden", "interrupted"):
                samples = [run["measurements"][phase] for run in runs
                           if run["side"] == side and phase in run["measurements"]]
                if len(samples) >= 2:
                    row(side+" median", phase, samples)
    lines.append("")
    for run in runs:
        proof = run["proof"]
        if run["errors"]:
            lines.append("- "+run["run"]+" failed. "+", ".join(run["errors"]))
        elif "play" in proof:
            v = proof["play"]
            lines.append(f"- {run['run']} observed {v['turns']} turns in {v['duration']} s. "
                         f"Static tail {v['stopped_for']} s. Route {' → '.join(proof['route'])}.")
            if "hidden_at" in proof:
                lines.append(f"  Escape at {proof['exit_at']} s, Chats confirmed at {proof['hidden_at']} s.")
    if not complete:
        lines.extend(["", "Incomplete paired comparison. Do not compare partial results."])
    info["complete"] = complete
    p.save(out/"summary.json", info)
    (out/"summary.md").write_text("\n".join(lines)+"\n")


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("source", "before", "after", "out"):
        parser.add_argument(arg, type=Path)
    parser.add_argument("--order", choices=("AB", "BA", "ABBA", "BAAB"), default="ABBA")
    parser.add_argument("--seconds", type=int, choices=range(5, 16), default=8)
    parser.add_argument("--panel-seed", action="store_true")
    parser.add_argument("--interrupt", action="store_true")
    args = parser.parse_args()
    source, out = args.source.resolve(), args.out.resolve()
    launcher = cap.load_tools(source)
    apps = dict(A=args.before.resolve(), B=args.after.resolve())
    builds = {}
    for side, app in apps.items():
        check(app.name == "Telegram" and os.access(app, os.X_OK), "Expected executable Telegram")
        builds[side] = dict(telegram=p.sha(app), loom=p.sha(app.parent/"libloom_gpui.so"))
    a, b = builds.values()
    check(a["telegram"] != b["telegram"] and a["loom"] == b["loom"], "Expected distinct binaries with identical Loom")
    count = p.COUNT if args.panel_seed else 6
    plan = [(s, False) for s in args.order]
    if args.interrupt:
        plan.extend((s, True) for s in args.order[:2][::-1])
    info = dict(plan=plan, seconds=args.seconds, builds=builds, count=count, peer=cap.PEER,
                profile="panel" if args.panel_seed else "capture", runs=[])
    out.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="role-sample-") as root:
        seed = Path(root)/"input"
        fixture = launcher.fixtures
        rows = p.seed_rows(fixture) if args.panel_seed else fixture.history(count, only=("text",))
        fixture.prepare(seed, rows)
        info["seed"] = {name: p.sha(seed/name) for name in ("stress.json", "sticker.tgs")}
        for i, (side, interrupt) in enumerate(plan, 1):
            name = f"{i:02d}-{side}"+("-early" if interrupt else "")
            print("Starting", name, flush=True)
            home = Path(root)/("run-"+name)
            home.mkdir(mode=0o700)
            check(all(p.sha(seed/k) == h for k, h in info["seed"].items()), "Seed changed between trials")
            spec = dict(run=name, side=side, app=str(apps[side]), out=str(out/name), source=str(source),
                        seed=str(seed), count=count, interrupt=interrupt, seconds=args.seconds)
            try:
                result = cap.run_one(home, spec)
            except Exception as exc:
                result = dict(run=name, side=side, measurements={}, proof={}, errors=["runner "+str(exc)[:112]])
            expected = {"interrupted"} if interrupt else {"play", "rest", "hidden"}
            if expected != set(result["measurements"]):
                result["errors"].append("Missing measurement")
            info["runs"].append(result)
            print(name, result["errors"] or result["proof"]["play"], flush=True)
            report(out, info)
    check(info["complete"], "Inspect summary.md for incomplete measurements")


if __name__ == "__main__":
    os.umask(0o077)
    check(sys.platform == "linux" and os.getuid() != 0, "Unprivileged Linux only")
    cap.offline()
    if sys.argv[1:2] == ["--one"]:
        one(json.loads(sys.argv[2]))
    else:
        run()
