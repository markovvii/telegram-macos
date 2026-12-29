#!/usr/bin/python3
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

SCRIPT = Path(__file__).resolve()
PEER = 7780000
SIZE = (900, 640)


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


def offline(pid="self"):
    p = Path("/proc") / str(pid)
    interfaces = [s.split(":", 1)[0].strip() for s in (p / "net/dev").read_text().splitlines()[2:]]
    check(interfaces == ["lo"] and (p / "ns/net").samefile("/proc/self/ns/net"),
          "Run under unshare --net with only loopback, before starting Xvfb")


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
        x, y, w, h = 0, 0, *SIZE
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


def measure(win, proc, files, seconds):
    win.start()
    bins = []
    wal = wal_state(files)
    first = prev = snapshot(proc)
    rss = [first[3]]
    for i in range(1, seconds + 1):
        rectangles = win.until(first[0] + i)
        cur = snapshot(proc)
        new = wal_state(files)
        bins.append(dict(seconds=round(cur[0] - prev[0], 4), process=cpu_pct(prev, cur, 1),
                         main=cpu_pct(prev, cur, 2), rss_mib=round(cur[3], 2), rectangles=rectangles,
                         write_chars=cur[4] - prev[4], wal_changed=new != wal if files else None))
        wal, prev = new, cur
        rss.append(cur[3])
    elapsed = cur[0] - first[0]
    gaps = win.gaps if win.valid else []
    return dict(seconds=round(elapsed, 4), process_cpu=cpu_pct(first, cur, 1),
                main_cpu=cpu_pct(first, cur, 2), rss_start_mib=round(first[3], 2),
                rss_mean_mib=round(statistics.mean(rss), 2), rss_peak_sample_mib=round(max(rss), 2),
                rss_end_mib=round(cur[3], 2), write_chars=cur[4] - first[4], wal_files=len(files),
                wal_changed_bins=sum(b["wal_changed"] for b in bins) if files else None,
                xdamage_valid=win.valid, damage_distinct_gaps=len(gaps),
                damage_rectangles=sum(b["rectangles"] for b in bins) if win.valid else None,
                damage_gap_p95_ms=p95(gaps), damage_gap_max_ms=max(gaps, default=None), bins=bins)


def one(spec):
    from PIL import ImageChops
    import psutil
    home = Path.home()
    app = Path(spec["app"])
    output = Path(spec["out"])
    output.mkdir()
    root, seed = home/"test-telegram", home/"test-seed"
    check(not root.exists(), "Use a fresh home")
    seed.mkdir()
    sp.run(["ffmpeg","-v","error","-f","lavfi","-i","color=c=0x9c5e22:s=720x1280","-frames:v","1","-threads","1",str(seed/"photo.jpg")],timeout=10,check=True)
    sp.run(["ffmpeg","-v","error","-f","lavfi","-i","color=c=0x288e6e:s=720x1280","-frames:v","1","-threads","1",str(seed/"photo.png")],timeout=10,check=True)
    env = dict(os.environ, LD_LIBRARY_PATH=str(app.parent), NO_AT_BRIDGE="1",
               TG_OFFLINE_SEED_STORIES="1", TG_OFFLINE_SEED_CHATS="1", TG_OFFLINE_SEED_STRESS_PEER=str(PEER),
               TG_OFFLINE_SEED_ONLINE="1", TG_ISOLATED_PROFILE="clock-isolated",
               TG_RUST_ONLY=spec["strict"], TG_RUST_UI_PAGES="1", TG_RUST_UI_FALLBACK=str(home/"declined"))
    cmd = [str(app), "--root", str(root), "--sample", str(seed), "--open",
           "chat.screen", "--peer", str(PEER), "--day"]
    with process(["openbox", "--sm-disable"]):
        wait_until(lambda: "window id #" in command("xprop","-root","_NET_SUPPORTING_WM_CHECK"), "WM")
        with process(cmd, env) as child:
            verify(child, cmd)
            w = Window(child.pid)
            proc = psutil.Process(child.pid)
            window = (app.parent/"libloom_gpui.so").resolve(strict=True)
            mapped = {Path(m.path).resolve() for m in proc.memory_maps() if m.path.endswith("/libloom_gpui.so")}
            check(mapped == {window}, "Loaded an unexpected window library")
            time.sleep(4)
            marker = list(home.rglob("stress-peer"))
            check(marker and any(f.read_text()==str(PEER) for f in marker),"Expected offline test chat")
            report = {}
            def key(*keys):
                verify(child,cmd)
                check(command("xdotool", "getactivewindow")==w.wid, "active")
                sp.run(["xdotool","key","--clearmodifiers","--delay","42",*keys],check=True,timeout=10)

            def click(x,y):
                w.crop()
                verify(child,cmd)
                sp.run(["xdotool", "mousemove", "--window", str(w.wid), str(x), str(y), "click", "1"], timeout=4, check=True)
            def record(name):
                time.sleep(1.6)
                previous = w.crop()
                if spec["proof"]: previous.save(output/(name+".png"))
                row = measure(w,proc,[],spec["seconds"])
                if w.did is not None:
                    w.d.damage_destroy(w.did)
                    w.d.sync()
                check(row["xdamage_valid"],"XDamage")
                box = set()
                for i in range(8):
                    time.sleep(.097)
                    current = w.crop()
                    # Exclude the input caret, retain only the pane of message rows.
                    diff = ImageChops.difference(previous,current).crop((300,70,900,570))
                    r = diff.getbbox()
                    if r:
                        box.add((r[0]+300,r[1]+70,r[2]+300,r[3]+70))
                    if spec["proof"] and name in ("pending","back"):
                        current.crop((560,380,900,580)).save(output/f"{name}-{i}.png")
                    previous = current
                if name in ("pending","back"):
                    import zlib
                    start=time.monotonic()
                    times=[]
                    stamps=[]
                    frames=[]
                    while time.monotonic()-start<3.25:
                        raw = w.win.get_image(851,556,16,16,w.x.ZPixmap,0xffffffff)
                        check(raw is not None and len(raw.data)==1024,"clock crop")
                        at=round((time.monotonic()-start)*1000000)
                        times.append(at)
                        crop=bytes(raw.data)
                        if not frames or crop!=frames[-1]:
                            stamps.append(at)
                            frames.append(crop)
                        time.sleep(.003)
                    check(len(times)>300 and len(stamps)>40, "clock did not move reliably")
                    spans = [b-a for a,b in zip(stamps,stamps[1:])]
                    row["frames"] = dict(observed_fps=round((len(stamps)-1)*1e6/(stamps[-1]-stamps[0]),2),
                        p95_ms=round(sorted(spans)[int(len(spans)*.95)]/1000,3),
                        longest_ms=max(spans)/1000, observations=len(times), distinct=len(set(frames)),
                        timestamps_us=stamps)
                    (output/(name+"-roi.bgrx.zlib")).write_bytes(zlib.compress(b"".join(frames)))
                    print("Clock at", name, row["frames"]["observed_fps"],"visible updates/s, p95 ms",row["frames"]["p95_ms"],flush=True)
                    check(child.poll() is None, "Clock child stopped")
                row["changed_areas"]=sorted(box)
                report[name]=row
                (output/"cpu.json").write_text(json.dumps(report,indent=2))
                print(spec["strict"],name,"CPU",row["process_cpu"],"main",row["main_cpu"],
                      "gaps",row["damage_distinct_gaps"],"areas",row["changed_areas"][:3],flush=True)

            w.crop().save(output/"loaded.png")
            key("p","e","n","d","i","n","g","space","q","a")
            time.sleep(.5)
            key("Return")
            record("pending")
            click(129,21)
            time.sleep(1.0)
            w.crop().save(output/"expanded.png")
            click(95,74)
            time.sleep(1.15)
            w.crop().save(output/"open.png")
            key("space")
            time.sleep(.85)
            record("pause")
            held=w.crop()
            held.save(output/"held.png")
            from PIL import Image
            with Image.open(output/"pause.png") as original:
                report["verified"]=dict(center=held.getpixel((450,320)),paused=ImageChops.difference(original.convert("RGB"),held).getbbox() is None,
                                          matte=held.getpixel((857,564)))
            key("Escape")
            time.sleep(.4)
            record("back")
            verify(child,cmd)
            w.d.close()
    (home/"sample.json").write_text(json.dumps(report))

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


def main():
    offline()
    if sys.argv[1]=="--one":
        one(json.loads(sys.argv[2]))
        return
    check("DISPLAY" not in os.environ and not any(k.startswith("TG_") for k in os.environ),"Private profile only")
    stock,patch,control,output=map(lambda arg: Path(arg).resolve(),sys.argv[1:5])
    check(stock.is_file() and patch.is_file() and stock != patch,"Two Telegram bundles needed")
    def digest(p):
        with p.open("rb") as f: return hashlib.file_digest(f, "sha256").hexdigest()
    check(digest(stock)==digest(patch),"Different client executables")
    check(digest(stock.parent/"libloom_gpui.so")!=digest(patch.parent/"libloom_gpui.so"),"Same window library")
    check(digest(stock)==digest(control),"Mismatched control client")
    check(len({digest(f.parent/"libloom_gpui.so") for f in (stock,patch,control)})==3,"Control libraries")
    output.mkdir(exist_ok=True)
    records=[]
    for i,side in enumerate("ABBAAB"):
        name=f"{i+1}{side}"
        with tempfile.TemporaryDirectory() as home:
            item=run_one(Path(home),dict(app=str(stock if side=="A" else patch),out=str(output/name),strict="0",seconds=10,warmup=2,settle=4,proof=True))
            print(name,item["verified"],flush=True)
            records.append(dict(name=name,**item))
            (output/"trials.json").write_text(json.dumps(records))
    for row in records:
        check(row["verified"]["paused"],"Story still changing")
        check(row["verified"]["center"][0]>115 and row["verified"]["center"][1] in range(50,130) and row["verified"]["center"][2]<90,"Unexpected story color")
if __name__=="__main__":
    main()
