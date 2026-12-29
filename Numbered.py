"""Check a freshly built public Telegram with a synthetic history offline."""
import argparse
from collections import Counter
import contextlib
import hashlib
import json
import math
import os
from pathlib import Path
import re
import signal
import subprocess as sp
import sys
import tempfile
import time


sys.dont_write_bytecode = True
SCRIPT = Path(__file__).resolve()
WIDTH, HEIGHT = 1040, 760
COUNT, PEER = 300, 8597704992
SIZE = (WIDTH, HEIGHT)
PULSES = (120, -120)
SEED_SHA = "6527f66d8c5a1b1f25141ee36b2c8dd92e8c55b91e5a5e2ead11219aad3da30c"
PATH_MODE = os.environ.get("TEST_PATH", "strict")
BINARIES = ('before','after')
TOOLS = {  # tools/stress-chat at c74c7799
    "fixtures.py": "aeb5c31476682a5549c7ffcc9d545d96312269cf",
    "launcher.py": "5fc67f5c87cc7a4b5a64ef8354b2cc10a1337326",
    "content.json": "53892536222f1131a8bea318ab6ccdbad08a4086",
    "history.json": "0a32411d3550b8ed1404716de863f10a34fc5677",
}
IDLE = ["model.idle", "track.idle"]
LIVE = ["model.live", "track.live"]
BEGIN = ["model.begin", "track.begin"]
END = ["model.end", "track.end"]
SUPPORTED = set(IDLE + LIVE + BEGIN + END + ["path.page", "path.host", "wheel.rust", "attached", "model.duplicate", "other.begin", "other.end"])


class Failure(Exception):
    pass


def require(ok, message):
    if not ok:
        raise Failure(message)


def isolated(pid="self"):
    proc = Path("/proc", str(pid))
    interfaces = [s.split(":", 1)[0].strip() for s in (proc / "net/dev").read_text().splitlines()[2:]]
    require(os.geteuid() != 0 and interfaces == ["lo"] and
            (proc / "ns/net").samefile("/proc/self/ns/net"), "need unprivileged loopback-only netns")
    return proc


def load_launcher(source):
    folder = source / "tools/stress-chat"
    for name, blob in TOOLS.items():
        path = folder / name
        require(path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(source),
                "missing local stress-chat tools")
        data = path.read_bytes()
        require(hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest() == blob, "unexpected stress-chat revision")
    sys.path.insert(0, str(folder))
    import launcher
    return launcher


def markers(log):
    # pread keeps the child's shared file offset untouched.
    size = os.fstat(log.fileno()).st_size
    require(size <= 32 * 1024 * 1024, "excessive diagnostic output")
    raw = os.pread(log.fileno(), size, 0)
    events = [m.decode("ascii") for m in re.findall(rb"\[chat-gesture\] ([a-z.]+)\r?\n", raw)]
    require(all(e in SUPPORTED for e in events), "unexpected gesture marker")
    return events, (f"StressChat: seeded {COUNT} messages per history, rate 0".encode() in raw
                    and b"OfflineAccountSeed: switched to the offline account" in raw)


def balanced(group):
    moves = group[2:-2]
    return group[:2] == BEGIN and group[-2:] == END and bool(moves) and moves == LIVE * (len(moves) // 2)


check = require


def wait_until(fn, message, timeout=15):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        value = fn()
        if value:
            return value
        time.sleep(0.1)
    raise Failure(message)


@contextlib.contextmanager
def process(cmd, env=None, output=sp.DEVNULL):
    child = sp.Popen(cmd, stdin=sp.DEVNULL, stdout=output, stderr=sp.STDOUT, env=env)
    try:
        yield child
    finally:
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(5)
            except sp.TimeoutExpired:
                child.kill()
                child.wait()


def command(*args):
    return sp.run(args, capture_output=True, timeout=10, text=True).stdout.strip()


class Window:
    def __init__(self, pid):
        from Xlib import X, display
        self.x, self.pid = X, str(pid)

        def find():
            for wid in command("xdotool", "search", "--onlyvisible", "--pid", self.pid).split():
                if (command("xdotool", "getwindowpid", wid) == self.pid and
                        command("xdotool", "getwindowname", wid).startswith(("Telegram", "Stress Lab"))):
                    return wid

        self.wid = wait_until(find, "No private Telegram window", 30)
        command("xdotool", "windowactivate", "--sync", self.wid)
        self.d = display.Display()
        self.win = self.d.create_resource_object("window", int(self.wid))
        self.win.change_attributes(event_mask=X.VisibilityChangeMask | X.FocusChangeMask | X.StructureNotifyMask)
        self.d.sync()
        g = self.win.get_geometry()
        if (g.width, g.height) != SIZE:
            command("xdotool", "windowsize", self.wid, *map(str, SIZE))
            wait_until(self.sized, "Could not set 1040x760 client area")
        check(g.depth in (24, 32) and self.d.display.info.image_byte_order == X.LSBFirst,
              "Unexpected Xvfb pixel format")

    def sized(self):
        g = self.win.get_geometry()
        return (g.width, g.height) == SIZE

    def crop(self, shot):
        from PIL import Image
        check(command("xdotool", "getactivewindow") == self.wid and
              command("xdotool", "getwindowpid", self.wid) == self.pid and
              self.win.get_attributes().map_state == self.x.IsViewable and self.sized(),
              "Private Telegram window lost focus, changed size or disappeared")
        # Fixed region away from sidebar, title, composer, scrollbar and frame.
        x, y, w, h = 364, 99, 592, 532
        from PIL import ImageChops
        root = self.d.screen().root
        pos = root.translate_coords(self.win, 0, 0)
        gx, gy = pos.x, pos.y
        check(gx >= 0 and gy >= 0 and gx + WIDTH <= 1280 and gy + HEIGHT <= 900, "sample clipped")
        def picture(win,x,y):
            raw = win.get_image(x, y, WIDTH, HEIGHT, self.x.ZPixmap, 0xffffffff)
            return Image.frombytes("RGB", SIZE, raw.data, "raw", "BGRX")
        a, b = picture(self.win, 0,0), picture(root, gx,gy)
        if shot is not None:
            a.save(str(shot)+"-window.png")
            b.save(str(shot)+"-screen.png")
        # A visible open chat has a coloured margin on the right and a populated list.
        right=b.crop((916,124,991,620))
        vibrant = sum(max(rgb)-min(rgb)>20 for rgb in right.getdata())
        side=b.crop((1,61,290,300)).convert("L").histogram()
        self.showing_chat = vibrant > 2000 and sum(side[:180]) > 360
        raw = self.win.get_image(x, y, w, h, self.x.ZPixmap, 0xffffffff)
        check(raw is not None and len(raw.data) == 4 * w * h, "Could not read Xvfb pixels")
        return Image.frombytes("RGB", (w, h), raw.data, "raw", "BGRX")


def motion(previous, current, expected):
    from PIL import ImageChops
    # Match the ink edges in the middle of the history to avoid the window chrome.
    w, h = previous.size
    border = 154

    def edges(im):
        gray = im.convert("L")
        diff = ImageChops.difference(gray.crop((2,0,w,h)), gray.crop((0,0,w-2,h)))
        return diff.point([0 if x < 42 else 255 for x in range(256)])
    a, b = edges(previous), edges(current)
    center = a.crop((0,border,w-2,h-border))
    ink = center.histogram()[255]

    def error(offset):
        part = b.crop((0,border+offset,w-2,h-border+offset))
        return ImageChops.difference(part, center).histogram()[255]

    ranked = sorted((error(d), d) for d in range(-148,149))
    best,x = ranked[0]
    runner = min(score for score,other in ranked if abs(other-x)>2)
    return dict(shift=x, error=best, next_error=runner, static_error=error(0), ink=ink,
                good=ink>=180 and abs(x-expected)<=2 and best<runner*0.8)


def xtest(*args):
    result = sp.run(["xdotool", *map(str, args)], capture_output=True, timeout=8)
    require(result.returncode == 0, "XTEST could not address the sample window")


def exercise(launcher, exe, label, report):
    profile, home, peer, env = launcher.isolated(argparse.Namespace(channel=False, count=COUNT, night=False, action="check"), 0)
    root = home / profile
    require(peer == PEER and home.resolve().is_relative_to(Path.home()) and not root.exists()
            and profile.startswith("stress-") and env.get("TG_ISOLATED_PROFILE") == profile
            and env.get("TG_RUST_ONLY") == "1", "expected a new offline stress profile")
    env.update(HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"), XDG_CACHE_HOME=str(home / ".cache"),
               XDG_DATA_HOME=str(home / ".local/share"), LD_LIBRARY_PATH=str(exe.parent),
               TG_RUST_UI_PAGES="1", TG_RUST_WHEEL="1", TG_RUST_UI="1",
               TG_RUST_UI_FALLBACK=str(home / "fallback.tsv"))
    require(PATH_MODE in ("strict", "mixed", "host"), "unknown run")
    report["routing"] = PATH_MODE
    env.update(TG_RUST_ONLY="1" if PATH_MODE=="strict" else "0", TG_RUST_WHEEL="0" if PATH_MODE=="host" else "1")
    report["rust_only_requested"] = PATH_MODE=="strict"
    cmd = launcher.desktop_command(exe, home, profile, peer, False)
    require(cmd == [str(exe), "--root", str(root), "--sample", str(launcher.SEED),
                    "--open", "chat.screen", "--peer", str(PEER), "--day"], "wrong sample route")
    cmd += ["--size", f"{WIDTH}x{HEIGHT}", "--scale", "1"]
    with tempfile.TemporaryFile() as logs:
        child = sp.Popen(cmd, cwd=home, env=env, stdin=sp.DEVNULL, stdout=logs, stderr=sp.STDOUT)
        try:
            proc = isolated(child.pid)
            require(proc.stat().st_uid == os.getuid() and (proc / "exe").samefile(exe) and
                    (proc / "cmdline").read_bytes() == b"".join(os.fsencode(v) + b"\0" for v in cmd),
                    "unexpected sample process")
            wait_until(lambda: child.poll() is not None or launcher.opened(root, peer), "startup timed out", 110)
            require(child.poll() is None and launcher.opened(root, peer), "sample app failed to open")
            win = Window(child.pid)
            report.update(opened=True, bounds=list(SIZE))
            point = [670, 380]
            xtest("mousemove", "--sync", "--window", win.wid, *point)
            report.update(point=point, gestures=[])
            def ready():
                win.crop(None)
                return win.showing_chat and markers(logs)[0].count("attached")==1
            start = time.monotonic()
            wait_until(ready, "test chat is not visible", 60)
            report["startup_after_open_ms"]=round(1000*(time.monotonic()-start))
            # Finish startup animations and initial list positioning before the first measurement.
            time.sleep(5.)
            require(ready(),"The open test chat became hidden")
            events, seed = markers(logs)
            report.update(initial_counts=dict(Counter(events)), offline_seeded=seed)
            require(seed and events.count("attached")==1, "history or offline seed missing")
            passive = win.crop("quiet")
            time.sleep(7.)
            previous = win.crop(0)
            report["no_wheel_match"] = passive.tobytes() == previous.tobytes()
            report["no_events_in_quiet_control"] = markers(logs)[0]==events
            for dy in PULSES:
                entry = dict(requested_dy=dy, button=4 if dy>0 else 5)
                report["gestures"].append(entry)
                require(markers(logs)[0]==events, "activity before the wheel input")
                require(command("xdotool", "getactivewindow") == win.wid, "wrong window")
                xtest("click", entry["button"])
                start = time.monotonic()
                sample = []
                for pause in (.35, .85, 1.5, 2.5, 3.5, 5., 7.):
                    time.sleep(max(0.,start + pause - time.monotonic()))
                    snap = win.crop(f"step{len(report['gestures'])}-ms{int(pause*1000)}")
                    require(win.showing_chat, "chat not visible during scroll")
                    trace=markers(logs)[0][len(events):]
                    travel=motion(previous, snap, dy)
                    sample.append((round(1000*(time.monotonic()-start)),travel["shift"], travel["good"],len(trace)))
                entry["samples_ms_px_good_events"]=sample
                current = win.crop(len(report["gestures"]))
                next_events, _ = markers(logs)
                require(next_events[:len(events)]==events, "trace changed unexpectedly")
                step = next_events[len(events):]
                group = [e for e in step if e not in ("path.page", "path.host", "wheel.rust")]
                entry["idle_only"] = bool(group) and group == IDLE*(len(group)//2)
                entry.update(trace=step[:90], counts=dict(Counter(step)), motion=motion(previous,current,dy),
                             balanced=balanced(group), reached_bridge=any(e in group for e in ("track.live","track.idle")))
                time.sleep(.65)
                entry["settled"] = markers(logs)[0]==next_events
                events,previous = next_events,current
            win.d.close()
            require(child.poll() is None and launcher.opened(root, peer), "history closed")
            moves = report["gestures"]
            report["balanced"] = [s["balanced"] for s in moves]
            require(all(s["motion"]["good"] for s in moves), "visible movement different from 3 lines per wheel notch")
            require(all(s["reached_bridge"] and s["settled"] for s in moves), "silent bridge or late events")
            report["gesture_suppressed"] = all(item["idle_only"] for item in moves)
            require(report["gesture_suppressed"], "non-precise wheel began a trackpad gesture")
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=4)
                except sp.TimeoutExpired:
                    child.kill()
                    child.wait()
            report["stop_status"] = child.returncode
            fallback = home / "fallback.tsv"
            report["fallback_records_all_windows"] = 0
            if fallback.exists():
                with fallback.open("rb") as f:
                    reasons = Counter()
                    for row in f:
                        reason = row.decode("utf8", "replace").partition("\t")[2].strip()
                        if (not re.fullmatch(r"[a-zA-Z0-9.,_: +()\-#]{1,150}",reason) or
                            re.search(r"\d{6,}", reason)):
                            reason = "other"
                        reasons[reason] += 1
                    report["fallback_records_all_windows"] = sum(reasons.values())
                    report["window_reasons"] = dict(reasons.most_common(24))
            final, _ = markers(logs)
            report["trace_counts"] = dict(Counter(final))
        require(child.returncode in (0, -signal.SIGTERM) and final == events, "unexpected termination or late trace")


def worker(source, exe, label, report):
    require(Path.cwd() == Path.home() and Path.home().name.startswith("history-probe-") and
            os.getenv("DISPLAY") and os.getenv("DBUS_SESSION_BUS_ADDRESS"), "missing private desktop")
    os.environ["STRESS_CHAT_CACHE"] = str(Path.home())
    launcher = load_launcher(source)
    rows = launcher.fixtures.history(COUNT, only=("text",))
    require(hashlib.sha256(json.dumps(rows,sort_keys=True).encode()).hexdigest()==SEED_SHA,"unmodified source history changed")
    for n, row in enumerate(rows,1):
        row["text"] = f"R.{n:03d}" + row["text"][5:]
    launcher.fixtures.prepare(launcher.SEED, rows)
    require(json.loads((launcher.SEED / "stress.json").read_bytes())["rows"] == rows, "seed mismatch")
    report["rows_sha256"] = hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()
    require(report["rows_sha256"] == "030f0abb7822ecffb83aea6c94647e288c7653862ab0bd256f8ed52a0bc4295f", "unexpected history digest")
    with process(["openbox", "--sm-disable"]):
        wait_until(lambda: "window id #" in command("xprop","-root","_NET_SUPPORTING_WM_CHECK"), "no window manager")
        exercise(launcher, exe, label, report)
    report["passed"] = True


def launch(source, exe, label, out):
    with tempfile.TemporaryDirectory(prefix="history-probe-", dir="/tmp") as work:
        env = dict(PATH="/usr/bin:/bin", LC_ALL="C.UTF-8", HOME=work, XDG_RUNTIME_DIR=work,
                   XDG_SESSION_TYPE="x11", XDG_CONFIG_HOME=work + "/config", TMPDIR=work,
                   XDG_DATA_HOME=work + "/data", XDG_CACHE_HOME=work + "/cache",
                   TEST_PATH=PATH_MODE, DBUS_SYSTEM_BUS_ADDRESS="unix:path=" + work + "/no-system-bus", LABEL=label)
        cmd = ["xvfb-run", "-a", "-s", "-screen 0 1280x900x24 -nolisten tcp",
               "dbus-run-session", "--", sys.executable, "-IBu", str(SCRIPT), "--worker",
               "--client", str(source), str(exe), work]
        proc = sp.Popen(cmd, cwd=work, env=env, stdin=sp.DEVNULL, stdout=sp.DEVNULL,
                        stderr=sp.DEVNULL, start_new_session=True)
        try:
            status = proc.wait(timeout=350)
        finally:
            if proc.poll() is None:
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
        result = Path(work) / "summary.json"
        require(result.is_file(), "no isolated result, check the X11 and session bus setup")
        report = json.loads(result.read_bytes())
        require(status == 0 or not report["passed"], "isolated runner failed on exit")
        for f in Path(work).glob("*-screen.png"):
            if f.is_file() and not f.is_symlink():
                (out/f.name).write_bytes(f.read_bytes())
        return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("telegram", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--client", type=Path, default=Path.cwd())
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    label = os.getenv("LABEL")
    require(label in BINARIES and sys.platform == "linux", "expected Linux with LABEL=before or LABEL=after")
    isolated()
    os.umask(0o077)
    source, exe = args.client.resolve(strict=True), args.telegram.resolve(strict=True)
    require(exe.name == "Telegram" and exe.is_file() and os.access(exe, os.X_OK), "expected Telegram executable")
    if args.worker:
        require(Path.cwd() == Path.home() and Path.home().name.startswith("history-probe-"), "invalid worker")
        report = dict(label=label, passed=False, history_rows=COUNT, size=[WIDTH, HEIGHT], mode="X11 XTEST button events",
                      engine="8f968c9d1", evidence="ink edge displacement in the message viewport and model/bridge events",
                      rust_only_requested=True, wheel_owner_verified=False,
                      unavailable=["direct tap on the platform event enum", "physical device"])
        try:
            worker(source, exe, label, report)
        except Failure as error:
            report["error"] = str(error)
        except Exception as error:
            report["error"] = type(error).__name__
            import traceback
            report["frames"] = [(Path(f.filename).name, f.lineno) for f in traceback.extract_tb(error.__traceback__)]
            if isinstance(error, ValueError) and str(error).startswith(("Unknown kinds ", "Install ffmpeg", "ffmpeg could not make")):
                report["detail"] = str(error)[:180]
        with Path("summary.json").open("x") as f:
            json.dump(report, f)
        return int(not report["passed"])
    args.out.mkdir(parents=True, exist_ok=True)
    dest = args.out / "gesture.json"
    require(not dest.exists() and not dest.is_symlink(), "use a fresh result path")
    for name, flag in [("Telegram", "CLIENT_SHA"), ("libloom_gpui.so", "GPUI_SHA")]:
        with (exe.parent / name).open("rb") as f:
            require(hashlib.file_digest(f, "sha256").hexdigest() == os.environ[flag], "wrong client binary")
    report = launch(source, exe, label, args.out)
    with dest.open("x") as f:
        json.dump(report, f, sort_keys=True, indent=2)
        f.write("\n")
    print(json.dumps(report, sort_keys=True))
    return int(not report["passed"])


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Failure as exc:
        raise SystemExit(str(exc))
    except Exception as exc:
        raise SystemExit("probe infrastructure failure " + type(exc).__name__)
