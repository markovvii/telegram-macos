#!/usr/bin/python3
"""Measure the installed Lab Emoji pack on an unmodified Linux sample build.

Copy Capture.py (a27693284), PanelFocus.py and PanelVerify.py beside this file.
Run inside unshare --net as the runner user. A second binary is optional.
  PanelPlay.py SOURCE /path/to/Telegram NEW_OUT [--after /other/Telegram]
  [--surface popover|screen] [--seconds 8] [--normal]

Default: open Emoji from the chat via AT-SPI. Screen runs the separate
entertainment.emojies route. No fixture flags, title patch or synthetic picks.
"""
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import subprocess as sp
import sys
import tempfile
import time

sys.dont_write_bytecode = True
import PanelVerify as ui
from Capture import check

p, cap = ui.p, ui.cap
cap.SCRIPT = Path(__file__).resolve()
# One static text row, an odd (nonvideo) avatar and only the star reaction.
# With no header override the usual sample profile contains the full Lab Emoji pack.
ROWS = [dict(kind="text", text="Orbit sample", author=1, reactions=1)]
TGS = "ad39776e1b5ff6a444ba14a83a019e3518baa7a590ff5e68f43cfdc150e0c625"


def validate(seed):
    plan = json.loads((seed/"stress.json").read_bytes())
    raw = (seed/"sticker.tgs").read_bytes()
    check(plan["rows"] == ROWS and not plan.get("stickerSet") and plan["sizes"]["sticker.tgs"] == len(raw),
          "Unexpected stress seed")
    check(hashlib.sha256(gzip.decompress(raw)).hexdigest() == TGS, "Unexpected emoji animation")


def capture(win, pid, box, points, out, label, video):
    # Both the fixed grid and its button names must be real. Ignore the pack
    # tab, even though its thumbnail uses the same animation as these four cells.
    p.active(win)
    named = p.observe(pid, p.named_row, 1)
    frames, stamps = [], []
    start = time.monotonic()
    for i in range(24):
        time.sleep(max(0, start+i*.1-time.monotonic()))
        frames.append(p.pixels(win, box))
        stamps.append(round(time.monotonic()-start, 4))
    info = p.tracks_at(frames, box, points)
    info.update(named=named, seconds=stamps)
    p.contact(out, label, frames, box, points)
    video.extend(frames)
    return info


def scroll(win, proc, box, points, seconds, ref, video):
    # Real XTEST wheel events at the pointer derived from the accessible grid.
    # Five detents away, eight back, a short hold at each endpoint.
    p.active(win)
    guard = (14, 100, 196, 124)
    check(box[0] > guard[0]+guard[2], "No independent chat-list control")
    rail = p.pixels(win, guard)
    win.d.sync()
    while win.d.pending_events():
        win.d.next_event()
    frames, timestamps, late = [], [], []
    samples = [p.sample(proc)]
    start, damage = samples[0]["at"], 0
    for i in range(seconds*10):
        tick = i % 20
        if tick < 5 or 7 <= tick < 15:
            late.append(max(0, time.monotonic()-start-i*.1))
            p.wheel(win, 4 if tick < 5 else 5)
        damage += win.until(start+(i+1)*.1) or 0
        frames.append(p.pixels(win, box))
        timestamps.append(round(time.monotonic()-start, 4))
        if i % 10 == 9:
            samples.append(p.sample(proc))
    rail_changes = p.changed(rail, p.pixels(win, guard))
    p.active(win)
    video.extend(frames)
    return p.summarize(samples) | dict(
        damage_rectangles=damage if win.valid else None,
        scroll=journeys(frames, timestamps, ref, box, points) | dict(
            wheel_events=len(late), late_50ms=sum(t > .05 for t in late), rail_changes=rail_changes))


def journeys(frames, stamps, ref, box, points):
    # A missing row on its own can mean a rendering fault. Require movement of
    # the surrounding flags as well, and both pictures and flags on return.
    rows = [p.quad(p.orbits(frame, box[2]), box) for frame in frames]
    changes = [round(p.changed(frame, ref)/(box[2]*box[3]), 4) for frame in frames]
    travelled, completed = [], []
    for base in range(0, len(frames), 20):
        away = any(changes[i] > .13 and not p.same_row(rows[i], points) for i in range(base, base+7))
        back = any(changes[i] < .10 and p.same_row(rows[i], points) for i in range(base+10, base+20))
        travelled.append(away)
        completed.append(away and back)
    return dict(seconds=stamps, changed_fraction=changes, texture_trips=sum(travelled),
                confirmed_round_trips=sum(completed), per_pair=completed,
                first_cell_xy=[row[0] if row else None for row in rows])


def panel(win, proc, spec, out, info):
    proof = info["proof"]
    sec = spec["seconds"]
    if spec["surface"] == "popover":
        proof["toggle"] = p.press(win, p.observe(proc.pid, p.toggle), "composer Emoji")
        time.sleep(.65)
    proof["tab"] = p.press(win, p.observe(proc.pid, p.pack_tab, 10), p.PACK)
    time.sleep(1.2)
    geometry = p.observe(proc.pid, ui.grid, 6)
    check(geometry, "No accessible emoji grid")
    proof["grid"] = geometry
    if spec["surface"] == "popover":
        check(geometry["columns"] <= 10 and geometry["first_x"] > p.W//2, "Unexpected popover layout")
    p.move(win, *geometry["pointer"])
    pack = ui.Pack(geometry)
    p.named_row, p.quad = pack.named, pack.quad
    row = pack.reach(win, proc, proof, out)
    win.snapshot(out/"panel.png")
    check(row and p.same_row(row, p.observe(proc.pid, pack.named, 1)), "No stable named Lab Emoji row")
    proof["named_xy"] = row
    tab = proof["tab"]
    top = max(tab[1]+tab[3]+3, row[0][1]-232, 52)
    bottom = proof["toggle"][1]-30 if "toggle" in proof else p.H-8
    box = (geometry["first_x"]-23, top, 280, (bottom-top)//2*2)
    check(top+36 < row[0][1] < bottom-18, "Clipped sample row")
    proof["box"] = box
    video = []
    proof["before"] = capture(win, proc.pid, box, row, out, "before", video)
    stats = info["measurements"]
    stats["open"] = p.measure(win, proc, sec, out, "open", hold=(box, row))
    stats["scroll"] = scroll(win, proc, box, row, sec, video[-1], video)
    time.sleep(.5)
    proof["after"] = capture(win, proc.pid, box, row, out, "after", video)
    win.snapshot(out/"returned.png")
    for phase in ("before", "after"):
        test = proof[phase]
        p.fail_if(info, not p.same_row(test["named"], row) or not p.good_row(test),
                  phase+" did not show all four moving buttons")
    cells = stats["open"]["cells"]
    p.fail_if(info, not all(p.good_row(m) for m in [cells, *cells["halves"]]),
              "Four moving cells not maintained in both CPU halves")
    trace = stats["scroll"]["scroll"]
    p.fail_if(info, trace["confirmed_round_trips"] < 2, "No repeated visible displacement and return")
    p.fail_if(info, trace["rail_changes"] > 160 or trace["late_50ms"] > sec,
              "Chat list changed or wheel dispatch was late")
    return video


def encode(out, video, box):
    # Three excerpts at 10 Hz. The CPU-only hold is omitted between the
    # first excerpt and the wheel, and raw capture times remain in result.json.
    path = out/"panel.mp4"
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-f", "rawvideo", "-pix_fmt", "bgr0", "-s", f"{box[2]}x{box[3]}",
           "-framerate", "10", "-i", "pipe:0", "-an", "-threads", "2", "-c:v", "libx264", "-pix_fmt", "yuv420p",
           "-crf", "14", "-maxrate", "1600k", "-bufsize", "1400k", "-preset", "veryfast", "-movflags", "+faststart", path]
    with sp.Popen(cmd, stdin=sp.PIPE) as encoder:
        for frame in video:
            encoder.stdin.write(frame)
        encoder.stdin.close()
        check(encoder.wait(timeout=12) == 0 and path.stat().st_size > 0, "MP4 unavailable")


def one(spec):
    import psutil
    cache, seed = Path.home(), Path(spec["seed"])
    app, out = Path(spec["app"]), Path(spec["out"])
    check(Path.cwd() == cache and cache.name.startswith("run-") and seed == cache.parent/"input"
          and os.environ.get("DISPLAY"), "Expected the private test session")
    os.environ["STRESS_CHAT_CACHE"] = str(cache)
    ui.configure(spec["surface"])
    launcher = cap.load_tools(spec["source"])
    launcher.SEED = seed
    validate(seed)
    profile, home, peer, env = launcher.isolated(argparse.Namespace(channel=False, count=1, night=False, action="check"), 0)
    check(profile.startswith("stress-") and home.is_relative_to(cache) and peer == cap.PEER
          and not any(k.startswith(("TG_SAMPLE_", "TG_HEADER_")) for k in env), "Not a stock isolated profile")
    log, fallback = cache/"app.log", cache/"fallback.log"
    env.update(TG_RUST_ONLY=spec["strict"], TG_RUST_UI_FALLBACK=str(fallback), LD_LIBRARY_PATH=str(app.parent))
    chat = spec["surface"] == "popover"
    target = ["chat.screen", "--peer", str(peer)] if chat else [ui.PAGE]
    cmd = [str(app), "--root", str(home/profile), "--sample", str(seed), "--open",
           *target, "--day", "--size", f"{p.W},{p.H}"]
    info = dict(surface=spec["surface"], rust_only=spec["strict"], proof={}, measurements={}, errors=[],
                size=cap.SIZE, lab_emoji_ids=[8820001, 8820002, 8820003, 8820004], lottie_sha256=TGS)
    video = None
    with cap.process(["openbox", "--sm-disable"]):
        cap.wait_until(lambda: "window id #" in cap.command("xprop", "-root", "_NET_SUPPORTING_WM_CHECK"), "WM start")
        p.enable()
        with log.open("wb") as stream, cap.process(cmd, env, stream) as child:
            cap.verify(child, cmd)
            win = cap.Window(child.pid)
            proc = psutil.Process(child.pid)
            def opened():
                return launcher.opened(home/profile, peer) if chat else bool(p.observe(child.pid, p.pack_tab, .35))
            cap.wait_ready(child, log, opened, 1, 0)
            cap.verify(child, cmd)
            p.mapped(child.pid, app)
            win.start()
            try:
                if chat:
                    time.sleep(1.2)
                    win.snapshot(out/"chat.png")
                    info["measurements"]["baseline"] = p.measure(win, proc, spec["seconds"], out, "baseline")
                video = panel(win, proc, spec, out, info)
                cap.verify(child, cmd)
                if chat:
                    check(opened(), "Lost chat.screen")
            except Exception as exc:
                info["errors"].append(type(exc).__name__+": "+(str(exc)[:160] if isinstance(exc, RuntimeError) else "panel probe"))
                if child.poll() is None:
                    cap.verify(child, cmd)
                    win.snapshot(out/"failed.png")
            finally:
                p.save(out/"result.json", info)
    if fallback.is_file():
        with fallback.open("rb") as stream:
            info["fallback_lines"] = sum(1 for _ in stream)
    info.update(telegram_sha256=p.sha(app), loom_sha256=p.sha(app.parent/"libloom_gpui.so"))
    p.save(out/"result.json", info)
    if video:
        encode(out, video, info["proof"]["box"])
    p.save(cache/"sample.json", info)


def run():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("source", type=Path)
    parser.add_argument("telegram", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--after", type=Path)
    parser.add_argument("--surface", choices=("popover", "screen"), default="popover")
    parser.add_argument("--seconds", type=int, choices=(6, 8, 10, 12), default=8)
    parser.add_argument("--normal", action="store_true", help="set TG_RUST_ONLY=0 instead of the launcher's 1")
    args = parser.parse_args()
    src, dest = args.source.resolve(), args.output.resolve()
    runs = [("before", args.telegram), ("after", args.after)] if args.after else [("only", args.telegram)]
    failures = []
    with tempfile.TemporaryDirectory(prefix="panel-play-") as directory:
        root = Path(directory).resolve()
        os.environ["STRESS_CHAT_CACHE"] = str(root)
        launcher = cap.load_tools(src)
        seed = root/"input"
        launcher.fixtures.prepare(seed, ROWS)
        validate(seed)
        if args.after:
            dest.mkdir(parents=True, exist_ok=False)
        for label, app in runs:
            app = app.resolve()
            check(app.name == "Telegram" and os.access(app, os.X_OK) and (app.parent/"libloom_gpui.so").is_file(),
                  "Expected a full Linux Telegram release with libloom_gpui.so")
            cache, out = root/("run-"+label), dest/label if args.after else dest
            cache.mkdir(mode=0o700)
            out.mkdir(parents=True, exist_ok=False)
            try:
                row = cap.run_one(cache, dict(source=str(src), app=str(app), out=str(out), seed=str(seed),
                                               strict="0" if args.normal else "1", seconds=args.seconds, surface=args.surface))
            except RuntimeError as err:
                failures.append(label)
                print(label, err)
                continue
            stats = row["measurements"]
            print(label, "moving", stats.get("open", {}).get("cells", {}).get("moving"),
                  "round trips", stats.get("scroll", {}).get("scroll", {}).get("confirmed_round_trips"),
                  "errors", row["errors"])
            if row["errors"]:
                failures.append(label)
    check(not failures, "Playback and scrolling not proved for "+str(failures))


if __name__ == "__main__":
    os.umask(0o077)
    check(sys.platform == "linux" and os.getuid() != 0, "Unprivileged Linux only")
    cap.offline()
    if sys.argv[1:2] == ["--one"]:
        one(json.loads(sys.argv[2]))
    else:
        run()
