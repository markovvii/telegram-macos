#!/usr/bin/python3
"""IdleClock diagnostic for the prebuilt sample app with Publication.py enabled.

Run as a user in a private unshare --net namespace. No display or TG variables.
Background.py APP PROOF [--messages 1000 1] [--mode strict mixed swift] [--seconds 6]
By default two strict sessions run. Each measures one chat and the result of Escape.
Output contains only synthetic screenshots, counters and timings. Raw logs are temporary.
"""
import argparse
from collections import Counter
import contextlib
import re
import json
import math
import os
from pathlib import Path
import select
import signal
import struct
import subprocess as sp
import sys
import tempfile
import time

SCRIPT = Path(__file__).resolve()
PEERS = {1000: 7780000, 1: 7780001}
# Requested values of TG_RUST_UI_PAGES, TG_RUST_ONLY. A reported mode is not proof of rendering.
MODES = {"strict": ("1", "1"), "mixed": ("1", "0"), "swift": ("0", "0")}
ROW = re.compile(rb"(?m)^\[rows-clock\] (\d+) ([a-zA-Z]+) (\d+) (\d+) (\d+) (\d+) (\d+)$")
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


def rectangle(event):
    area = getattr(event, "area", None)
    if hasattr(area, "x"):
        return area.x, area.y, area.width, area.height
    if isinstance(area, (tuple, list)) and len(area) == 4:
        return tuple(area)
    raw = getattr(event, "_binary", None)
    check(raw is not None and len(raw) == 32, "Missing XDamage area")
    return struct.unpack_from("=hhHH", raw, 16)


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
        self.areas = Counter()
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
            self.areas.clear()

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
                self.areas[rectangle(e)] += 1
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


def mapped(proc, app):
    want = app.with_name("libloom_gpui.so").stat()
    executable = False
    drivers = set()
    for line in Path(f"/proc/{proc.pid}/maps").read_text().splitlines():
        fields = line.split(None, 5)
        if len(fields) != 6:
            continue
        _, perms, _, dev, inode, path = fields
        base = Path(path).name
        if base.startswith("libloom_gpui.so"):
            check(int(inode) == want.st_ino and not path.endswith(" (deleted)") and
                  tuple(int(n, 16) for n in dev.split(":")) == (os.major(want.st_dev), os.minor(want.st_dev)),
                  "Unexpected mapped Loom library")
            executable |= "x" in perms
        for driver in ("libvulkan_lvp", "libLLVM", "swrast_dri", "libvulkan.so", "libEGL"):
            if base.startswith(driver):
                drivers.add(driver)
    check(executable, "Missing executable libloom_gpui.so mapping")
    return sorted(drivers)


def thread_runtime(task):
    # The first column is nanoseconds actually running, distinct from time on the run queue.
    try:
        return int((task / "schedstat").read_text().split()[0])
    except FileNotFoundError:
        return None


def snapshot(proc, task, stream, fallback):
    cpu = proc.cpu_times()
    leader = (task / "stat").read_text().rsplit(")", 1)[1].split()
    tick = os.sysconf("SC_CLK_TCK")
    io = proc.io_counters()
    switches = proc.num_ctx_switches()
    counters = dict(read_chars=io.read_chars, write_chars=io.write_chars,
                    read_calls=io.read_count, write_calls=io.write_count,
                    read_bytes=io.read_bytes, write_bytes=io.write_bytes,
                    main_voluntary_switches=switches.voluntary, main_preemptions=switches.involuntary,
                    log_bytes=os.fstat(stream.fileno()).st_size,
                    fallback_bytes=fallback.stat().st_size if fallback.is_file() else 0)
    return dict(cpu=cpu.user + cpu.system, system=cpu.system,
                main=(int(leader[11]) + int(leader[12])) / tick, main_system=int(leader[12]) / tick,
                counters=counters, rss=round(proc.memory_info().rss / 1048576, 2),
                threads=proc.num_threads(), ns=time.monotonic_ns())


def interval(a, b):
    elapsed = (b["ns"] - a["ns"]) / 1e9
    def pct(field):
        return round(100 * (b[field] - a[field]) / elapsed, 3)
    return dict(seconds=round(elapsed, 5), process_cpu=pct("cpu"), main_cpu=pct("main"),
                process_system=pct("system"), main_system=pct("main_system"),
                rss_mib=b["rss"], threads=b["threads"],
                **{k: v - a["counters"][k] for k, v in b["counters"].items()})


def rows(events, start_ns, end_ns):
    # Stage timings overlap. A row is attributed to the interval in which the probe logged it.
    result = {}
    for ts, stage, n, k, _, work, read in events:
        if start_ns <= int(ts) < end_ns:
            item = result.setdefault(stage.decode("ascii"), dict(calls=0, max_rows=0, ops=0, work_ns=0, read_ns=0))
            item["calls"] += 1
            item["max_rows"] = max(item["max_rows"], int(n))
            item["ops"] += int(k)
            item["work_ns"] += int(work)
            item["read_ns"] += int(read)
    return result


def events_in(stream):
    # pread does not move the application writer's file offset.
    size = os.fstat(stream.fileno()).st_size
    check(size < 32 * 1024 * 1024, "Unexpected volume of private app diagnostics")
    data = os.pread(stream.fileno(), size, 0)
    return ROW.findall(data)


def measure(win, proc, root, stream, fallback, seconds):
    task = Path(f"/proc/{proc.pid}/task/{proc.pid}")
    files = sorted(root.rglob("*-wal"))
    wal = wal_state(files)
    win.start()
    check(win.valid, "No positive XDamage control")
    samples = [snapshot(proc, task, stream, fallback)]
    slices = []
    bins = []
    runtime = thread_runtime(task)
    for i in range(seconds):
        bucket = []
        active = []
        for j in range(10):
            deadline = (samples[0]["ns"] + (10 * i + j + 1) * 100_000_000) / 1e9
            count = win.until(deadline)
            now = thread_runtime(task)
            bucket.append(count)
            active.append(None if runtime is None or now is None else now - runtime)
            runtime = now
        samples.append(snapshot(proc, task, stream, fallback))
        new = wal_state(files)
        slices.extend(zip(bucket, active))
        bins.append(dict(**interval(samples[-2], samples[-1]), wal_changed=new != wal if files else None,
                         damage_by_100ms=bucket, main_runtime_ns_by_100ms=active))
        wal = new
    win.d.damage_destroy(win.did)
    win.d.sync()
    win.did = None
    events = events_in(stream)
    for entry, a, b in zip(bins, samples, samples[1:]):
        entry["rows_clock"] = rows(events, a["ns"], b["ns"])
    first, last = samples[0], samples[-1]
    check(sum(n for n, _ in slices) == sum(win.areas.values()), "Missing XDamage intervals")
    measured = [t for _, t in slices if t is not None]
    quiet = [t for count, t in slices if not count and t is not None]
    return dict(**interval(first, last), wal_files=len(files),
                wal_changed_bins=sum(b["wal_changed"] for b in bins) if files else None,
                xdamage_valid=True, damage_rectangles=sum(win.areas.values()),
                damage_distinct_gaps=len(win.gaps), damage_gap_p95_ms=p95(win.gaps),
                damage_gap_max_ms=max(win.gaps, default=None),
                damage_xywh_counts=[[*box, n] for box, n in win.areas.most_common(24)],
                damage_distinct_rectangles=len(win.areas), main_runtime_ms=round(sum(measured) / 1e6, 3) if measured else None,
                no_damage_100ms_bins=len(quiet), main_in_no_damage_bins_ms=round(sum(quiet) / 1e6, 3) if measured else None,
                rows_probe_seen=bool(events), rows_before_interval=sum(int(event[0]) < first["ns"] for event in events),
                rows_clock=rows(events, first["ns"], last["ns"]), bins=bins)


def selection(image):
    # Day theme in the fixed-size six-row fixture. Report this as a visual hint only.
    def blue(pixel):
        r, g, b = pixel
        return g > r + 30 and b > r + 85
    return sum(blue(image.getpixel((284, y))) for y in range(90, 510))


def one(spec):
    import psutil
    home = Path.home()
    check(home == Path.cwd() and home.name.startswith("clock-bg-") and os.getenv("DISPLAY"),
          "Expected private Xvfb home")
    app, output = Path(spec["app"]), Path(spec["out"])
    output.mkdir()
    peer = PEERS[spec["messages"]]
    pages, strict = MODES[spec["mode"]]
    root, seed, fallback = home / "test-telegram", home / "test-seed", home / "declined"
    check(not root.exists(), "Use a fresh home")
    seed.mkdir()
    env = dict(os.environ, LD_LIBRARY_PATH=str(app.parent), NO_AT_BRIDGE="1",
               TG_OFFLINE_SEED_CHATS="2", TG_OFFLINE_SEED_STRESS_PEER=str(peer),
               TG_OFFLINE_SEED_ONLINE="1", TG_ISOLATED_PROFILE="clock-isolated",
               TG_RUST_ONLY=strict, TG_RUST_UI_PAGES=pages,
               TG_RUST_UI_FALLBACK=str(fallback), LOOM_TIMING_ONLY="1")
    cmd = [str(app), "--root", str(root), "--sample", str(seed), "--open",
           "chat.screen", "--peer", str(peer), "--day"]
    with process(["openbox", "--sm-disable"]):
        wait_until(lambda: "window id #" in command("xprop", "-root", "_NET_SUPPORTING_WM_CHECK"), "WM")
        with tempfile.TemporaryFile(dir=home) as log, process(cmd, env, log) as child:
            verify(child, cmd)
            w = Window(child.pid)
            proc = psutil.Process(child.pid)
            wait_until(lambda: any(p.read_bytes() == str(peer).encode() for p in home.rglob("stress-peer")),
                       "Missing offline chat route marker", 30)
            time.sleep(spec["settle"])
            startup = events_in(log)
            marker_stages = Counter(event[1].decode("ascii") for event in startup)
            if not startup:
                print(output.name, "No positive rows-clock control at startup. Verify the instrumented bundle.", flush=True)
            report = dict(mode=spec["mode"], peer=peer, seeded_messages=spec["messages"],
                          TG_RUST_ONLY=strict, TG_RUST_UI_PAGES=pages, TG_OFFLINE_SEED_CHATS=2,
                          size=SIZE, mapped_drivers=mapped(proc, app), startup_rows_clock=marker_stages,
                          startup_log_bytes=os.fstat(log.fileno()).st_size,
                          startup_fallback_bytes=fallback.stat().st_size if fallback.is_file() else 0)
            pictures = {}
            def record(name):
                verify(child, cmd)
                start = w.crop()
                old = fallback.stat().st_size if fallback.is_file() else 0
                row = measure(w, proc, root, log, fallback, spec["seconds"])
                if fallback.is_file():
                    from collections import Counter
                    import re
                    with fallback.open("rb") as f:
                        f.seek(old)
                        lines = f.read(500000).decode("utf8","replace").splitlines()
                    row["fallback_counts"] = Counter(re.sub(r"0x[0-9a-f]+|[0-9]{4,}","#",line[:118]) for line in lines if line and "/" not in line).most_common(10)
                end = w.crop()
                verify(child, cmd)
                mapped(proc, app)
                pictures[name] = end
                start.save(output / (name + ".png"))
                end.save(output / (name + "-end.png"))
                row["changed_pixels"] = changed(start, end)
                row["selection_blue_start_end"] = [selection(start), selection(end)]
                report[name] = row
                (output / "cpu.json").write_text(json.dumps(report, indent=2))
                print(output.name, name, "CPU", row["process_cpu"], "main", row["main_cpu"],
                      "damage", row["damage_rectangles"], "main ms in no-damage bins", row["main_in_no_damage_bins_ms"],
                      "of", row["main_runtime_ms"], "rows", {k: v["calls"] for k, v in row["rows_clock"].items()},
                      "log bytes", row["log_bytes"], "fallback bytes", row["fallback_bytes"], flush=True)
            record("before")
            check(command("xdotool", "getactivewindow") == w.wid, "Expected the private sample window")
            sp.run(["xdotool", "key", "--clearmodifiers", "--delay", "42", "Escape"], check=True, timeout=10)
            time.sleep(spec["settle"])
            record("escape")
            left, right = pictures["before"], pictures["escape"]
            pane = (300, 0, *SIZE)
            report["pane_changes_after_escape"] = changed(left.crop(pane), right.crop(pane))
            report["selection_cleared"] = selection(left) >= 30 and selection(right) < 10
            print(output.name, "Escape pane pixels changed", report["pane_changes_after_escape"],
                  "blue selection cleared", report["selection_cleared"], flush=True)
            (output / "cpu.json").write_text(json.dumps(report, indent=2))
            w.d.close()


def run_one(home, spec):
    env = dict(PATH="/usr/bin:/bin", LC_ALL="C.UTF-8", HOME=str(home), XDG_SESSION_TYPE="x11",
               XDG_RUNTIME_DIR=str(home), XDG_CONFIG_HOME=str(home / ".config"),
               XDG_CACHE_HOME=str(home / ".cache"), XDG_DATA_HOME=str(home / ".local/share"),
               DBUS_SYSTEM_BUS_ADDRESS="unix:path=" + str(home / "no-system-bus"))
    cmd = ["xvfb-run", "-a", "-s", "-screen 0 1280x900x24 -nolisten tcp",
           "dbus-run-session", "--", sys.executable, "-Bu", SCRIPT, "--one", json.dumps(spec)]
    child = sp.Popen(cmd, cwd=home, env=env, start_new_session=True)
    try:
        rc = child.wait(90 + 2 * (spec["settle"] + spec["seconds"]))
    except BaseException:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(child.pid, signal.SIGKILL)
        child.wait()
        raise
    check(rc == 0, f"Isolated probe failed, exit status {rc}")


def main():
    if sys.argv[1:2] == ["--one"]:
        offline()
        one(json.loads(sys.argv[2]))
        return
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--messages", nargs="+", type=int, choices=PEERS, default=[1000, 1])
    parser.add_argument("--mode", nargs="+", choices=MODES, default=["strict"])
    parser.add_argument("--seconds", type=int, default=6)
    parser.add_argument("--settle", type=int, default=5)
    args = parser.parse_args()
    offline()
    check("DISPLAY" not in os.environ and not any(k.startswith("TG_") for k in os.environ), "Private profile only")
    app, output = args.app.resolve(), args.output.resolve()
    check(app.name == "Telegram" and os.access(app, os.X_OK) and app.with_name("libloom_gpui.so").is_file(),
          "Use the extracted Telegram Release bundle")
    check(2 <= args.seconds <= 60 and 1 <= args.settle <= 60, "Invalid sampling duration")
    check(len(set(args.mode)) == len(args.mode) and len(set(args.messages)) == len(args.messages),
          "Each requested case must be unique")
    output.mkdir(exist_ok=True)
    failed = []
    for mode in args.mode:
        for messages in args.messages:
            target = output / f"background-{mode}-{messages}"
            with tempfile.TemporaryDirectory(prefix="clock-bg-") as home:
                try:
                    run_one(Path(home), dict(app=str(app), out=str(target), mode=mode, messages=messages,
                                             seconds=args.seconds, settle=args.settle))
                except RuntimeError as err:
                    print(target.name, err, file=sys.stderr, flush=True)
                    failed.append(target.name)
    check(not failed, f"Failed private sessions: {failed}")


if __name__ == "__main__":
    main()
