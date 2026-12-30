#!/usr/bin/python3
"""Measure a stock WebM sticker in the sample app, without touching its player.

Run under unshare --net on unprivileged Linux with Capture.py and StickerPlay.py:
  /usr/bin/python3 -Bu VideoSticker.py SOURCE /path/to/Telegram NEW_OUTPUT [--normal]

All video pixels in sticker.mp4 come from the Telegram window. The separate
poses.png compares captured tiles (top) with decoded seed frames (bottom).
"""
import argparse
import collections
import json
import math
import os
from pathlib import Path
import statistics
import subprocess as sp
import sys
import tempfile
import time

sys.dont_write_bytecode = True
import Capture as cap
from Capture import check
import StickerPlay as sticker


ROWS = [dict(kind="stickers", style="video", author=0, reactions=14)]
FPS, COUNT = 24, 72
HZ, SECONDS = 48, 10
# Incoming message, excluding title, chat list and compose box. Keep reaction
# rows in the recording for context but locate the actual square separately.
X, Y, W, H = 300, 76, 400, 504
SIDE = 72
FF = ["ffmpeg", "-nostdin", "-v", "error", "-filter_threads", "1", "-threads", "1"]


def tools(source):
    launcher = sticker.tools(source)
    rows = launcher.fixtures.history(2, only=("stickers",))[1:]
    check(rows == ROWS, "Unexpected video sticker recipe")
    return launcher, rows


def source(seed):
    plan = json.loads((seed / "stress.json").read_bytes())
    movie = seed / "sticker.webm"
    check(plan["rows"] == ROWS and not plan.get("stickerSet")
          and plan["sizes"]["sticker.webm"] == movie.stat().st_size, "Unexpected WebM plan")
    streams = json.loads(sp.check_output([
        "ffprobe", "-v", "error", "-count_frames", "-show_entries",
        "stream=codec_name,width,height,avg_frame_rate,nb_read_frames", "-of", "json", movie
    ], timeout=15))["streams"]
    check(len(streams) == 1 and streams[0]["codec_name"] == "vp9" and
          (streams[0]["width"], streams[0]["height"]) == (512, 512) and
          streams[0]["avg_frame_rate"] == "24/1" and int(streams[0]["nb_read_frames"]) == COUNT,
          "Expected the original three-second VP9 fixture")
    return dict(rows=ROWS, local_file_id=9105, mime="video/webm", codec="vp9", pixels=512,
                frames=COUNT, fps=FPS, webm_sha256=sticker.sha(movie), plan_sha256=sticker.sha(seed / "stress.json"))


def record(win, proc):
    # No click or simulated hover. Check the pointer relative to this window on
    # every sample. GetImage reads just the client drawable, never the desktop.
    times, frames, pointers = [], [], set()
    win.start()
    start = cap.snapshot(proc)
    damage = 0
    due = start[0]
    while due < start[0] + SECONDS:
        damage += win.until(due) or 0
        pointer = win.win.query_pointer()
        check(pointer.same_screen and 0 <= pointer.win_x < X and 0 <= pointer.win_y < cap.SIZE[1],
              "Pointer left the chat list")
        pointers.add((pointer.win_x, pointer.win_y))
        shot = win.win.get_image(X, Y, W, H, win.x.ZPixmap, 0xffffffff)
        now = time.monotonic()
        check(shot and len(shot.data) == W * H * 4, "Missing X11 message pixels")
        frames.append(frames[-1] if frames and frames[-1] == shot.data else shot.data)
        times.append(round(now - start[0], 6))
        due = start[0] + (math.floor((now - start[0]) * HZ) + 1) / HZ
    finish = cap.snapshot(proc)
    damage += win.drain()
    check(len(times) >= 2, "No sampling interval")
    gaps = [b - a for a, b in zip(times, times[1:])]
    return frames, times, dict(samples=len(times), target_hz=HZ, elapsed_s=times[-1],
        sample_hz=round(len(gaps) / (times[-1] - times[0]), 3), max_gap_s=round(max(gaps), 5),
        p95_gap_s=cap.p95(gaps), cursor_xy=sorted(pointers), capture_xywh=[X, Y, W, H],
        damage_events=damage if win.valid else None, cpu_pct=cap.cpu_pct(start, finish, 1),
        main_pct=cap.cpu_pct(start, finish, 2), rss_mib=round(finish[3], 2))


HIGH = bytes(int(v >= 160) for v in range(256))
LOW = bytes(int(v <= 90) for v in range(256))


def locate(raw):
    # The six bright testsrc2 bars cover almost the entire square. Reject small
    # avatars and reactions. Require support on both axes, then verify the
    # contents independently against the decoded movie.
    channels = [raw[i::4] for i in range(3)]
    def bits(lut):
        a, b, c = [int.from_bytes(p.translate(lut), "little") for p in channels]
        return a | b | c
    mask = (bits(HIGH) & bits(LOW)).to_bytes(W * H, "little")
    cols = [mask[x::W].count(1) for x in range(W)]
    rows = [mask[y:y+W].count(1) for y in range(0, W * H, W)]
    def span(counts):
        threshold = max(80, 0.60 * max(counts))
        hits = [i for i, count in enumerate(counts) if count >= threshold]
        return (hits[0], hits[-1] - hits[0] + 1) if hits else (0, 0)
    x, w = span(cols)
    y, h = span(rows)
    if 105 <= w <= 270 and abs(w - h) <= 5:
        return x, y, w, h


def tile(raw, box):
    x, y, w, h = box
    return b"".join(raw[(v * W + x) * 4:(v * W + x + w) * 4] for v in range(y, y + h))


def decode(args, data=None):
    raw = sp.run(FF + args + ["-an", "-vf", f"scale={SIDE}:{SIDE}:flags=area", "-fps_mode", "passthrough",
                               "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"],
                 input=data, stdout=sp.PIPE, check=True, timeout=30).stdout
    stride = SIDE * SIDE * 3
    check(len(raw) % stride == 0, "Partial RGB tile")
    return [raw[i:i+stride] for i in range(0, len(raw), stride)]


# A byte with n low bits set makes XOR.bit_count() equal to the absolute
# difference of two quantized channel values. Ignore edges and the time pill.
LEVEL = bytes((1 << (i // 32)) - 1 for i in range(256))


def signature(rgb):
    inside = b"".join(rgb[(y * SIDE + 2) * 3:(y * SIDE + SIDE - 2) * 3]
                      for y in range(2, SIDE - 10))
    return int.from_bytes(inside.translate(LEVEL), "little")


def classify(reference, seen):
    check(len(reference) == COUNT, "Wrong reference frame count")
    models = [signature(f) for f in reference]
    variable = 0
    for model in models:
        variable |= model ^ models[0]
    check(variable.bit_count() > 1000, "Stationary reference")
    # Static bars alone are insufficient. Rank by the moving pixels and require
    # separation from all poses more than two source frames away.
    matches = []
    for frame in seen:
        value = signature(frame)
        distances = [((value ^ m) & variable).bit_count() for m in models]
        best = min(range(COUNT), key=distances.__getitem__)
        error = distances[best]
        other = min(d for i, d in enumerate(distances) if abs(i - best) > 2)
        mae = (value ^ models[best]).bit_count() * 32 / ((SIDE - 4) * (SIDE - 12) * 3)
        fraction = error / max(other, 1)
        accepted = mae < 18 and other > 0 and fraction < .89
        matches.append((best if accepted else None, round(mae, 3), round(fraction, 4), value & variable))
    return matches


def timeline(times, matches):
    check(len(times) == len(matches), "Frame count mismatch")
    trace, advances, cuts = [], [], []
    raw_changes = []
    observed = [i for i, hit in enumerate(matches) if hit[0] is not None]
    if not observed:
        return dict(status="no_reference_match", matched=0, best_mae=min(hit[1] for hit in matches))
    first, last = observed[0], observed[-1]
    total = bad = 0
    hold = first
    for i, (frame, error, ratio, pixels) in enumerate(matches):
        if i and frame is not None and matches[i-1][0] is not None and pixels != matches[i-1][3]:
            raw_changes.append(times[i])
        if i and frame == matches[i-1][0]:
            continue
        trace.append(dict(index=i, s=times[i], source=frame, mae=error, ratio=ratio))
        hold = i
        if not i or frame is None or matches[i-1][0] is None:
            continue
        previous = matches[i-1][0]
        dt = times[i] - times[i-1]
        step = (frame - previous) % COUNT
        if dt > .18 or step > math.ceil(dt * FPS * 2) + 2:
            bad += 1
            continue
        total += step
        advances.append(times[i])
        if frame < previous:
            # Demand a real tail and restart, not one stray frame at the join.
            def evidence(indexes, limit):
                phases = set()
                for j in indexes:
                    f = matches[j][0]
                    if f is None or abs(times[j]-times[i]) > .8 or not limit(f):
                        break
                    phases.add(f)
                return len(phases)
            before = evidence(range(i-1, -1, -1), lambda f: f >= COUNT-20)
            after = evidence(range(i, len(matches)), lambda f: f < 20)
            cuts.append(dict(s=times[i], previous=previous, current=frame, before=before, after=after,
                             confirmed=before >= 5 and after >= 5))
    wraps = sum(cut["confirmed"] for cut in cuts)
    tail = times[-1] - times[hold] if last == len(times)-1 else 0
    interval = times[last] - times[first]
    dense = len(observed) >= .9 * (last - first + 1)
    different = len({matches[i][0] for i in observed})
    running = len(advances) >= 12 and different >= 12 and bad <= .10 * len(advances)
    if not dense or interval < 1:
        status = "inconclusive"
    elif running:
        status = "repeated" if wraps else "played"
    elif not advances and different == 1:
        status = "still"
    else:
        status = "inconclusive"
    # A missing sticker or a sampling gap cannot serve as evidence of a freeze.
    stopped = (running and dense and tail >= 1.25 and
               all(b-a <= .15 for a, b in zip(times[hold:], times[hold+1:])) and
               (not raw_changes or raw_changes[-1] <= times[hold]))
    gaps = [b-a for a, b in zip(advances, advances[1:])]
    return dict(status=status, matched=len(observed), distinct_frames=different,
                first_s=times[first], last_s=times[last], forward_steps=len(advances),
                discontinuities=bad, last_motion_s=advances[-1] if advances else None,
                wraps=wraps, seams=cuts, source_frames_advanced=total,
                observed_periods=round(total/COUNT, 3), stopped=stopped, final_hold_s=round(tail, 4),
                matched_until_end=last == len(times)-1, quantized_pixel_changes=len(raw_changes),
                changes_per_s=round(len(advances)/interval, 3) if interval else None,
                median_change_ms=round(1000 * statistics.median(gaps), 3) if gaps else None,
                max_change_ms=round(1000 * max(gaps), 3) if gaps else None, trace=trace)


def analyze(movie, frames, times):
    probes = [locate(f) for f in frames[::HZ//2]] + [locate(frames[-1])]
    candidates = collections.Counter(p for p in probes if p is not None)
    if not candidates:
        return dict(status="no_sticker_square", matched=0), None
    box, votes = candidates.most_common(1)[0]
    x, y, w, h = box
    reference = decode(["-i", movie])
    observed = decode(["-f", "rawvideo", "-pix_fmt", "bgr0", "-s", f"{w}x{h}",
                       "-framerate", str(HZ), "-i", "pipe:0"], b"".join(tile(f, box) for f in frames))
    matches = classify(reference, observed)
    motion = timeline(times, matches)
    # Independent byte check inside the opaque square. Strip off the fourth
    # (unused X11) byte and exclude the timestamp in the bottom right corner.
    last = None
    changed = []
    interior = (x + 4, y + 4, w - 8, h - max(36, h // 5))
    for image, t, match in zip(frames, times, matches):
        if match[0] is None:
            last = None
            continue
        rgb = bytearray(tile(image, interior))
        del rgb[3::4]
        if last is not None and rgb != last:
            changed.append(t)
        last = rgb
    motion.update(tile_rgb_changes=len(changed), last_rgb_change_s=changed[-1] if changed else None)
    motion.update(box_xywh=[x+X, y+Y, w, h], box_votes=votes, probes=len(probes))
    return motion, box


def export(out, frames, times, motion, box, movie):
    from PIL import Image, ImageDraw
    path = out / "sticker.mp4"
    cmd = FF + ["-f", "rawvideo", "-pix_fmt", "bgr0", "-s", f"{W}x{H}", "-framerate", str(FPS),
                "-i", "pipe:0", "-an", "-threads", "2", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                "-crf", "17", "-maxrate", "1600k", "-bufsize", "2000k", "-preset", "veryfast",
                "-movflags", "+faststart", path]
    with sp.Popen(cmd, stdin=sp.PIPE) as encoder:
        for i in range(math.floor(times[-1]*FPS)+1):
            nearest = min(range(len(times)), key=lambda j: abs(times[j]-i/FPS))
            encoder.stdin.write(frames[nearest])
        encoder.stdin.close()
        check(encoder.wait(timeout=15) == 0 and path.stat().st_size, "No captured movie")
    # Independent reference, only for the diagnostic contact sheet.
    side = 160
    ref = sp.check_output(FF + ["-i", movie, "-vf", f"scale={side}:{side}:flags=area",
                                "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"], timeout=15)
    step = side * side * 3
    check(len(ref) == COUNT * step, "Unexpected reference sheet")
    trace = [p for p in motion.get("trace", []) if p["source"] is not None]
    if not trace:
        Image.frombytes("RGB", (side, side), ref[:step]).save(out/"source.png")
        return
    seam = next((p["s"] for p in motion["seams"] if p["confirmed"]), None)
    targets = ([motion["first_s"], seam-1, seam-.20, seam-.05, seam, seam+.15, seam+.9, motion["last_s"]]
               if seam else [motion["first_s"] + (motion["last_s"]-motion["first_s"])*i/7 for i in range(8)])
    sheet = Image.new("RGB", (side * len(targets), side * 2 + 20), "#232629")
    draw = ImageDraw.Draw(sheet)
    for i, t in enumerate(targets):
        j = min(range(len(times)), key=lambda k: abs(times[k] - t))
        item = next(p for p in reversed(motion["trace"]) if p["index"] <= j)
        frame = item["source"]
        captured = Image.frombytes("RGB", box[2:], tile(frames[j], box), "raw", "BGRX")
        sheet.paste(captured.resize((side, side)), (side*i, 0))
        draw.text((side*i+6, side+3), f"{times[j]:.3f}s  source {frame}", fill="white")
        if frame is not None:
            model = Image.frombytes("RGB", (side, side), ref[frame*step:(frame+1)*step])
            sheet.paste(model, (side*i, side+20))
    sheet.save(out / "poses.png")


def one(spec):
    import psutil
    cache, seed = Path.home(), Path(spec["seed"])
    check(Path.cwd() == cache and cache.name == "run-sticker" and seed == cache.parent/"input"
          and os.environ.get("DISPLAY"), "Expected the private test session")
    os.environ["STRESS_CHAT_CACHE"] = str(cache)
    launcher, _ = tools(spec["source"])
    launcher.SEED = seed
    app, out = Path(spec["app"]), Path(spec["out"])
    log, fallback = cache/"app.log", cache/"fallback.log"
    info = dict(sticker=source(seed), rust_only=spec["strict"], peer=cap.PEER, rate=0)
    profile, home, peer, env = launcher.isolated(argparse.Namespace(channel=False, count=1, night=False, action="check"), 0)
    check(profile.startswith("stress-") and home.is_relative_to(cache) and peer == cap.PEER
          and env["TG_OFFLINE_SEED_STRESS_RATE"] == "0" and env["TG_OFFLINE_SEED_STRESS"] == "1"
          and not any(k.startswith(("TG_SAMPLE_", "TG_HEADER_")) for k in env), "Not a stock isolated profile")
    env.update(TG_RUST_ONLY=spec["strict"], TG_RUST_UI_FALLBACK=str(fallback), LD_LIBRARY_PATH=str(app.parent))
    cmd = launcher.desktop_command(app, home, profile, peer, False)
    check(cmd[1:] == ["--root", str(home/profile), "--sample", str(seed), "--open",
                      "chat.screen", "--peer", str(cap.PEER), "--day"], "Unexpected Telegram command")
    def opened():
        return launcher.opened(home/profile, peer)
    with cap.process(["openbox", "--sm-disable"]):
        cap.wait_until(lambda: "window id #" in cap.command("xprop", "-root", "_NET_SUPPORTING_WM_CHECK"), "WM start")
        with log.open("wb") as stream, cap.process(cmd, env, stream) as child:
            cap.verify(child, cmd)
            win = cap.Window(child.pid)
            sp.run(["xdotool", "mousemove", "--window", win.wid, "145", "24"], check=True, timeout=5)
            cap.wait_ready(child, log, opened, 1, 0)
            cap.verify(child, cmd)
            sticker.mapped(child.pid, app)
            check(cap.command("xdotool", "getactivewindow") == win.wid, "Window not active")
            frames, times, stats = record(win, psutil.Process(child.pid))
            cap.verify(child, cmd)
            check(opened() and cap.command("xdotool", "getactivewindow") == win.wid, "Lost chat.screen")
            win.snapshot(out/"window.png")
    movie = seed / "sticker.webm"
    check(sticker.sha(movie) == info["sticker"]["webm_sha256"], "WebM changed during playback")
    webm = movie.read_bytes()
    matches = local = 0
    for p in home.rglob("*"):
        if p.is_file() and p.stat().st_size == len(webm) and p.resolve().is_relative_to(home) and p.read_bytes() == webm:
            matches += 1
            local += int("9105" in p.name)
    with log.open("rb") as stream:
        counts = dict(header_override=0, webm_error=0, media_error=0)
        for line in stream:
            lower = line.lower()
            counts["header_override"] += int(b"headerfixture:" in lower)
            if any(word in lower for word in (b"error", b"fail", b"panic")):
                counts["webm_error"] += int(any(k in lower for k in (b"webm", b"vp9", b"lottie")))
                counts["media_error"] += int(b"media" in lower)
    check(not counts["header_override"], "Unexpected sample header override")
    if fallback.exists():
        with fallback.open("rb") as stream:
            counts["fallback_lines"] = sum(1 for _ in stream)
    motion, box = analyze(movie, frames, times)
    info.update(measurement=stats, timestamps_s=times, motion=motion, log_counts=counts,
                stored_webm_matches=matches, stored_webm_matches_9105=local, opened=True,
                telegram_sha256=sticker.sha(app), loom_sha256=sticker.sha(app.parent/"libloom_gpui.so"))
    (out/"result.json").write_text(json.dumps(info, indent=2)+"\n")
    export(out, frames, times, motion, box, movie)
    (cache/"sample.json").write_text(json.dumps(info))


def run():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("source", type=Path)
    parser.add_argument("telegram", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--normal", action="store_true", help="set TG_RUST_ONLY=0 instead of the launcher's 1")
    args = parser.parse_args()
    src, app, out = (p.resolve() for p in (args.source, args.telegram, args.output))
    check(app.name == "Telegram" and os.access(app, os.X_OK) and (app.parent/"libloom_gpui.so").is_file(),
          "Expected a full Linux Telegram release with libloom_gpui.so")
    out.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="sticker-play-") as directory:
        root = Path(directory).resolve()
        os.environ["STRESS_CHAT_CACHE"] = str(root)
        launcher, rows = tools(src)
        seed, cache = root/"input", root/"run-sticker"
        launcher.fixtures.prepare(seed, rows)
        source(seed)
        cache.mkdir(mode=0o700)
        # Reuse Capture's isolated Xvfb/dbus worker, directing it to this entry point.
        cap.SCRIPT = Path(__file__).resolve()
        result = cap.run_one(cache, dict(source=str(src), app=str(app), out=str(out), seed=str(seed),
                                         strict="0" if args.normal else "1"))
    motion = result["motion"]
    print("sticker", {k: v for k, v in motion.items() if k != "trace"}, result["measurement"],
          "WebM copies", result["stored_webm_matches"], result["log_counts"])
    check(result["stored_webm_matches"] > 0, "Original WebM not found in the disposable account")
    check(motion["status"] in ("played", "repeated"), "Sticker playback not established, inspect result.json and sticker.mp4")


if __name__ == "__main__":
    os.umask(0o077)
    check(sys.platform == "linux" and os.getuid() != 0, "Unprivileged Linux only")
    cap.offline()
    if sys.argv[1:2] == ["--one"]:
        one(json.loads(sys.argv[2]))
    else:
        run()
