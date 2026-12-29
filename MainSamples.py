#!/usr/bin/python3
"""Compare two Linux Telegram sample builds in an unprivileged private network namespace.

    stressprobe.py CLIENT BEFORE_TELEGRAM AFTER_TELEGRAM OUT --rounds 3 --hard

One round is ABBA *per rate*. No app logs, database contents, or screenshots
leave the temporary home. XDamage gaps describe X11 writes, not frame or input
latencies. The stress rate is a timer request, not a measured throughput.
"""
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



class TrialStacks:
    def __init__(self, process, exe):
        import ctypes as c
        import psutil
        check(process.pid > 1 and process.is_running() and process.ppid() == os.getpid()
              and process.uids().effective == os.geteuid() and os.geteuid() > 0
              and Path(process.exe()).samefile(exe) and exe.name=="Telegram"
              and [r.split(":",1)[0].strip() for r in Path(f"/proc/{process.pid}/net/dev").read_text().splitlines()[2:]] == ["lo"]
              and Path(f"/proc/{process.pid}/ns/net").samefile("/proc/self/ns/net"), "Not the offline child process")
        self.target=process
        self.names={}
        self.series=[]
        self.spi=c.CDLL("libdw.so.1")
        self.c=c
        P,I,S,B,U=c.c_void_p,c.c_int,c.c_char_p,c.c_bool,c.c_uint64
        self.walk=c.CFUNCTYPE(I,P,P)
        def api(name, result, *arguments):
            f=getattr(self.spi, "dwfl_"+name)
            f.argtypes=arguments; f.restype=result
            setattr(self,name,f)
        api('begin',P,P)
        api('end',None,P)
        api('linux_proc_report',I,P,I)
        api('report_end',I,P,P,P)
        api('linux_proc_attach',I,P,I,B)
        api('getthread_frames',I,P,I,self.walk,P)
        api('frame_pc',B,P,c.POINTER(U),c.POINTER(B))
        api('addrmodule',P,P,U)
        api('module_addrname',S,P,U)
        self.cb=(P*4)(c.cast(self.spi.dwfl_linux_proc_find_elf,P),
                      c.cast(self.spi.dwfl_standard_find_debuginfo,P),None,None)
        self.ctx=self.begin(self.cb)
        check(self.ctx and self.linux_proc_report(self.ctx, process.pid)==0
              and self.report_end(self.ctx,None,None)==0
              and self.linux_proc_attach(self.ctx,process.pid,False)==0, "elfutils not available for this child")
        self.sample(-1)
        check(len(self.series[0][2])>=2, "No native frames on the test process")
        print("Offline child's main thread sample depth:",len(self.series[0][2]),flush=True)
        self.series.clear()

    def sample(self,bin_index):
        c=self.c
        addresses=[]
        pc=c.c_uint64()
        active=c.c_bool()
        @self.walk
        def visit(frame, unused):
            if not self.frame_pc(frame,c.byref(pc),c.byref(active)):
                return 1
            if pc.value:
                addresses.append(pc.value-(0 if active.value else 1))
            return int(len(addresses)>=80)
        check(self.target.is_running(), "Child exited")
        at=time.monotonic_ns()
        self.getthread_frames(self.ctx,self.target.pid,visit,None)
        elapsed=time.monotonic_ns()-at
        self.series.append((bin_index,round(elapsed/1000000,2),addresses))

    def result(self):
        import re
        for seq,dt,addresses in self.series:
            for pc in addresses:
                if pc not in self.names:
                    mod=self.addrmodule(self.ctx,pc)
                    name=self.module_addrname(mod,pc) if mod else None
                    if not name or not re.fullmatch(rb"[A-Za-z0-9_$.@+-]+",name):
                        name=b"?"
                    self.names[pc]=name.decode()[:600]
        strings=sorted(set(self.names.values()))
        key={v:k for k,v in enumerate(strings)}
        return dict(names=strings, bins_walk_ms_frames=[[n,dt,[key[self.names[a]] for a in pcs]] for n,dt,pcs in self.series])

    def close(self):
        self.end(self.ctx)

def measure(win, proc, files, seconds, gate, screen, sampler):
    import random
    jitter=random.Random(855)
    win.start()
    bins = []
    wal = wal_state(files)
    region=win.crop()
    first = prev = snapshot(proc)
    rss = [first[3]]
    for i in range(1, seconds + 1):
        if i in (4,16):
            check(not gate.exists(), "Gate already open")
            gate.touch(exist_ok=False)
        if i in (8,20):
            check(gate.is_file() and not gate.is_symlink() and gate.stat().st_size==0,"Unexpected gate")
            gate.unlink()
        deadline = first[0]+i
        rectangles=0
        while time.monotonic()+.024<deadline:
            target=time.monotonic()+jitter.uniform(.059,.097)
            sampler.sample(i)
            rectangles+=win.until(min(target,deadline)) or 0
        rectangles+=win.until(deadline) or 0
        cur = snapshot(proc)
        new = wal_state(files)
        bins.append(dict(seconds=round(cur[0] - prev[0], 4), process=cpu_pct(prev, cur, 1),
                         main=cpu_pct(prev, cur, 2), rss_mib=round(cur[3], 2), rectangles=rectangles,
                         write_chars=cur[4] - prev[4], wal_changed=new != wal if files else None))
        bins[-1]["enabled"] = bool(gate.exists())
        new_region=win.crop()
        bins[-1]["row_pixels"]=changed(region,new_region)
        region=new_region
        if i in (3,7,10,15,19,23,27):
            screen("t%02d"%i)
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


def check_composer(win, gate, screen, proc):
    from PIL import Image
    def read():
        raw = win.win.get_image(370,596,152,24,win.x.ZPixmap,0xffffffff)
        return Image.frombytes("RGB", (152,24), raw.data, "raw", "BGRX")
    check(not gate.exists(), "Busy before key test")
    gate.touch(exist_ok=False)
    win.until(time.monotonic()+1.6)
    screen("key-start")
    source = read()
    check(proc.is_running() and command("xdotool", "getactivewindow") == win.wid and
          command("xdotool","getwindowpid",win.wid) == win.pid, "Fresh foreground profile")
    begin=time.monotonic()
    sp.run(["xdotool","key","--clearmodifiers","--delay","16","k","e","y","5"],check=True,timeout=4)
    sent=time.monotonic()
    stamps=[]
    validation=[]
    for at,image in enumerate(("key-live","key-stop")):
        if at:
            check(gate.is_file() and not gate.is_symlink() and gate.stat().st_size==0,"Invalid gate")
            gate.unlink()
        while time.monotonic()<sent+3.0*(at+1):
            win.until(time.monotonic()+.018)
            n=changed(source,read())
            stamps.append((round((time.monotonic()-begin)*1000,1),n))
        screen(image)
        validation.append(stamps[-1])
    return dict(injected_ms=round((sent-begin)*1000,1),first_change_ms=next((x for x,n in stamps if n>140),None),
                active=validation[0],paused=validation[1],samples=len(stamps))

def observe(child, home, gate, spec):
    import psutil
    proc = psutil.Process(child.pid)
    win = Window(child.pid)
    try:
        time.sleep(spec["settle"])
        files = sorted(home.rglob("*-wal"))
        def screen(stage):
            win.crop()
            raw = win.win.get_image(0,0,*SIZE,win.x.ZPixmap,0xffffffff)
            from PIL import Image
            Image.frombytes("RGB", SIZE, raw.data, "raw", "BGRX").save(Path.home()/(stage+".png"))
        screen("start")
        frozen = win.crop()
        before = wal_state(files)
        start = proc.io_counters().write_chars
        time.sleep(1)
        quiet_writes = proc.io_counters().write_chars - start
        quiet_wal = wal_state(files) != before if files else None
        baseline = win.crop()
        check(not gate.exists(), "Stress gate was already open")
        check(spec["rate"] and spec["seconds"]==27, "gate schedule")
        initial = win.crop()
        screen("warm")
        files = sorted(home.rglob("*-wal"))
        first = time.monotonic_ns()
        profile=TrialStacks(proc,Path(spec["app"]))
        try:
            first=time.monotonic_ns()
            result=measure(win,proc,files,spec["seconds"],gate,screen,profile)
            result["samples"]=profile.result()
        finally:
            profile.close()
        result["span_ns"] = (first, time.monotonic_ns())
        final = win.crop()
        screen("end")

        for stage, image in (("ready", baseline), ("initial", initial), ("last", final)):
            image.save(Path.home() / (stage + ".png"))
        result.update(pre_gate_write_chars_1s=quiet_writes, pre_gate_wal_changed_1s=quiet_wal,
                      pre_gate_changed_px_1s=changed(frozen, baseline),
                      warmup_changed_px=changed(baseline, initial), timed_changed_px=changed(initial, final),
                      initial_colors=len(initial.getcolors(490 * 404)), final_colors=len(final.getcolors(490 * 404)))
        issues = []
        if min(result["initial_colors"], result["final_colors"]) < 8:
            issues.append("near-blank history region")
        if abs(result["seconds"] - spec["seconds"]) > 0.25:
            issues.append("sampling overrun")
        if spec["rate"]:
            if (result["wal_changed_bins"] or 0) < 6:
                issues.append("sustained SQLite activity unconfirmed")
            if result["timed_changed_px"] < 10:
                issues.append("history-region change unconfirmed")
        result["warnings"] = issues
        return result
    finally:
        win.d.close()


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
            import re
            start_ns, end_ns = result.pop("span_ns")
            events = re.findall(rb"(?m)^\[rows-clock\] (\d+) ([a-zA-Z]+) (\d+) (\d+) (\d+) (\d+) (\d+)$", log.read_bytes())
            series = {}
            for tm,stage,n,k,s,w,r in events:
                if not start_ns <= int(tm) < end_ns: continue
                tag=stage.decode()
                for kind in [tag] + (["single"] if int(s) else []):
                    series.setdefault(kind,[]).append(list(map(int,[n,k,w,r])))
            def summarize(rows):
                return dict(calls=len(rows),median_rows=statistics.median(c[0] for c in rows),
                    max_rows=max(c[0] for c in rows),ops=sum(c[1] for c in rows),
                    cpu_apply_ms=round(sum(c[2] for c in rows)/1e6,3),cpu_read_ms=round(sum(c[3] for c in rows)/1e6,3),
                    p95_read_us=round(sorted(c[3] for c in rows)[math.ceil(len(rows)*0.95)-1]/1000,3))
            result['rows_clock']={k:summarize(v) for k,v in series.items()}
            result['startup_included_records']=len(events)
            print("cpu (stages overlap)",result['rows_clock'],flush=True)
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


METRICS = ("process_cpu", "main_cpu", "rss_mean_mib", "rss_peak_sample_mib",
           "damage_rectangles", "damage_gap_p95_ms", "wal_changed_bins")


def summarize(rows):
    blocks = []
    for i in range(0, len(rows), 4):
        runs = rows[i:i + 4]
        check("".join(r["side"] for r in runs) == "ABBA" and len({r["seed_sha256"] for r in runs}) == 1,
              "Incomplete or mismatched block")
        block = dict(round=runs[0]["round"], warnings=[r["id"] for r in runs if r["warnings"]])
        for field in METRICS:
            vals = [r[field] for r in runs]
            if None in vals:
                continue
            a, b = (vals[0] + vals[3]) / 2, (vals[1] + vals[2]) / 2
            block[field] = dict(A=round(a, 4), B=round(b, 4), delta=round(b - a, 4),
                                relative_pct=round((b - a) * 100 / a, 3) if a > 0 else None)
        blocks.append(block)
    medians = {}
    for field in METRICS:
        if all(field in block for block in blocks):
            medians[field] = {}
            for key in ("A", "B", "delta", "relative_pct"):
                values = [b[field][key] for b in blocks]
                medians[field][key] = statistics.median(values) if None not in values else None
    return dict(blocks=blocks, descriptive_medians_all_blocks=medians,
                unflagged=not any(b["warnings"] for b in blocks))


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
            for position, side in enumerate("AA", 1):
                name = f"rate{rate}-r{rnd}-{position}{side}"
                spec = dict(source=str(args.client.resolve()), app=str(apps[side]), seed=str(seed),
                            rate=rate, count=args.count, settle=args.settle, warmup=args.warmup, seconds=args.seconds)
                with tempfile.TemporaryDirectory(prefix="run-", dir=work) as path:
                    t0 = time.monotonic()
                    result = run_one(Path(path), spec)
                    for stage in ("ready", "initial", "last", "start", "warm", "end", "t03","t07","t10","t15","t19","t23","t27"):
                        (out / (name+"-"+stage+".png")).write_bytes((Path(path) / (stage + ".png")).read_bytes())
                    routes = Path(path) / "routes.tsv"
                    result["declined_records"] = len(routes.read_bytes().splitlines()) if routes.is_file() else 0
                    elapsed = round(time.monotonic() - t0, 2)
                check(seed_digest(seed) == digest, "Shared fixture was modified")
                result.update(id=name, side=side, round=rnd, rate=rate, hard=hard, count=args.count,
                              seed_sha256=digest, warmup=args.warmup, settle=args.settle, run_seconds=elapsed)
                (out / (name + ".json")).write_text(json.dumps(result, indent=2) + "\n")
                samples[rate].append(result)
                print(name, elapsed, "s", {k: result[k] for k in (*METRICS, "timed_changed_px", "warnings")},
                      flush=True)
        print("Names and sample indexes only", flush=True)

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
