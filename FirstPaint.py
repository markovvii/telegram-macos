#!/usr/bin/python3
"""Time the sample forum tabs on private Xvfb. Keep Capture.py beside this file.

python3 -Bu FirstPaint.py SOURCE TELEGRAM OUT tabs tabs-night tabs-night-tint tabs-strict
Times denote observations, relative to the first read of the tab strip. A first
paint lies between the previous and current reads. A visible first sample is
left-censored and cannot contribute a measured latency.
"""
import argparse
from itertools import combinations
import json
import os
from pathlib import Path
import sys
import tempfile
import time

import Capture as C


ROUTES = ("tabs", "tabs-night", "tabs-night-tint", "tabs-strict")
X, Y, W, H = 387, 68, 247, 25
# Half-open X intervals in the 900 x 640 sample window. The label is Guidance.
BOXES = {"Guidance": (502, 524), "Telemetry": (387, 411),
         "General": (611, 634), "label": (525, 595)}
PERIOD = 0.010


def visible(strip, night, tint):
    # BGRX straight from X11. Check ink and panel separately so an empty light
    # or dark window cannot pass as a glyph. Use the same thresholds on both
    # revisions, independent of whether the icon is still there at the end.
    background = (36, 40, 46) if night else (255, 255, 255)
    colors = {
        "Guidance": (255, 255, 255) if tint else (30, 181, 239),
        "Telemetry": (86, 165, 237),
        "General": (177, 195, 213) if night else (183, 182, 189),
        "label": (255, 255, 255) if night else (0, 0, 0),
    }
    found = []
    for name, (left, right) in BOXES.items():
        ink = panel = 0
        r, g, b = colors[name]
        # Text has subpixel antialiasing. On the fixture the smallest stable
        # icon has 57 matching pixels and the light label has 70.
        tolerance = 95 if name == "label" else 24
        for y in range(H):
            i = 4 * (y * W + left - X)
            row = strip[i:i + 4 * (right - left)]
            for red, green, blue in zip(row[2::4], row[1::4], row[::4]):
                if max(abs(red - r), abs(green - g), abs(blue - b)) <= tolerance:
                    ink += 1
                if (abs(red - background[0]) <= 12 and abs(green - background[1]) <= 12
                        and abs(blue - background[2]) <= 12):
                    panel += 1
        if ink >= 28 and panel >= 0.4 * (right - left) * H:
            found.append(name)
    return found


def measure(win, child, opened, log):
    # Sample before waiting for a ready chat. Read every region in one request,
    # and postpone classification and image encoding until sampling is over.
    start = due = time.monotonic()
    stop = None
    times, changes = [], []
    with log.open("rb") as stream:
        tail = b""
        while True:
            time.sleep(max(0, due - time.monotonic()))
            C.check(child.poll() is None and win.sized() and
                    win.win.get_attributes().map_state == win.x.IsViewable, "Lost sample window")
            image = win.win.get_image(X, Y, W, H, win.x.ZPixmap, 0xffffffff)
            now = time.monotonic()
            C.check(image and len(image.data) == W * H * 4, "Unexpected X11 strip")
            if not changes or changes[-1][1] != image.data:
                changes.append((len(times), image.data))
            times.append(now)
            if stop is None:
                C.check(now - start < 100, "Sample did not open the three forum topics")
                if opened():
                    tail = tail[-64:] + stream.read(65536)
                    if b"HeaderFixture: forum items=3" in tail:
                        stop = now + 4
            elif now >= stop:
                break
            due += PERIOD
            if due <= now:  # Skip missed deadlines instead of fabricating catch-up frames.
                due += (int((now - due) / PERIOD) + 1) * PERIOD
    return [round(1000 * (t - times[0]), 3) for t in times], changes


def summarize(times, changes, night, tint):
    first = dict.fromkeys(BOXES)
    losses = {name: [] for name in BOXES}
    previous, events, strips = None, [], []
    for index, strip in changes:
        current = visible(strip, night, tint)
        if current == previous:
            continue
        events.append(dict(frame=index, ms=times[index], visible=current))
        strips.append(strip)
        for name in BOXES:
            if name in current:
                if first[name] is None:
                    first[name] = index
                elif name not in previous:
                    losses[name][-1]["end_ms"] = times[index]
            elif previous and name in previous:
                losses[name].append(dict(start_ms=times[index], end_ms=None))
        previous = current
    ms = {k: times[i] if i else None for k, i in first.items()}
    delta = {a + "-" + b: round(ms[a] - ms[b], 3)
             if ms[a] is not None and ms[b] is not None else None
             for a, b in combinations(BOXES, 2)}
    gaps = [round(b - a, 3) for a, b in zip(times, times[1:])]
    result = dict(first_frame=first, first_ms=ms, delta_ms=delta, losses=losses,
                  censored={k: i == 0 for k, i in first.items()},
                  missing=[k for k, i in first.items() if i is None],
                  events=events, times_ms=times, hz=round(1000 * len(gaps) / times[-1], 2),
                  max_gap_ms=max(gaps), p95_gap_ms=C.p95(gaps))
    return result, strips


def one(spec):
    from PIL import Image
    cache = Path.home()
    C.check(Path.cwd() == cache and cache.name.startswith("run-") and os.environ.get("DISPLAY"),
            "Private Xvfb home required")
    os.environ["STRESS_CHAT_CACHE"] = str(cache)
    launcher = C.load_tools(spec["source"])
    launcher.SEED = Path(spec["seed"])
    route = spec["route"]
    C.check(route in ROUTES, "Unexpected route")
    night, tint = "night" in route, "tint" in route
    args = argparse.Namespace(channel=False, count=6, night=night, action="check")
    profile, home, peer, env = launcher.isolated(args, 0)
    C.check(peer == C.PEER and home.is_relative_to(cache), "Expected isolated sample")
    app, out = Path(spec["app"]), Path(spec["out"])
    out.mkdir()
    env.update(TG_RUST_ONLY="1" if "strict" in route else "0", LD_LIBRARY_PATH=str(app.parent),
               LOOM_TIMING_ONLY="1", TG_RUST_UI_FALLBACK=str(cache / "fallback.log"),
               TG_SAMPLE_HEADERS="tabs", TG_SAMPLE_TINT="1" if tint else "0")
    cmd = launcher.desktop_command(app, home, profile, peer, night)
    C.check(cmd[3:9] == ["--sample", str(launcher.SEED), "--open", "chat.screen", "--peer", str(peer)],
            "Expected sample route")
    log = cache / "app.log"
    def opened():
        return launcher.opened(home / profile, peer)

    with C.process(["openbox", "--sm-disable"]):
        C.wait_until(lambda: "window id #" in C.command("xprop", "-root", "_NET_SUPPORTING_WM_CHECK"),
                     "WM start")
        with log.open("wb") as stream, C.process(cmd, env, stream) as child:
            C.verify(child, cmd)
            win = C.Window(child.pid)
            already_open = opened()
            times, changes = measure(win, child, opened, log)
            C.verify(child, cmd)
            C.check(C.command("xdotool", "getwindowpid", win.wid) == str(child.pid), "Wrong X11 owner")
            C.wait_ready(child, log, opened, args.count, 0)
    result, strips = summarize(times, changes, night, tint)
    result.update(route=route, open_at_start=already_open)
    # One row per visibility transition, including the initial state.
    sheet = Image.new("RGB", (W, H * len(strips)))
    for i, raw in enumerate(strips):
        sheet.paste(Image.frombytes("RGB", (W, H), raw, "raw", "BGRX"), (0, H * i))
    sheet.save(out / "events.png")
    payload = json.dumps(result)
    (out / "result.json").write_text(payload)
    (cache / "sample.json").write_text(payload)


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("source", "app", "out"):
        parser.add_argument(key, type=Path)
    parser.add_argument("routes", nargs="+", choices=ROUTES)
    args = parser.parse_args()
    source, app, out = args.source.resolve(), args.app.resolve(), args.out.resolve()
    launcher = C.load_tools(source)
    out.mkdir(parents=True)
    C.SCRIPT = Path(__file__).resolve()  # Capture.run_one launches this probe under Xvfb.
    errors = []
    with tempfile.TemporaryDirectory(prefix="first-paint-") as root:
        seed = Path(root) / "input"
        launcher.fixtures.prepare(seed, launcher.fixtures.history(6, only=("text",)))
        for n, route in enumerate(args.routes):
            cache = Path(root) / f"run-{n}"
            cache.mkdir(mode=0o700)
            spec = dict(route=route, source=str(source), app=str(app), seed=str(seed), out=str(out / route))
            try:
                result = C.run_one(cache, spec)
                print(route, result["hz"], "Hz", result["delta_ms"], "censored", result["censored"],
                      "losses", result["losses"], "missing", result["missing"])
                if result["missing"] or len(result["events"][-1]["visible"]) != len(BOXES):
                    errors.append(route)
            except Exception as exc:
                print(route, "failed", exc)
                errors.append(route)
    C.check(not errors, "Failed routes " + str(errors))


if __name__ == "__main__":
    os.umask(0o077)
    C.check(sys.platform == "linux" and os.getuid() != 0, "Unprivileged Linux only")
    C.offline()
    if sys.argv[1:2] == ["--one"]:
        one(json.loads(sys.argv[2]))
    else:
        run()
