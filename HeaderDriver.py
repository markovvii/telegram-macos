#!/usr/bin/python3
"""Record only the off-line sample window on the Xvfb host, never a desktop."""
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
TOOLS = {  # git blobs in tools/stress-chat at a5a15354
    "fixtures.py": "8f9340d579ec535b5b672289c4cbd2c4f8ea849d",
    "launcher.py": "4a4aeaf396ba7bb4a3e525897a84e7f212c63c35",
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
    expected = b"".join(os.fsencode(s) + b"\0" for s in cmd)
    for count in range(26):
        check(child.poll() is None, "Sample client exited before validation")
        check(p.stat().st_uid == os.getuid(), "Unexpected process owner")
        check((p / "exe").samefile(cmd[0]), "Unexpected executable")
        arguments = (p / "cmdline").read_bytes()
        if arguments == expected:
            if count:
                print(f"Validated sample command line after {count} retries", flush=True)
            return
        check(not arguments, "Unexpected arguments or profile")
        time.sleep(0.01)
    raise RuntimeError("Command line unavailable for 260ms")


def verify_renderer(child, app):
    maps = Path("/proc") / str(child.pid) / "maps"
    loaded = {Path(row.split(maxsplit=5)[5]) for row in maps.read_text().splitlines()
              if row.endswith("/libloom_gpui.so")}
    check(len(loaded) == 1 and next(iter(loaded)).samefile(app.parent / "libloom_gpui.so"),
          "Unexpected renderer in the sample process")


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
                        command("xdotool", "getwindowname", wid)):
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

    def pixels(self, height):
        check(self.sized() and self.win.get_attributes().map_state == self.x.IsViewable, "Lost sample window")
        shot = self.win.get_image(0, 0, SIZE[0], height, self.x.ZPixmap, 0xffffffff)
        check(shot and len(shot.data)==SIZE[0]*height*4, "Unexpected X11 pixels")
        return shot.data

    def snapshot(self, path):
        from PIL import Image
        check(command("xdotool", "getwindowpid", self.wid) == self.pid, "Unexpected X11 owner")
        Image.frombytes("RGB", SIZE, self.pixels(SIZE[1]), "raw", "BGRX").save(path)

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



def film(win, out, seconds=8, hz=30):
    # Steady sampling uses a monotonic clock. For visual comparisons we retain the actual timestamps.
    from PIL import Image
    height = 184
    times, inks, taps = [], [], []
    path=out/"header.mp4"
    cmd=["ffmpeg","-v","error","-nostdin","-f","rawvideo","-pix_fmt","bgr0","-s",f"{SIZE[0]}x{height}",
          "-framerate",str(hz),"-i","pipe:0","-an","-threads","2","-c:v","libx264","-pix_fmt","yuv420p",
          "-crf","13","-preset","veryfast","-movflags","+faststart",path]
    with sp.Popen(cmd, stdin=sp.PIPE) as pipe:
        begin=time.monotonic()
        for i in range(seconds*hz):
            due=begin+i/hz
            if due>time.monotonic():
                time.sleep(max(0,due-time.monotonic()))
            data=win.pixels(height)
            times.append(round(time.monotonic()-begin,5))
            pipe.stdin.write(data)
            if i%hz==hz//2:
                Image.frombytes("RGB",(SIZE[0],height),data,"raw","BGRX").save(out/f"h{i:03}.png")
            inks.append(hashlib.sha256(data).hexdigest())
            image=Image.frombytes("RGB",(SIZE[0],height),data,"raw","BGRX")
            box=image.crop((310,12,351,53))
            taps.append(hashlib.sha256(box.tobytes()).hexdigest()[:16])
            if i==0: cells=Image.new("RGB",(41*hz,41*seconds))
            cells.paste(box,(41*(i%hz),41*(i//hz)))
        pipe.stdin.close()
        check(pipe.wait(10)==0 and path.stat().st_size>10000, "Video unavailable")
    cells.save(out/"title-samples.png")
    return dict(title=taps,times=times, unique=len(set(inks)), span=times[-1], slow=sum(y-x>0.050 for x,y in zip(times,times[1:])))

def control(win, proc, seconds):
    win.start()
    start=snapshot(proc)
    peak=start[3]
    rectangles=0
    for i in range(seconds*4):
        rectangles += win.until(start[0]+(i+1)/4) or 0
        last=snapshot(proc)
        peak=max(last[3],peak)
    return dict(seconds=round(last[0]-start[0],4), cpu=cpu_pct(start,last,1),main=cpu_pct(start,last,2),
                rss=round(last[3],3),peak=round(peak,3),rectangles=rectangles if win.valid else None)

def one(spec):
    import psutil
    cache=Path.home()
    check(Path.cwd()==cache and cache.name.startswith("run-") and os.environ.get("DISPLAY"),"private Xvfb home required")
    os.environ["STRESS_CHAT_CACHE"]=str(cache)
    launcher=load_tools(spec["source"])
    launcher.SEED=Path(spec["seed"])
    night=spec["night"]
    profile,home,peer,env=launcher.isolated(argparse.Namespace(channel=False,count=spec["count"],night=night,action="check"),0)
    check(peer == PEER and home.is_relative_to(cache) and profile.startswith("stress-")
          and not (home/profile).exists(),"expected a new private sample")
    app=Path(spec["app"])
    out=Path(spec["out"])
    out.mkdir()
    target=int(spec["peer"])
    env.update(TG_RUST_ONLY=spec["strict"],LD_LIBRARY_PATH=str(app.parent),LOOM_TIMING_ONLY="1",
               TG_OFFLINE_SEED_STRESS_PEER=str(target),TG_RUST_UI_FALLBACK=str(cache/"fallback.log"),
               TG_HEADER_ROLE=spec.get("role",""),TG_SAMPLE_HEADERS=spec["route"],TG_SAMPLE_TINT="1" if spec["tint"] else "0")
    cmd=launcher.desktop_command(app,home,profile,target,night)
    check(cmd == [str(app), "--root", str(home/profile), "--sample", str(launcher.SEED),
                  "--open", "chat.screen", "--peer", str(target), "--night" if night else "--day"],
          "expected sample route")
    log=cache/"app.log"
    def opened(): return launcher.opened(home/profile,target)
    with process(["openbox","--sm-disable"]):
        wait_until(lambda: "window id #" in command("xprop","-root","_NET_SUPPORTING_WM_CHECK"), "WM start")
        with log.open("wb") as stream, process(cmd, env, stream) as child:
            verify(child,cmd)
            win=Window(child.pid)
            proc=psutil.Process(child.pid)
            info=dict(peer=target,night=night,strict=spec["strict"],route=spec["route"],
                      tint=spec["tint"],seed=spec["seed_sha256"])
            try:
                wait_ready(child,log,opened,spec["count"],0)
            except RuntimeError as err:
                info["failed"]=str(err)
                if child.poll() is None: win.snapshot(out/"unready.png")
                (out/"early.json").write_text(json.dumps(info))
                raise
            verify(child,cmd)
            verify_renderer(child,app)
            if spec["route"] in ("saved","group"):
                time.sleep(0.8)
                win.snapshot(out/"before-search.png")
                command("xdotool","key","--clearmodifiers","ctrl+f")
            if spec["film"]:
                info["startup"]=film(win,out,seconds=7)
            time.sleep(0.7)
            if spec["route"] in ("saved","group","search"):
                win.snapshot(out/"after-search.png")
            info["rest"]=control(win,proc,3)
            win.snapshot(out/"screen.png")
            import re
            lines = log.read_text(errors="replace").splitlines()
            facts = set()
            for l in lines:
                match = re.search(r'HeaderFixture: (topic 2|forum items=\d+|saved files=\d+)', l)
                if match: facts.add(match[1])
            role = spec.get("role","")
            if role:
                marker = "HeaderFixture: input="+role+" provider="+("0" if role == "missing" else "1")
                check(any(marker in line for line in lines), "Requested frame-source condition not established")
                info["condition"]=marker
            info["fixture"]=sorted(facts)
            info["stress_open"]=opened()
            wanted={"topic":"topic 2","tabs":"forum items=3","saved":"saved files=1","search":"saved files=1"}
            check(info["stress_open"] and (spec["route"] not in wanted or wanted[spec["route"]] in facts),
                  "Missing expected chat or title data in sample")
            print(spec["route"],"fixture",info["fixture"])
            # Emit counts only. No account data or application logs are exported.
            reasons=cache/"fallback.log"
            info["reasons"] = len(reasons.read_text(errors="replace").splitlines()) if reasons.exists() else None
            verify(child,cmd)
            verify_renderer(child,app)
    (cache/"sample.json").write_text(json.dumps(info))
    (out/"result.json").write_text(json.dumps(info))

def run_one(home, spec):
    env = dict(PATH="/usr/bin:/bin", LC_ALL="C.UTF-8", HOME=str(home), XDG_SESSION_TYPE="x11",
               XDG_RUNTIME_DIR=str(home), XDG_CONFIG_HOME=str(home / ".config"),
               XDG_CACHE_HOME=str(home / ".cache"), XDG_DATA_HOME=str(home / ".local/share"),
               DBUS_SYSTEM_BUS_ADDRESS="unix:path=" + str(home / "no-system-bus"))
    cmd = ["xvfb-run", "-a", "-s", "-screen 0 1280x900x24 -nolisten tcp",
           "dbus-run-session", "--", sys.executable, "-Bu", SCRIPT, "--one", json.dumps(spec)]
    child = sp.Popen(cmd, cwd=home, env=env, start_new_session=True)
    try:
        rc = child.wait(180)
    except BaseException:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(child.pid, signal.SIGKILL)
        child.wait()
        raise
    check(rc == 0, f"Isolated probe failed, exit status {rc}")
    return json.loads((home / "sample.json").read_text())



def run():
    source,binary,dest=map(lambda x:Path(x).resolve(),sys.argv[1:4])
    launcher=load_tools(source)
    dest.mkdir(parents=True,exist_ok=False)
    count=6
    with tempfile.TemporaryDirectory(prefix="frame-sample-") as root:
        seed=Path(os.environ.get("HEADER_INPUT", Path(root)/"input"))
        rows=launcher.fixtures.history(count, only=("text",))
        if not seed.exists():
            launcher.fixtures.prepare(seed,rows)
        plan=json.loads((seed/"stress.json").read_bytes())
        check(plan["rows"]==rows and plan["content"]==launcher.fixtures.CONTENT
              and plan["content"]["topics"]==["Orbit","Guidance","Telemetry"]
              and (seed/"sticker.tgs").read_bytes()==launcher.fixtures.animation(),
              "Unexpected sample input")
        seed_sha256=seed_digest(seed)
        jobs={"group": PEER, "topic": PEER, "tabs": PEER, "saved": 7770001, "search": 7770001, "control":7771003}
        errors=[]
        for i,route in enumerate(sys.argv[4:]):
            mode=route.split("-")[0]
            job=Path(root)/("run-"+str(i))
            job.mkdir(mode=0o700)
            check(seed_digest(seed)==seed_sha256,"Fixture changed between runs")
            spec=dict(route=mode,role="missing" if "missing" in route else "plain" if "plain" in route else "",tint="tint" in route,film="nofilm" not in route,strict="1" if "strict" in route else "0",
                      peer=jobs[mode],night="night" in route,count=count,source=str(source),
                      app=str(binary),seed=str(seed),seed_sha256=seed_sha256,out=str(dest/route))
            try:
                values=run_one(job,spec)
                print(route,values.get("rest"),values.get("startup",{}).get("unique"))
            except Exception as err:
                print(route,"failed",err)
                errors.append(route)
        check(seed_digest(seed)==seed_sha256,"Fixture changed during playback")
        check(not errors, "Failed routes "+str(errors))

if __name__=="__main__":
    os.umask(0o077)
    check(sys.platform=="linux" and os.getuid()!=0,"unprivileged Linux only")
    offline()
    if sys.argv[1]=="--one":
        one(json.loads(sys.argv[2]))
    else: run()
