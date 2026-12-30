#!/usr/bin/python3
"""Measure a real TGS message in Telegram Linux at a27693284. No client changes.

Under unshare --net as a non-root user, with Capture.py in this directory:
  /usr/bin/python3 -Bu StickerPlay.py APP_SOURCE /path/to/Telegram NEW_OUTPUT [--normal]

The stock stress-chat launcher uses TG_RUST_ONLY=1. --normal selects 0.
The Xvfb/dbus session, seed, application logs and account are disposable.
Only the application's own window, public fixture metadata and counts leave it.
"""
import argparse
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess as sp
import sys
import tempfile
import time

sys.dont_write_bytecode = True
import Capture as cap
from Capture import check

W, H = cap.SIZE
LEFT, TOP, BOTTOM = 300, 65, 578
WIDTH = W - LEFT
HZ, SECONDS = 12, 5
TGS = "ad39776e1b5ff6a444ba14a83a019e3518baa7a590ff5e68f43cfdc150e0c625"
ROWS = [dict(kind="stickers", style="animated", author=0, reactions=1)]


def sha(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for buf in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(buf)
    return digest.hexdigest()


def tools(src):
    launcher = cap.load_tools(src)
    folder = Path(src) / "tools/stress-chat"
    for module in (launcher, launcher.fixtures):
        check(Path(module.__file__).resolve().parent == folder, "Unexpected stress-chat module")
    check(launcher.fixtures.history(1, only=("stickers",)) == ROWS, "Expected the original animated sticker row")
    return launcher


def source(seed):
    plan = json.loads((seed / "stress.json").read_bytes())
    data = (seed / "sticker.tgs").read_bytes()
    check(plan["rows"] == ROWS and not plan.get("stickerSet") and plan["sizes"]["sticker.tgs"] == len(data),
          "Unexpected stress-chat plan")
    check(hashlib.sha256(gzip.decompress(data)).hexdigest() == TGS, "Unexpected Lottie data")
    return dict(rows=ROWS, local_file_id=9007, mime="application/x-tgsticker", pixels=512,
                frames=60, fps=30, tgs_sha256=hashlib.sha256(data).hexdigest(),
                lottie_sha256=TGS, plan_sha256=sha(seed / "stress.json"))


# BGRX color masks for the three layers of fixtures.animation().
def colors(*bounds):
    return [bytes(int(lo <= i <= hi) for i in range(256)) for lo, hi in bounds]


BLUE = colors((202, 255), (149, 211), (5, 85))
WHITE = colors((225, 255), (225, 255), (225, 255))
ORANGE = colors((20, 106), (83, 169), (212, 255))


def mask(raw, bands):
    bits = -1
    for i, lut in enumerate(bands):
        bits &= int.from_bytes(raw[i::4].translate(lut), "little")
    return bits.to_bytes(len(raw)//4, "little")


def indices(bits):
    return {match.start() for match in re.finditer(b"\x01", bits)}


def discs(raw):
    # The message pane excludes the chat list, header and text input.
    points = indices(mask(raw[4*WIDTH*TOP:4*WIDTH*BOTTOM], BLUE))
    while points:
        group = [points.pop()]
        for p in group:
            for q in (p-1, p+1, p-WIDTH, p+WIDTH):
                if q in points:
                    points.remove(q)
                    group.append(q)
        if len(group) < 500:
            continue
        xs, ys = zip(*((p % WIDTH, p // WIDTH) for p in group))
        d, h = max(xs)-min(xs)+1, max(ys)-min(ys)+1
        if not (32 <= d <= 156 and abs(h-d) <= 3 and .59*d*d < len(group) < .84*d*d):
            continue
        x, y = (max(xs)+min(xs))//2, TOP+(max(ys)+min(ys))//2
        if d <= x < WIDTH-d and TOP+d <= y < BOTTOM-d:
            yield x, y, d


def crop(raw, x, y, d):
    return b"".join(raw[(v*WIDTH+x-d)*4:(v*WIDTH+x+d)*4] for v in range(y-d, y+d))


def measure(raw, anchor):
    # One fixed box throughout, with a stable blue ring between highlight and edge.
    x, y, d = anchor
    tile = crop(raw, x, y, d)
    side = 2*d
    blue = mask(tile, BLUE)
    ring = [i*math.tau/40 for i in range(40)]
    if sum(blue[(d+round(.425*d*math.sin(a)))*side+d+round(.425*d*math.cos(a))] for a in ring) < 39:
        return None

    def point(bands, radius, area):
        pixels = {p for p in indices(mask(tile, bands))
                  if (p % side-d)**2+(p//side-d)**2 < (radius*d)**2}
        if not area[0]*d*d <= len(pixels) <= area[1]*d*d:
            return None
        dx = sum(p % side-d for p in pixels)/len(pixels)
        dy = sum(p//side-d for p in pixels)/len(pixels)
        return math.atan2(dy, dx), math.hypot(dx, dy)/d, pixels

    # Disc diameter 250, white center (-40,-35), orange center (0,-184).
    shine = point(WHITE, .40, (.033, .096))
    moon = point(ORANGE, 1, (.088, .222))
    if not shine or not moon or not (.15 < shine[1] < .28 and .61 < moon[1] < .86):
        return None
    phase = -math.pi/2 - math.atan2(-35, -40)
    if abs(math.remainder(moon[0]-shine[0]-phase, math.tau)) > .22:
        return None
    return shine, moon, blue


def analyze(frames, times):
    probes = list(range(len(frames)-1, -1, -HZ//2))
    choices = [p for i in probes for p in discs(frames[i]) if measure(frames[i], p)]
    if not choices:
        n = sum(1 for i in probes for _ in discs(frames[i]))
        return dict(status="disc_without_matching_layers" if n else "no_sticker_disc", probes=len(probes), discs=n)
    anchor = max(choices, key=choices.count)
    x, y, d = anchor
    track = []
    previous = None
    travel = 0.0
    steps = changed = backward = 0
    last_step = None
    for i, (raw, t) in enumerate(zip(frames, times)):
        hit = measure(raw, anchor)
        if not hit:
            previous = None
            continue
        shine, moon, blue = hit
        sample = dict(index=i, s=t, white_rad=round(shine[0], 4), orange_rad=round(moon[0], 4))
        if previous:
            prev, old, base = previous
            flips = sum(blue[p] for p in prev[2]) + sum(base[p] for p in shine[2])
            outer = len(old[2] ^ moon[2])
            turn = math.remainder(moon[0]-old[0], math.tau)
            inner = math.remainder(shine[0]-prev[0], math.tau)
            sample.update(white_blue_swaps=flips, orange_mask_flips=outer)
            if (t-times[i-1] < .35 and abs(turn-inner) < .18 and .04 < abs(turn) < 1.4
                    and flips >= .004*d*d and outer >= .012*d*d):
                travel += turn
                changed += flips
                steps += 1
                backward += int(turn < 0)
                last_step = t
        track.append(sample)
        previous = hit
    sectors = len({int((p["orange_rad"] % math.tau)*24/math.tau) for p in track})
    turns = travel/math.tau
    if steps >= 7 and sectors >= 8 and turns >= .35 and backward <= steps*.15:
        status = "repeated" if turns >= 1.2 else "played"
    elif len(track) >= HZ and sectors <= 2 and not steps:
        status = "still"
    else:
        status = "inconclusive"
    return dict(status=status, center_xy=[LEFT+x, y], blue_diameter=d, paired=len(track),
                sectors_of_24=sectors, coherent_steps=steps, reverse_steps=backward,
                turns_observed=round(turns, 3), last_motion_s=last_step,
                white_blue_swaps=changed, trace=track)


def record(win, proc):
    frames, times = [], []
    win.start()
    start = cap.snapshot(proc)
    damage = 0
    for i in range(HZ*SECONDS):
        damage += win.until(start[0]+i/HZ) or 0
        shot = win.win.get_image(LEFT, 0, WIDTH, H, win.x.ZPixmap, 0xffffffff)
        now = time.monotonic()
        check(shot and len(shot.data) == WIDTH*H*4, "Missing X11 window pixels")
        frames.append(shot.data)
        times.append(round(now-start[0], 5))
    finish = cap.snapshot(proc)
    damage += win.drain()
    return frames, times, dict(samples=len(frames), sample_hz=HZ, elapsed_s=round(finish[0]-start[0], 4),
                               max_gap_s=round(max(b-a for a, b in zip(times, times[1:])), 4),
                               damage_events=damage if win.valid else None, cpu_pct=cap.cpu_pct(start, finish, 1),
                               main_pct=cap.cpu_pct(start, finish, 2), rss_mib=round(finish[3], 2))


def export(out, frames, times, motion):
    # Encoding and analysis happen after Telegram exits. Keep actual timestamps
    # in JSON. The video selects the nearest real capture at each playback time.
    from PIL import Image
    path = out / "sticker.mp4"
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-f", "rawvideo", "-pix_fmt", "bgr0", "-s", f"{WIDTH}x{H}",
           "-framerate", str(HZ), "-i", "pipe:0", "-an", "-threads", "2", "-c:v", "libx264", "-pix_fmt", "yuv420p",
           "-crf", "15", "-maxrate", "2300k", "-bufsize", "2000k", "-preset", "veryfast", "-movflags", "+faststart", path]
    with sp.Popen(cmd, stdin=sp.PIPE) as encoder:
        for i in range(HZ*SECONDS):
            j = min(range(len(times)), key=lambda k: abs(times[k]-i/HZ))
            encoder.stdin.write(frames[j])
        encoder.stdin.close()
        check(encoder.wait(timeout=12) == 0 and path.stat().st_size > 0, "MP4 unavailable")
    if motion.get("trace"):
        x, y = motion["center_xy"]
        d = motion["blue_diameter"]
        strip = Image.new("RGB", (12*d, 2*d))
        for i in range(6):
            j = min(motion["trace"], key=lambda p: abs(p["s"]-motion["trace"][0]["s"]-i/3))["index"]
            tile = crop(frames[j], x-LEFT, y, d)
            strip.paste(Image.frombytes("RGB", (2*d, 2*d), tile, "raw", "BGRX"), (i*2*d, 0))
        strip.save(out / "poses.png")


def mapped(pid, app):
    paths = {Path(s.split(maxsplit=5)[5]) for s in Path(f"/proc/{pid}/maps").read_text().splitlines()
             if s.endswith("/libloom_gpui.so")}
    check(len(paths) == 1 and next(iter(paths)).samefile(app.parent/"libloom_gpui.so"),
          "Unexpected Loom shared library")


def one(spec):
    import psutil
    cache, seed = Path.home(), Path(spec["seed"])
    check(Path.cwd() == cache and cache.name == "run-sticker" and seed == cache.parent/"input"
          and os.environ.get("DISPLAY"), "Expected the private test session")
    os.environ["STRESS_CHAT_CACHE"] = str(cache)
    launcher = tools(spec["source"])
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
            cap.wait_ready(child, log, opened, 1, 0)
            cap.verify(child, cmd)
            mapped(child.pid, app)
            check(cap.command("xdotool", "getactivewindow") == win.wid, "Window not active")
            frames, times, stats = record(win, psutil.Process(child.pid))
            cap.verify(child, cmd)
            check(opened() and cap.command("xdotool", "getactivewindow") == win.wid, "Lost chat.screen")
            win.snapshot(out/"window.png")
    # Only look for exact copies of the original TGS in the private synthetic account.
    tgs = (seed/"sticker.tgs").read_bytes()
    matches = local = 0
    for p in home.rglob("*"):
        if p.is_file() and p.stat().st_size == len(tgs) and p.resolve().is_relative_to(home) and p.read_bytes() == tgs:
            matches += 1
            local += int("9007" in p.name)
    with log.open("rb") as stream:
        counts = dict(header_override=0, lottie_error=0, media_error=0)
        for line in stream:
            lower = line.lower()
            counts["header_override"] += int(b"headerfixture:" in lower)
            if any(word in lower for word in (b"error", b"fail", b"panic")):
                counts["lottie_error"] += int(b"lottie" in lower)
                counts["media_error"] += int(b"media" in lower)
    check(not counts["header_override"], "Unexpected sample header override")
    if fallback.exists():
        with fallback.open("rb") as stream:
            counts["fallback_lines"] = sum(1 for _ in stream)
    motion = analyze(frames, times)
    info.update(measurement=stats, timestamps_s=times, motion=motion, log_counts=counts,
                stored_tgs_matches=matches, stored_tgs_matches_9007=local, opened=True,
                telegram_sha256=sha(app), loom_sha256=sha(app.parent/"libloom_gpui.so"))
    (out/"result.json").write_text(json.dumps(info, indent=2)+"\n")
    export(out, frames, times, motion)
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
        launcher = tools(src)
        seed, cache = root/"input", root/"run-sticker"
        launcher.fixtures.prepare(seed, launcher.fixtures.history(1, only=("stickers",)))
        source(seed)
        cache.mkdir(mode=0o700)
        # Reuse Capture's isolated Xvfb/dbus worker, directing it to this entry point.
        cap.SCRIPT = Path(__file__).resolve()
        result = cap.run_one(cache, dict(source=str(src), app=str(app), out=str(out), seed=str(seed),
                                         strict="0" if args.normal else "1"))
    motion = result["motion"]
    print("sticker", {k: v for k, v in motion.items() if k != "trace"}, result["measurement"],
          "TGS copies", result["stored_tgs_matches"], result["log_counts"])
    check(motion["status"] in ("played", "repeated"), "Sticker playback not established, inspect result.json and sticker.mp4")


if __name__ == "__main__":
    os.umask(0o077)
    check(sys.platform == "linux" and os.getuid() != 0, "Unprivileged Linux only")
    cap.offline()
    if sys.argv[1:2] == ["--one"]:
        one(json.loads(sys.argv[2]))
    else:
        run()
