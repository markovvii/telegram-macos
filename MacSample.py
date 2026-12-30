#!/usr/bin/env python3
"""Exercise the native Debug app on an isolated GitHub macos-26-intel runner.

python3 -B MacSample.py --root "$PWD" --app "$APP" --out "$RUNNER_TEMP/mac-sample-evidence"
"""

import argparse
import base64
import ctypes
import json
import os
import plistlib
import re
import runpy
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace


PEER = (2 << 32) + 7770400
VIDEO = "Orbit window probe"
PROFILE = "(version 1)(allow default)(deny network-outbound (remote ip))(deny network-inbound (local ip))"


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


def wait(message, probe, seconds=6):
    end = time.monotonic() + seconds
    while True:
        value = probe()
        if value:
            return value
        check(time.monotonic() < end, message)
        time.sleep(.10)


def history(kind):
    if kind == "voice":
        return [dict(kind="voice", author=1, reactions=1)]
    return [dict(kind="plain", text=f"Orbit sample {i}", author=1, reactions=1)
            for i in range(1, 5)] + [dict(kind="videos", text=VIDEO, author=1, reactions=1)]


class Point(ctypes.Structure):
    _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]


class Rect(ctypes.Structure):
    _fields_ = [("origin", Point), ("size", Point)]


def position_cursor(window, x, y):
    # SVideoController checks the actual window pointer even for inspector mouseMoved.
    cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
    cg.CGMainDisplayID.restype = ctypes.c_uint32
    cg.CGDisplayBounds.argtypes = [ctypes.c_uint32]
    cg.CGDisplayBounds.restype = Rect
    cg.CGWarpMouseCursorPosition.argtypes = [Point]
    size = cg.CGDisplayBounds(cg.CGMainDisplayID()).size
    left, bottom = window["frame"][:2]
    target = Point(left + x, size.y - bottom - window["content"][3] + y)
    check(0 <= target.x < size.x and 0 <= target.y < size.y, "Sample control is outside the runner display")
    check(cg.CGWarpMouseCursorPosition(target) == 0, "Could not move the runner pointer to the control")


def pixels(png):
    with tempfile.TemporaryDirectory() as folder:
        dest = Path(folder) / "crop.bmp"
        subprocess.run(["/usr/bin/sips", "-s", "format", "bmp", str(png), "--out", str(dest)],
                       check=True, stdout=subprocess.DEVNULL, timeout=10)
        buf = dest.read_bytes()
    offset = struct.unpack_from("<I", buf, 10)[0]
    width, signed_height, planes, bits, compression = struct.unpack_from("<iiHHI", buf, 18)
    check(buf[:2] == b"BM" and planes == 1 and bits in (24, 32) and compression in (0, 3), "Unexpected sips output")
    height, step = abs(signed_height), bits // 8
    stride = (width * step + 3) & ~3
    check(width > 0 and height > 0 and offset + stride * height <= len(buf), "Empty or short slider crop")
    rows = []
    for y in range(height):
        start = offset + stride * (height - y - 1 if signed_height > 0 else y)
        rows.append([tuple(buf[i:i + 3][::-1]) for i in range(start, start + width * step, step)])
    return rows


def volume_readback(rows):
    # The stock VolumeControl has an 18pt blue ring and a 60pt track inside 30x100pt.
    h, w = len(rows), len(rows[0])
    check(abs(w / h - .30) < .04, "Expected the native vertical volume control")
    weights = []
    for row in rows:
        ink = [max(0, b - r - 28) for x, (r, g, b) in enumerate(row) if .13 < abs((x + .5) / w - .5) < .34]
        weights.append(sum(ink))
    check(sum(weights) > 300, "Could not identify the accent ring in the volume control")
    center = sum((y + .5) * weight for y, weight in enumerate(weights)) / sum(weights) / h
    return round((.8 - center) / .6, 3)


def progress_readback(rows, video):
    # Light theme. The player paints the played segment in text ink, the gallery in white.
    h, w = len(rows), len(rows[0])
    check(w > 60 and w > 3 * h, "Expected a horizontal progress control")
    extent = 0
    for row in rows[int(h * .3):int(h * .7) + 1]:
        for x in range(int(.04 * w), w):
            if (min(row[x]) < 234 if video else max(row[x]) > 104):
                break
            extent = max(extent, x + 1)
    return round(extent / w, 3)


def clock(text):
    match = re.fullmatch(r"0{1,2}:([0-5][0-9])", text.strip())
    return int(match[1]) if match else None


def control(page, name, role=None, label=None):
    found = [e for e in page.shown if e.id == name and not e.data.get("disabled")
             and (role is None or e.data.get("role") == role)
             and (label is None or e.data.get("label") == label)]
    return found[0] if len(found) == 1 else None


class Driver:
    def __init__(self, launcher, live, pid, out):
        self.out, self.live = out, live
        self.send = runpy.run_path(str(launcher.ROOT / "tools/tgdev/tgdev"))["send"]
        info = launcher.session_home() / "Library/Application Support/Telegram Desktop Dev"
        info = info / ("inspector-" + launcher.session_home().name + ".json")
        wait("Inspector did not start in the isolated profile", info.is_file)
        os.environ.update(TGDEV_INFO=str(info), TGDEV_EXPECT_PID=str(pid))
        pong = self.ask("ping")
        check(pong["pid"] == pid and pong["input"], "Wrong inspector process or input disabled")
        wait("Synthetic chat did not become active", lambda: self.ask("screens").get("chat") == PEER)
        self.main = wait("The seeded history is not visible", self.chat_window)
        self.events = []

    def ask(self, cmd, **args):
        reply = self.send(dict(cmd=cmd, **args), 12)
        check(reply.get("ok"), f"Inspector {cmd} failed ({reply.get('error')})")
        return reply

    def windows(self):
        return self.ask("windows")["windows"]

    def tree(self, window):
        return self.live.Page(self.ask("tree", window=window, limit=3200, tokens=160000))

    def chat_window(self):
        for window in self.windows():
            if window.get("main") or window.get("key"):
                page = self.tree(window["id"])
                if page.rows and page.find("history"):
                    return window["id"]

    def event(self, stage, **facts):
        entry = dict(stage=stage, **facts)
        print(json.dumps(entry), flush=True)
        self.events.append(entry)
        (self.out / "events.json").write_text(json.dumps(self.events, indent=2))

    def frame_action(self, page, frame, hover=False, fraction=None, vertical=False):
        window = page.meta["window"]
        x, y, w, h = frame
        if vertical:
            x, y = x + w / 2, y + h * (.8 - .6 * fraction)
        else:
            x, y = x + w * (.5 if fraction is None else fraction), y + h / 2
        check(0 <= x < window["content"][2] and 0 <= y < window["content"][3], "Target outside window content")
        position_cursor(window, x, y)
        self.ask("click", window=window["id"], point=[x, y], gesture="hover")
        if not hover:
            self.ask("click", window=window["id"], point=[x, y], gesture="click" if vertical else "drag")

    def action(self, page, name, role, label=None, hover=False, fraction=None):
        target = control(page, name, role, label)
        check(target, f"Missing or ambiguous active control #{name} ({role}, {label})")
        self.frame_action(page, target.frame, hover, fraction, name == "slider")

    def shot(self, page, stage, name=None):
        target = dict(id=name) if name else {}
        shot = self.ask("shot", window=page.meta["window"]["id"], **target)
        path = self.out / (stage + ".png")
        path.write_bytes(base64.b64decode(shot["png"], validate=True))
        return path

    def voice_page(self, label):
        def find():
            p = self.tree(self.main)
            if control(p, "play", "button", label) and control(p, "progress", "slider", "Playback Position"):
                return p
        return wait("Missing audio bar with " + label, find, 10)

    def voice_time(self, page):
        children = [e for row in page.rows for e in page.children(row)]
        voice = [e for e in children if any(name.startswith("VoiceMessage") for name in e.data.get("components", []))]
        values = {clock(e.text) for e in voice or children}
        times = [n for n in values if n is not None and n <= 12]
        return times[0] if len(times) == 1 else None

    def voice(self):
        self.action(self.voice_page("Pause"), "play", "button", "Pause")
        for stage, fraction in (("voice-forward", .72), ("voice-back", .19)):
            self.action(self.voice_page("Play"), "progress", "slider", "Playback Position", hover=True)
            time.sleep(.4)
            self.action(self.voice_page("Play"), "progress", "slider", "Playback Position", fraction=fraction)
            def reached():
                p = self.voice_page("Play")
                seconds = self.voice_time(p)
                return p if seconds is not None and abs(seconds - 12 * fraction) <= .8 else None
            p = wait("Message timer did not follow " + stage, reached)
            time.sleep(.6)
            p = reached()
            check(p, "Voice playback moved while paused")
            fill = progress_readback(pixels(self.shot(p, stage + "-bar", "progress")), False)
            self.event(stage, target=fraction, fill=fill, seconds=self.voice_time(p))
            check(abs(fill - fraction) < .07, "Voice progress fill did not follow the seek")
            self.shot(p, stage)
        start = self.voice_time(p)
        self.action(p, "play", "button", "Play")
        wait("Voice did not advance after resuming", lambda: (self.voice_time(self.voice_page("Pause")) or 0) > start)
        self.action(self.voice_page("Pause"), "play", "button", "Pause")
        self.voice_page("Play")
        self.event("voice-resumed")

    def volume_panel(self):
        def visible():
            for window in self.windows():
                p = self.tree(window["id"])
                slider = control(p, "slider", "slider", "Volume")
                if slider and slider.frame[3] > slider.frame[2]:
                    return p
        panel = visible()
        if panel:
            return panel
        p = self.tree(self.main)
        self.action(p, "volume", "button", "Volume", hover=True)
        return wait("The volume popover did not open", visible)

    def volume(self):
        self.volume_panel()
        time.sleep(.4)
        initial = volume_readback(pixels(self.shot(self.volume_panel(), "volume-initial", "slider")))
        check(-.05 <= initial <= 1.05, "Initial volume knob was outside the track")
        self.event("volume-initial", readback=initial)
        levels = [("volume-low", .2), ("volume-high", .8)]
        if initial < .5:
            levels.reverse()
        if abs(levels[-1][1] - initial) > .15:
            levels.append(("volume-restored", min(1., max(0., round(initial, 1)))))
        for stage, target in levels:
            self.action(self.volume_panel(), "slider", "slider", "Volume", fraction=target)
            time.sleep(.35)
            p = self.volume_panel()
            level = volume_readback(pixels(self.shot(p, stage, "slider")))
            self.event(stage, target=target, readback=level)
            check(abs(level - target) < .12, "Volume knob did not follow the selected level")

    def open_video(self):
        def find():
            p = self.tree(self.main)
            rows = p.messages(VIDEO)
            if len(rows) == 1:
                # Use the same attachment selector as stress-chat's native view_media.
                items = [e for e in p.children(rows[0]) if e.kind in ("media", "image")
                         and e.frame[2] > 100 and 1.7 < e.frame[2] / e.frame[3] < 1.85]
                if items:
                    return p, items[-1]
        p, attachment = wait("The seeded video attachment is missing", find, 10)
        self.frame_action(p, attachment.frame)

    def video_page(self, pip, label):
        def find():
            for w in self.windows():
                if pip:
                    if w["class"].split(".")[-1] != "MacMediaWindow":
                        continue
                elif w["title"] != "Media Viewer":
                    continue
                p = self.tree(w["id"])
                play = "pipPlayOrPause" if pip else "playOrPause"
                toggle = "pipExpand" if pip else "togglePip"
                if control(p, play, "button", label) and control(p, toggle, "button"):
                    return p
                overlays = [s for s in p.meta["loom"] if s.get("screen") == "gallery.video"]
                if len(overlays) == 1:
                    self.frame_action(p, overlays[0]["frame"], hover=True)
                elif pip:
                    self.frame_action(p, w["content"], hover=True)
                elif p.find("galleryItem"):
                    self.frame_action(p, p.find("galleryItem").frame, hover=True)
        return wait(f"Missing {'PiP' if pip else 'gallery'} controls with {label}", find, 10)

    def video_time(self, p, pip):
        timer = p.find("pipCurrentTime" if pip else "currentTime")
        return clock(timer.text) if timer else None

    def paused_frame(self, stage, pip, expected):
        bar = "pipProgress" if pip else "progress"
        p = self.video_page(pip, "Play")
        window = p.meta["window"]["id"]
        check(control(p, bar, "slider", "Playback Position"), "Missing video position slider")
        self.frame_action(p, p.need("pipPlayOrPause" if pip else "playOrPause").frame, hover=True)
        start = self.video_time(p, pip)
        check(start == 2, f"{stage} expected paused 00:02, saw {start}")
        fills = []
        for i in range(2):
            if i:
                time.sleep(1.15)
            p = self.video_page(pip, "Play")
            check(p.meta["window"]["id"] == window and self.video_time(p, pip) == start,
                  "Window or displayed video time changed while paused")
            fills.append(progress_readback(pixels(self.shot(p, f"{stage}-bar-{i}", bar)), True))
        self.shot(p, stage)
        self.event(stage, window=window, pip=pip, seconds=start, fills=fills, target=expected)
        check(max(abs(f - expected) for f in fills) < .075 and abs(fills[1] - fills[0]) < .025,
              "Video progress did not remain at the paused position")
        return window, fills[-1]

    def video(self):
        self.open_video()
        p = self.video_page(False, "Pause")
        self.action(p, "playOrPause", "button", "Pause")
        p = self.video_page(False, "Play")
        self.action(p, "progress", "slider", "Playback Position", fraction=.40)
        time.sleep(1.15)
        original, before = self.paused_frame("video-paused", False, .40)
        self.action(self.video_page(False, "Play"), "togglePip", "button", "Picture-in-Picture")
        self.video_page(True, "Play")
        time.sleep(.45)
        detached, _ = self.paused_frame("video-detached", True, before)
        check(detached not in (original, self.main), "No separate PiP window")
        self.action(self.video_page(True, "Play"), "pipExpand", "button", "Expand")
        wait("PiP window is still visible", lambda: all(w["id"] != detached for w in self.windows()))
        self.video_page(False, "Play")
        time.sleep(.45)
        returned, after = self.paused_frame("video-returned", False, before)
        check(returned != detached and abs(before - after) < .03, "Restored gallery lost the paused position")
        self.action(self.video_page(False, "Play"), "playOrPause", "button", "Play")
        wait("Video did not advance after returning", lambda: (self.video_time(self.video_page(False, "Pause"), False) or 0) > 2)
        self.event("video-resumed", gallery=returned, original=original, pip=detached)

    def diagnose(self, name):
        try:
            records = []
            for w in self.windows():
                p = self.tree(w["id"])
                records.append(dict(window=w["id"], kind=w["class"], screens=[s.get("screen") for s in p.meta["loom"]],
                                    controls=[dict(id=e.id, role=e.data.get("role"), frame=e.frame)
                                              for e in p.shown if e.id or e.data.get("role")]))
            (self.out / (name + "-controls.json")).write_text(json.dumps(records, indent=2))
            for record in records:
                w = record["window"]
                if w == self.main or "gallery.video" in record["screens"] or record["kind"].endswith("MacMediaWindow"):
                    self.shot(self.tree(w), f"{name}-failure-{w}")
        except (Exception, SystemExit):
            pass


def startup_diagnostics(cache):
    log = cache / "app.log"
    if not log.is_file():
        return []
    with log.open("rb") as stream:
        sample = stream.read(1024 * 1024)
    markers = {"no-window-session": b"no access to the Mac's window session",
               "inspector-failed": b"Dev Inspector failed to start", "no-fixtures": b"missing or invalid stress.json",
               "seeded": b"StressChat: seeded", "offline-account": b"switched to the offline account",
               "chat-ready": b"StressChat: opened", "dyld": b"dyld[", "fatal": b"Fatal error:"}
    return [key for key, message in markers.items() if message in sample]


def hosted():
    check(sys.platform == "darwin" and os.getuid() != 0 and
          os.environ.get("GITHUB_ACTIONS") == "true" and os.environ.get("RUNNER_OS") == "macOS" and
          os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted" and os.environ.get("RUNNER_ARCH") in ("X64", "ARM64") and
          os.environ.get("GITHUB_REPOSITORY") == "markovvii/telegram-macos",
          "Only an unprivileged GitHub-hosted macOS runner for markovvii/telegram-macos is supported")


def run():
    hosted()
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("root", "app", "out"):
        parser.add_argument("--" + arg, required=True, type=Path)
    args = parser.parse_args()
    root, app, out = (p.resolve() for p in (args.root, args.app, args.out))
    temporary = Path(os.environ["RUNNER_TEMP"]).resolve()
    check(temporary in out.parents and not out.exists(), "Use a fresh evidence directory under RUNNER_TEMP")
    check(app.name == "Telegram.app" and (app / "Contents/MacOS/Telegram").is_file() and
          plistlib.loads((app / "Contents/Info.plist").read_bytes()).get("SOURCE") == "DEBUG",
          "Expected a native Telegram.app with SOURCE=DEBUG")
    check(shutil.disk_usage(temporary).free > 4 * 1024**3, "Less than 4 GiB available")
    out.mkdir(parents=True)
    report = {}
    with tempfile.TemporaryDirectory(dir=temporary, prefix="bar-") as directory:
        cache = Path(directory)
        os.environ.update(HOME=str(cache), STRESS_CHAT_CACHE=str(cache), TMPDIR=str(cache))
        sys.path.insert(0, str(root / "tools/stress-chat"))
        import launcher
        import live
        check(launcher.CACHE == cache and launcher.MAC and not launcher.FARM, "Expected private native stress-chat")
        for kind, tests in (("voice", ("voice", "volume")), ("video", ("video",))):
            rows = history(kind)
            options = SimpleNamespace(app=str(app), action="check", count=len(rows), channel=False, night=False)
            try:
                with launcher.session(options, 0, rows) as pid:
                    plan = json.loads((launcher.SEED / "stress.json").read_bytes())
                    media = "voice.ogg" if kind == "voice" else "video.mp4"
                    check(plan["rows"] == rows and (launcher.SEED / media).stat().st_size == plan["sizes"][media] > 0,
                          "Unexpected offline fixtures")
                    folder = out / kind
                    folder.mkdir()
                    d = Driver(launcher, live, pid, folder)
                    for test in tests:
                        try:
                            getattr(d, test)()
                            report[test] = "passed"
                        except (Exception, SystemExit) as error:
                            report[test] = f"failed ({type(error).__name__}) {str(error)[:350]}"
                            d.diagnose(test)
                        print(test, report[test], flush=True)
            except (Exception, SystemExit) as error:
                report[kind + "-session"] = f"failed ({type(error).__name__}) {str(error)[:500]}"
                print(report[kind + "-session"], flush=True)
                print("Startup markers", startup_diagnostics(cache), flush=True)
            finally:
                for test in tests:
                    report.setdefault(test, "not run")
                (out / "summary.json").write_text(json.dumps(report, indent=2))
    check(all(value == "passed" for value in report.values()), "Incomplete native playback checks")


if __name__ == "__main__":
    hosted()
    os.umask(0o077)
    keep = ("PATH", "LANG", "USER", "LOGNAME", "DEVELOPER_DIR", "GITHUB_ACTIONS",
            "GITHUB_REPOSITORY", "RUNNER_ENVIRONMENT", "RUNNER_OS", "RUNNER_ARCH", "RUNNER_TEMP")
    env = {k: os.environ[k] for k in keep if k in os.environ}
    entry = "import runpy,sys; sys.argv.pop(0); runpy.run_path(sys.argv[0])['run']()"
    os.execve("/usr/bin/sandbox-exec", ["sandbox-exec", "-p", PROFILE, sys.executable, "-IB", "-c",
                                      entry, str(Path(__file__).resolve()), *sys.argv[1:]], env)

