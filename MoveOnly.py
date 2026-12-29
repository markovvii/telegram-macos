#!/usr/bin/python3
"""Move the same private X11 client under Openbox with and without offline edits."""
import argparse
import contextlib
import hashlib
import json
import math
import os
from pathlib import Path
import select
import signal
import statistics
import subprocess as sp
import sys
import tempfile
import time

sys.dont_write_bytecode = True
SCRIPT = Path(__file__).resolve()
PEER = 8597704992
SIZE = (900, 640)
TOOLS = {  # git blobs in tools/stress-chat at 32174598
    "fixtures.py": "aeb5c31476682a5549c7ffcc9d545d96312269cf",
    "launcher.py": "233d596a33a90b757442940964c7e16d823484c7",
    "history.json": "0a32411d3550b8ed1404716de863f10a34fc5677",
    "content.json": "53892536222f1131a8bea318ab6ccdbad08a4086",
}


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


def offline(pid="self"):
    p = Path("/proc") / str(pid)
    interfaces = [s.split(":", 1)[0].strip() for s in (p / "net/dev").read_text().splitlines()[2:]]
    check(interfaces == ["lo"] and (p / "ns/net").samefile("/proc/self/ns/net"),
          "Run under unshare --net with only loopback, before starting Xvfb")


def load_tools(source):
    folder = Path(source) / "tools/stress-chat"
    for name, blob in TOOLS.items():
        data = (folder / name).read_bytes()
        digest = hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()
        check(digest == blob, "Unexpected stress-chat input " + name)
    sys.path.insert(0, str(folder))
    import launcher
    return launcher


def seed_digest(seed):
    items = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in seed.iterdir() if p.is_file()}
    return hashlib.sha256(json.dumps(items, sort_keys=True).encode()).hexdigest()


def wait_until(fn, message, timeout=15):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        value = fn()
        if value:
            return value
        time.sleep(0.1)
    raise RuntimeError(message)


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


def verify(child, cmd):
    check(child.poll() is None, "Sample client exited")
    p = Path("/proc") / str(child.pid)
    offline(child.pid)
    check(p.stat().st_uid == os.getuid() and (p / "exe").samefile(cmd[0]) and
          (p / "cmdline").read_bytes() == b"".join(os.fsencode(s) + b"\0" for s in cmd),
          "Unexpected executable, arguments, or sample profile")


def wait_ready(child, log, opened, count, rate):
    marks = [f"StressChat: seeded {count} messages per history, rate {rate}".encode(),
             b"OfflineAccountSeed: switched to the offline account"]
    seen = [False, False]
    tail = b""
    with log.open("rb") as stream:
        end = time.monotonic() + 100
        while time.monotonic() < end:
            check(child.poll() is None, "Sample exited before opening chat.screen")
            tail += stream.read(1024 * 1024)
            seen = [known or token in tail for known, token in zip(seen, marks)]
            tail = tail[-128:]
            if all(seen) and opened():
                return
            time.sleep(0.1)
    raise RuntimeError(f"No stress chat, seeded={seen[0]} offline={seen[1]} peer={opened()}")


def p95(values):
    return sorted(values)[math.ceil(0.95 * len(values)) - 1] if len(values) >= 20 else None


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
            wait_until(self.sized, "Could not set 900x640 client area")
        check(g.depth in (24, 32) and self.d.display.info.image_byte_order == X.LSBFirst,
              "Unexpected Xvfb pixel format")

    def sized(self):
        g = self.win.get_geometry()
        return (g.width, g.height) == SIZE

    def crop(self):
        from PIL import Image
        check(command("xdotool", "getactivewindow") == self.wid and
              command("xdotool", "getwindowpid", self.wid) == self.pid and
              self.win.get_attributes().map_state == self.x.IsViewable and self.sized(),
              "Private Telegram window lost focus, changed size or disappeared")
        # Fixed region away from sidebar, title, composer, scrollbar and frame.
        x, y, w, h = 376, 110, 490, 404
        raw = self.win.get_image(x, y, w, h, self.x.ZPixmap, 0xffffffff)
        check(raw is not None and len(raw.data) == 4 * w * h, "Could not read Xvfb pixels")
        return Image.frombytes("RGB", (w, h), raw.data, "raw", "BGRX")

    def start(self):
        from Xlib.ext import damage
        self.did = self.previous = None
        self.gaps = []
        self.d.sync()
        while self.d.pending_events():
            self.d.next_event()
        self.valid = False
        if self.d.has_extension("DAMAGE"):
            self.d.damage_query_version()
            self.kind = self.d.query_extension("DAMAGE").first_event + damage.DamageNotifyCode
            self.did = self.win.damage_create(damage.DamageReportRawRectangles)
            self.d.sync()
            self.valid = self.drain() > 0  # Initial drawable damage is a positive control.
            self.previous = None
            self.gaps.clear()

    def drain(self):
        count = 0
        while self.d.pending_events():
            e = self.d.next_event()
            x = self.x
            check(e.type not in (x.FocusOut, x.UnmapNotify, x.DestroyNotify) and
                  (e.type != x.VisibilityNotify or e.state == x.VisibilityUnobscured) and
                  (e.type != x.ConfigureNotify or (e.width, e.height) == SIZE),
                  "Window lost focus or visibility, or resized during measurement")
            if self.did is not None and e.type == self.kind and e.damage == self.did:
                count += 1
                stamp = getattr(e, "timestamp", None)
                if stamp is not None and stamp != self.previous:
                    if self.previous is not None:
                        self.gaps.append((stamp - self.previous) & 0xffffffff)
                    self.previous = stamp
        return count

    def until(self, deadline):
        total = 0
        while True:
            total += self.drain()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return total if self.valid else None
            select.select([self.d.fileno()], [], [], remaining)


def changed(a, b):
    from PIL import ImageChops
    r, g, blue = ImageChops.difference(a, b).split()
    return sum(ImageChops.lighter(ImageChops.lighter(r, g), blue).histogram()[9:])


def wal_state(files):
    # Only metadata of the fresh sample's SQLite write-ahead logs.
    state = []
    for path in files:
        try:
            s = path.stat()
            state.append((s.st_ino, s.st_size, s.st_mtime_ns))
        except FileNotFoundError:
            state.append(None)
    return state


def snapshot(proc):
    # /proc/PID/stat counts the entire group. /proc/PID/task/PID/stat is its leader.
    tick = os.sysconf("SC_CLK_TCK")
    leader = Path(f"/proc/{proc.pid}/task/{proc.pid}/stat").read_text().rsplit(")", 1)[1].split()
    main = (int(leader[11]) + int(leader[12])) / tick
    cpu = proc.cpu_times()
    return (time.monotonic(), cpu.user + cpu.system, main, proc.memory_info().rss / 1048576,
            proc.io_counters().write_chars)


def cpu_pct(a, b, field):
    return round(100 * (b[field] - a[field]) / (b[0] - a[0]), 3)


def observe(child, home, gate, spec):
    import psutil
    from PIL import Image
    from Xlib import X, XK
    from Xlib.ext import xtest
    proc = psutil.Process(child.pid)
    win = Window(child.pid)
    d, w = win.d, win.win
    root = d.screen().root
    watch = spec["watch"]
    check(d.has_extension("XTEST") and not gate.exists(), "Use a clean private X server")
    command("xdotool", "windowmove", win.wid, "183", "110")
    time.sleep(spec["settle"])
    screen = Path.home()
    def origin():
        pt = root.translate_coords(w, 0, 0)
        return int(pt.x), int(pt.y)
    def frame(name):
        check(win.sized() and w.get_attributes().map_state == X.IsViewable, "Client must stay the same size")
        raw = w.get_image(0,0,*SIZE,X.ZPixmap,0xffffffff)
        img = Image.frombytes("RGB", SIZE, raw.data, "raw", "BGRX")
        img.save(screen/(name+".png"))
        return img
    def focus():
        check(command("xdotool","getactivewindow") == win.wid and command("xdotool","getwindowpid",win.wid) == str(child.pid), "Focus left Telegram")
    def drain():
        n = moves = lost = 0
        while d.pending_events():
            ev = d.next_event()
            check(ev.type not in (X.UnmapNotify,X.DestroyNotify), "Lost the sample window")
            if ev.type == X.ConfigureNotify:
                moves += 1
                check((ev.width,ev.height)==SIZE, "Unexpected resize")
            if ev.type == X.VisibilityNotify and ev.state != X.VisibilityUnobscured: lost += 1
            if ev.type == win.kind and ev.damage == win.did: n += 1
        return n,moves,lost
    focus()
    before = frame("start")
    win.start()
    check(win.valid, "Expected initial damage in Xvfb")
    def idle(seconds):
        drain()
        a=snapshot(proc)
        time.sleep(seconds)
        b=snapshot(proc)
        return dict(cpu=cpu_pct(a,b,1),main=cpu_pct(a,b,2),events=drain())
    idle_stats=idle(2)
    ox,oy=origin()
    check(150 < ox < 230 and 70 < oy < 174, f"Bad X position {ox},{oy}")
    def mouse(x,y):
        xtest.fake_input(d,X.MotionNotify,x=x,y=y,root=root)
        d.flush()
    x,y=ox+555, oy+240
    mouse(x,y)
    time.sleep(.45)
    pressed = []
    alt = d.keysym_to_keycode(XK.string_to_keysym("Alt_L"))
    samples=[]
    try:
        if watch: gate.touch(exist_ok=False)
        time.sleep(.35)
        for press,release,button in [(X.KeyPress,X.KeyRelease,alt),(X.ButtonPress,X.ButtonRelease,1)]:
            xtest.fake_input(d,press,button)
            d.sync()
            pressed.insert(0,(release,button))
        mouse(x+8,y)
        time.sleep(.16)
        drain()
        a=snapshot(proc)
        for i in range(361):
            when=a[0]+i/120
            if when>time.monotonic(): time.sleep(max(0,when-time.monotonic()))
            dx=round(129*math.sin(2*math.pi*i/180))
            dy=round(36*math.sin(2*math.pi*i/120))
            at=time.monotonic()
            mouse(x+dx,y+dy)
            rx,ry=origin()
            samples.append([round(1000*(at-a[0]),2),dx,dy,rx-ox,ry-oy,*drain()])
        b=snapshot(proc)
    finally:
        for release,key in pressed:
            xtest.fake_input(d,release,key)
        d.sync()
        if watch: gate.unlink(missing_ok=True)
    time.sleep(.45)
    focus()
    frame("released")
    delta=[a[0]-b[0] for a,b in zip(samples[1:],samples)]
    xs=[r[3] for r in samples]
    moved=[r[0] for l,r in zip(samples,samples[1:]) if l[3:5]!=r[3:5]]
    drift=[math.hypot(*[r[j]-r[j+2] for j in (1,2)]) for r in samples]
    result=dict(idle=idle_stats,loading=watch,origin=[ox,oy],release=origin(),cpu=cpu_pct(a,b,1),main=cpu_pct(a,b,2),
                elapsed=round(b[0]-a[0],3),x_range=[min(xs),max(xs)],events=[sum(r[i] for r in samples) for i in (5,6,7)],
                changed=len(moved),longest_gap_ms=max([round(a-b,2) for a,b in zip(moved[1:],moved)] or [None]),
                observed_error_p95=round(sorted(drift)[int(len(drift)*.95)],2),advance_p95_ms=round(sorted(delta)[int(len(delta)*.95)],2),
                release_offset=[q-z for q,z in zip(origin(),(ox,oy))],recovered=idle(4))
    frame("recovered")
    d.close()
    print("MOVE",result,flush=True)
    result["samples"]=samples
    return result

def one(spec):
    cache = Path.home()
    check(Path.cwd() == cache and cache.name.startswith("run-") and os.environ.get("DISPLAY"),
          "Worker requires a private Xvfb home")
    os.environ["STRESS_CHAT_CACHE"] = str(cache)
    launcher = load_tools(spec["source"])
    launcher.SEED = Path(spec["seed"])
    args = argparse.Namespace(channel=False, count=spec["count"], night=False, action="check")
    profile, home, peer, env = launcher.isolated(args, spec["rate"])
    check(peer == PEER and home.is_relative_to(cache), "Unexpected stress target")
    gate = Path(env["TG_OFFLINE_SEED_STRESS_GATE"])
    check(gate == home / "arrivals" and not gate.exists(), "Use a fresh gate in the isolated account")
    app = Path(spec["app"])
    env["LD_LIBRARY_PATH"] = str(app.parent)
    env["LOOM_TIMING_ONLY"] = "1"
    env.update(TG_RUST_ONLY="0", TG_RUST_UI_PAGES="1", TG_RUST_WHEEL="1")
    env["TG_RUST_UI_FALLBACK"] = str(cache / "routes.tsv")
    cmd = launcher.desktop_command(app, home, profile, peer, False)
    check(cmd[5:9] == ["--open", "chat.screen", "--peer", str(PEER)], "Unexpected Telegram route")
    log = cache / "app.log"

    def opened():
        return launcher.opened(home / profile, peer)

    with process(["openbox", "--sm-disable"]):
        wait_until(lambda: "window id #" in command("xprop", "-root", "_NET_SUPPORTING_WM_CHECK"),
                   "Openbox did not start")
        with log.open("wb") as stream, process(cmd, env, stream) as child:
            verify(child, cmd)
            wait_ready(child, log, opened, spec["count"], spec["rate"])
            maps = Path(f"/proc/{child.pid}/maps").read_text().splitlines()
            paths = {Path(row.split(maxsplit=5)[5]) for row in maps if row.endswith("/libloom_gpui.so")}
            check(len(paths) == 1 and next(iter(paths)).samefile(app.parent / "libloom_gpui.so"),
                  "Unexpected window library")
            result = observe(child, home, gate, spec)
            result.update(loaded_window_library=app.parent.name)
            verify(child, cmd)
            check(opened(), "Stress peer marker changed")
            result.update(pid=child.pid, peer=peer, stress_peer=True, offline_seeded=True, size=SIZE)
    (cache / "sample.json").write_text(json.dumps(result))


def run_one(home, spec):
    env = dict(PATH="/usr/bin:/bin", LC_ALL="C.UTF-8", HOME=str(home), XDG_SESSION_TYPE="x11",
               XDG_RUNTIME_DIR=str(home), XDG_CONFIG_HOME=str(home / ".config"),
               XDG_CACHE_HOME=str(home / ".cache"), XDG_DATA_HOME=str(home / ".local/share"),
               DBUS_SYSTEM_BUS_ADDRESS="unix:path=" + str(home / "no-system-bus"))
    cmd = ["xvfb-run", "-a", "-s", "-screen 0 1280x900x24 -nolisten tcp",
           "dbus-run-session", "--", sys.executable, "-Bu", SCRIPT, "--one", json.dumps(spec)]
    child = sp.Popen(cmd, cwd=home, env=env, start_new_session=True)
    try:
        rc = child.wait(180 + spec["settle"] + spec["warmup"] + spec["seconds"])
    except BaseException:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(child.pid, signal.SIGKILL)
        child.wait()
        raise
    check(rc == 0, f"Isolated probe failed, exit status {rc}")
    return json.loads((home / "sample.json").read_text())


def run(args, work):
    launcher = load_tools(args.client)
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    check(not any(out.iterdir()), "Use a fresh output directory")
    apps = dict(A=args.before.resolve(strict=True), B=args.after.resolve(strict=True))
    for app in apps.values():
        check(app.is_file() and os.access(app, os.X_OK), "Pass the executable Telegram file")
    seeds = {}
    samples = {}
    for rate in args.rates:
        hard = args.hard or (rate == 100 and not args.mixed)
        if hard not in seeds:
            seed = work / ("albums" if hard else "mixed")
            if seeds:  # Keep byte-identical media for both fixture types.
                previous = next(iter(seeds.values()))[0]
                seed.mkdir()
                for path in previous.iterdir():
                    if path.is_file() and path.name != "stress.json":
                        os.link(path, seed / path.name)
            rows = launcher.fixtures.history(args.count, hard=True) if hard else launcher.fixtures.history(args.count, only=("text",))
            if not hard:
                for n,row in enumerate(rows,1):
                    row["text"] = f"R.{n:03d}" + row["text"][5:]
            launcher.fixtures.prepare(seed, rows)
            check(json.loads((seed / "stress.json").read_bytes())["rows"] == rows, "Seed mismatch")
            seeds[hard] = (seed, seed_digest(seed))
        seed, digest = seeds[hard]
        samples[rate] = []
        print(f"rate={rate} hard={hard} rows={args.count} seed={digest}", flush=True)
        for rnd in range(1, args.rounds + 1):
            for position, side in enumerate("ABBA", 1):
                name = f"rate{rate}-r{rnd}-{position}{side}"
                spec = dict(source=str(args.client.resolve()), app=str(apps[side]), seed=str(seed), watch=side=="B",
                            rate=rate, count=args.count, settle=args.settle, warmup=args.warmup, seconds=args.seconds)
                with tempfile.TemporaryDirectory(prefix="run-", dir=work) as path:
                    t0 = time.monotonic()
                    result = run_one(Path(path), spec)
                    for stage in ("start", "released", "recovered"):
                        (out / (name+"-"+stage+".png")).write_bytes((Path(path) / (stage + ".png")).read_bytes())
                    routes = Path(path) / "routes.tsv"
                    result["declined_records"] = len(routes.read_bytes().splitlines()) if routes.is_file() else 0
                    elapsed = round(time.monotonic() - t0, 2)
                check(seed_digest(seed) == digest, "Shared fixture was modified")
                result.update(id=name, side=side, round=rnd, rate=rate, hard=hard, count=args.count,
                              seed_sha256=digest, warmup=args.warmup, settle=args.settle, run_seconds=elapsed)
                (out / (name + ".json")).write_text(json.dumps(result, indent=2) + "\n")
                samples[rate].append(result)
                print(name, elapsed, "s", result["x_range"], result["events"],flush=True)
        for t in samples[rate]:
            lo,hi=t["x_range"]
            check(lo < -100 and hi > 100 and t["changed"] > 10, "The window did not follow the real WM drag")

def arguments():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("client", "before", "after", "out"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--rounds", type=int, default=3, help="complete ABBA blocks for each rate")
    parser.add_argument("--rates", nargs="+", type=int, choices=[0, 10, 100], default=[0, 100])
    parser.add_argument("--count", type=int, default=300)
    parser.add_argument("--settle", type=int, default=3, help="seconds before 1s gate-closed baseline")
    parser.add_argument("--warmup", type=int, default=4, help="seconds after gate before measurement")
    parser.add_argument("--seconds", type=int, default=12)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--hard", action="store_true", help="use hard albums even at 0 (default only at 100)")
    mode.add_argument("--mixed", action="store_true", help="use default mixed history even at 100")
    args = parser.parse_args()
    if (len(set(args.rates)) != len(args.rates) or min(args.rounds, args.settle, args.warmup, args.seconds) < 1
            or not 2 <= args.count <= 3000):
        parser.error("Use distinct rates, positive rounds and times, and 2–3000 messages")
    return args


if __name__ == "__main__":
    os.umask(0o077)
    worker = sys.argv[1:2] == ["--one"]
    args = None if worker else arguments()
    check(sys.platform == "linux" and os.getuid() != 0, "Use an unprivileged Linux runner")
    offline()
    if worker:
        one(json.loads(sys.argv[2]))
    else:
        with tempfile.TemporaryDirectory(prefix="stressprobe-") as workdir:
            run(args, Path(workdir))
