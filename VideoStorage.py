#!/usr/bin/python3
"""Verify the WebM input, media storage and every displayed pose in Telegram.

The desktop host calls prepareAccountMedia(), which enables encrypted writes.
A byte-for-byte plaintext copy inside the account is therefore not expected.
Observe the isolated fixture reads only while Telegram runs, outside the test's
own hashing, ffprobe and decoding. Keep all VideoSticker measurements.

  /usr/bin/python3 -Bu VideoStorage.py SOURCE /path/to/Telegram NEW_OUTPUT [--normal]
Place next to VideoSticker.py, StickerPlay.py and Capture.py. Run as an
unprivileged user in the same private Linux network namespace as StickerPlay.
"""
import argparse
import contextlib
import ctypes
import json
import os
from pathlib import Path
import re
import struct
import subprocess as sp
import sys
import tempfile

sys.dont_write_bytecode = True
import Capture as cap
from Capture import check
import StickerPlay as sticker
from VideoSticker import COUNT, analyze, export, record, source, tools


# Linux inotify. Each watch is on a single input file in our disposable seed.
# No other processes in the harness read either input while the watches exist.
EVENT = struct.Struct("=iIII")
READ_EVENTS = {0x20: "open", 0x01: "access", 0x10: "close_read"}
UNEXPECTED = 0x02 | 0x04 | 0x08 | 0x400 | 0x800  # modify, metadata, writable close, delete, move


def input_events(paths, blocks):
    events = {name: [] for name in paths.values()}
    for block in blocks:
        offset = 0
        while offset < len(block):
            wd, mask, _, size = EVENT.unpack_from(block, offset)
            offset += EVENT.size + size
            # This also fails closed on IN_Q_OVERFLOW and IN_IGNORED.
            check(wd in paths and mask in READ_EVENTS and not size, "Seed changed or watch lost")
            events[paths[wd]].append(READ_EVENTS[mask])
    return events


@contextlib.contextmanager
def observe(seed):
    libc = ctypes.CDLL(None, use_errno=True)
    libc.inotify_add_watch.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_uint32]
    fd = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
    check(fd >= 0, f"Could not open inotify, errno {ctypes.get_errno()}")
    report, paths = {}, {}
    try:
        for name in ("sticker.webm", "stress.json"):
            path = seed / name
            check(path.is_file() and not path.is_symlink() and path.stat().st_nlink == 1, "Invalid seed")
            wd = libc.inotify_add_watch(fd, os.fsencode(path), sum(READ_EVENTS) | UNEXPECTED)
            check(wd >= 0 and wd not in paths, f"Cannot watch seed, errno {ctypes.get_errno()}")
            paths[wd] = name
        yield report
        blocks = []
        while True:
            try:
                blocks.append(os.read(fd, 65536))
            except BlockingIOError:
                break
        report.update(input_events(paths, blocks))
    finally:
        os.close(fd)


def read_confirmed(events):
    # inotify can combine repeated access events. Require an ordered complete read.
    opened = accessed = False
    for event in events:
        if event == "open":
            opened, accessed = True, False
        elif event == "access" and opened:
            accessed = True
        elif event == "close_read":
            if accessed:
                return True
            opened = False
    return False


def media_inventory(root, movie):
    # Inspect only the sample's postbox media files, never any keys or databases.
    # A name containing the resource number is diagnostic. Names are not an API.
    dirs = files = exact = 0
    sizes = []
    for media in root.glob("account-*/postbox/media"):
        check(media.resolve().is_relative_to(root) and not media.is_symlink(), "Unexpected media path")
        dirs += 1
        for file in media.iterdir():
            if file.is_symlink() or not file.is_file():
                continue
            size = file.stat().st_size
            files += int(size > 0)
            if re.search(r"(?<!\d)9105(?!\d)", file.name):
                sizes.append(size)
            if size == movie.stat().st_size and sticker.sha(file) == sticker.sha(movie):
                exact += 1
    return dict(account_media_dirs=dirs, nonempty_media_files=files, resource_9105_sizes=sorted(sizes),
                plaintext_webm_copies=exact, input_bytes=movie.stat().st_size)


def verify_result(result):
    events = result["seed_events"]
    check(all(read_confirmed(events.get(key, [])) for key in ("sticker.webm", "stress.json")),
          "Did not observe input reads during Telegram startup")
    storage = result["storage"]
    check(storage["nonempty_media_files"] > 0 and storage["plaintext_webm_copies"] == 0,
          "Missing account media or unexpected plaintext WebM in the media store")
    motion = result["motion"]
    check(motion["status"] == "repeated" and motion["wraps"] >= 1 and motion["matched_until_end"]
          and not motion["stopped"] and motion["matched"] >= .85 * result["measurement"]["samples"]
          and {p["source"] for p in motion["trace"] if p["source"] is not None} == set(range(COUNT)),
          "Could not substantiate all 72 source frames and a repeat in the window")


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
    check(info["sticker"] == spec["expected"], "Input changed before the Xvfb session")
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
        with log.open("wb") as stream, observe(seed) as events, cap.process(cmd, env, stream) as child:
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
    check(source(seed) == spec["expected"], "Seed changed during playback")
    info.update(seed_events=events, storage=media_inventory(home/profile, movie), seed_unchanged=True)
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
        expected = source(seed)
        cache.mkdir(mode=0o700)
        # Reuse Capture's isolated Xvfb/dbus worker, directing it to this entry point.
        cap.SCRIPT = Path(__file__).resolve()
        result = cap.run_one(cache, dict(source=str(src), app=str(app), out=str(out), seed=str(seed),
                                         expected=expected, strict="0" if args.normal else "1"))
    motion = result["motion"]
    print("sticker", {k: v for k, v in motion.items() if k != "trace"}, result["measurement"],
          "input", result["seed_events"], "storage", result["storage"], result["log_counts"])
    verify_result(result)


if __name__ == "__main__":
    os.umask(0o077)
    check(sys.platform == "linux" and os.getuid() != 0, "Unprivileged Linux only")
    cap.offline()
    if sys.argv[1:2] == ["--one"]:
        one(json.loads(sys.argv[2]))
    else:
        run()
