#!/usr/bin/python3
"""Compare two Linux Telegram sample builds in an unprivileged private network namespace.

    tailcost.py CLIENT BEFORE_TELEGRAM AFTER_TELEGRAM OUT --rounds 3 --hard

One round is ABBA *per rate*. No app logs, database contents, or screenshots
leave the temporary home. XDamage gaps describe X11 writes, not frame or input
latencies. The stress rate is a timer request, not a measured throughput.

Requires the Release Timing.py hooks, Python 3, psutil, PIL, python-xlib and
the original stress-chat fixture, DBus, Openbox, Xvfb, xdotool and X11 tools.
Optional unprivileged perf with DWARF, linux-tools-generic and GNU coreutils.
Only the verified offline sample leader is profiled. Artifacts contain numeric
marker sequences and aggregate symbol counts, never perf.data or raw stacks.
"""
import argparse
from bisect import bisect_right
from collections import Counter, defaultdict
import re
import resource
import threading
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



MARK = re.compile(rb"^\[rows-clock\] (\d{1,20}) (drain|publish|replace|delta|full) (\d{1,15}) (\d{1,15}) ([01]) (\d{1,20}) (\d{1,20})$")
STAGES = ("drain", "publish", "replace", "delta", "full")
DRAIN, PUBLISH, REPLACE, DELTA, FULL = range(5)


def markers(lines, begin, end):
    rows, total, malformed = [], 0, 0
    for line in lines:
        if b"[rows-clock]" not in line:
            continue
        match = MARK.fullmatch(line.rstrip(b"\r\n"))
        if not match:
            malformed += 1
            continue
        total += 1
        ns, stage, n, k, single, work, read = match.groups()
        if begin <= int(ns) < end:
            rows.append([int(ns) - begin, STAGES.index(stage.decode("ascii")), int(n),
                         int(k), int(single), int(work), int(read)])
    return rows, total, malformed


def rows_clock(rows):
    # Preserve the original per-stage statistics. Stage CPU times overlap.
    series = defaultdict(list)
    for row in rows:
        series[STAGES[row[1]]].append(row)
        if row[4]:
            series["single"].append(row)
    result = {}
    for kind, group in series.items():
        result[kind] = dict(calls=len(group), median_rows=statistics.median(c[2] for c in group),
                            max_rows=max(c[2] for c in group), ops=sum(c[3] for c in group),
                            cpu_apply_ms=round(sum(c[5] for c in group)/1e6, 3),
                            cpu_read_ms=round(sum(c[6] for c in group)/1e6, 3),
                            p95_read_us=round(sorted(c[6] for c in group)[math.ceil(len(group)*.95)-1]/1000, 3))
    return result


def group_class(body):
    if not body:
        return "empty"
    if len(body) % 2:
        return "unpaired"
    for inner, outer in zip(body[::2], body[1::2]):
        if ((inner[1], outer[1]) not in ((DELTA, PUBLISH), (FULL, REPLACE))
                or inner[2:4] != outer[2:4] or outer[4] or outer[6]
                or inner[4] and (inner[3] != 1 or inner[1] != DELTA)
                or inner[5] + inner[6] > outer[5]):
            return "unpaired"
    if len(body) > 2:
        return "multiple_publications"
    if body[1][1] == REPLACE:
        return "replacement"
    return "one_update" if body[0][4] else "other_delta"


def main_bound(readings, hz, windows):
    # The leader's /proc stat reports truncated utime and stime separately.
    # Subtract two ticks even when the fractional start was zero. Bracket the
    # actual reads using CLOCK_MONOTONIC, then charge ALL non-tail wall to CPU.
    if len(readings) < 2:
        return None
    left, right = readings[0], readings[-1]
    wall = right[1] - left[0]
    ticks = right[2] - left[2]
    cpu = max(0, ticks - 2) * 1_000_000_000 // hz
    if wall <= 0 or ticks < 0 or cpu > wall:
        return None
    inside = sum(max(0, min(b, right[1]) - max(a, left[0])) for a, b in windows)
    return max(0, cpu - (wall - inside))


def analyze(rows, malformed, readings, hz):
    # Timing.py stamps the END of each phase. There is no drain-start marker.
    # The first and last partial groups remain available for independent review.
    ordered = all(a[0] <= b[0] for a, b in zip(rows, rows[1:]))
    reliable = ordered and not malformed
    groups, windows, reasons = [], [], Counter()
    cohorts = defaultdict(list)
    start = 0
    for i, drain in enumerate(rows):
        if drain[1] != DRAIN:
            continue
        body = rows[start:i]
        category = group_class(body)
        pubs = [r for r in body if r[1] in (PUBLISH, REPLACE)]
        item = dict(first=start, drain=i, shape=category, publication_count=len(pubs),
                    inner_count=sum(r[1] in (DELTA, FULL) for r in body))
        groups.append(item)
        if not reliable:
            reason = "invalid_marker_stream"
        elif not start:
            reason = "left_boundary"
        elif category in ("empty", "unpaired"):
            reason = category
        else:
            prev, last, stop = rows[start-1][0], pubs[-1][0], drain[0]
            spent = drain[5]
            pub = sum(r[5] for r in pubs)
            residual = spent - pub
            tail = stop - last
            # R is non-publication CPU. It includes preparation and report
            # overhead. Only the part after the last publish stamp is the tail.
            # The CPU of one thread cannot exceed elapsed wall in any interval.
            low = max(0, spent - (last - prev))
            high = min(tail, residual)
            if low > high or pub > last-prev or any(drain[n] for n in (2, 3, 4, 6)):
                reason = "inconsistent_clocks_or_overlap"
            else:
                reason = "paired"
                item.update(tail_wall_ns=tail, residual_cpu_ns=residual,
                            tail_cpu_lower_ns=low, tail_cpu_upper_ns=high,
                            other_residual_cpu_lower_ns=residual-high)
                windows.append((last, stop))
                cohorts[category].append(item)
                cohorts["all_paired"].append(item)
        item["status"] = reason
        reasons[reason] += 1
        start = i + 1
    if start < len(rows):
        groups.append(dict(first=start, end_exclusive=len(rows), status="right_boundary",
                           shape=group_class(rows[start:])))
        reasons["right_boundary"] += 1

    aggregates = {}
    for name, items in cohorts.items():
        subset = [(rows[g["drain"]-1][0], rows[g["drain"]][0]) for g in items]
        wall = [g["tail_wall_ns"] for g in items]
        upper = sum(g["tail_cpu_upper_ns"] for g in items)
        local = sum(g["tail_cpu_lower_ns"] for g in items)
        leader = main_bound(readings, hz, subset)
        lower = max(local, leader or 0)
        aggregates[name] = dict(drains=len(items), tail_wall_ns=sum(wall),
                                median_tail_wall_ns=statistics.median(wall), p95_tail_wall_ns=p95(wall),
                                residual_cpu_ns=sum(g["residual_cpu_ns"] for g in items),
                                other_residual_cpu_lower_ns=sum(g["other_residual_cpu_lower_ns"] for g in items),
                                local_tail_cpu_lower_ns=local, leader_tail_cpu_lower_ns=leader,
                                tail_cpu_lower_ns=lower if lower <= upper else None,
                                tail_cpu_upper_ns=upper if lower <= upper else None,
                                inconsistent_bounds=lower > upper)
    return dict(columns=["offset_ns", "stage", "rows", "ops", "one_update", "work_cpu_ns", "read_cpu_ns"],
                stage_codes=STAGES, markers=rows, malformed=malformed, ordered=ordered,
                leader_columns=["read_begin_ns", "read_end_ns", "cpu_ticks_since_first"],
                leader_ticks=readings, ticks_per_second=hz, groups=groups,
                group_counts=dict(reasons), aggregates=aggregates,
                interpretation=[
                    "Indices are zero-based. Groups end at the drain marker. Clock offsets use CLOCK_MONOTONIC.",
                    "Bounds assume complete serial same-thread drain markers and CPU no faster than monotonic time.",
                    "Tail is the interval from the last publication stamp until drain stamp. It includes logging.",
                    "Residual is drain thread CPU minus publish and replace CPU. Nested delta/full are already counted.",
                    "Lower bound uses the larger of per-drain bounds and leader CPU minus outside wall. Never add bounds across cohorts.",
                    "Pre-publication work and gaps between publications are included in other residual CPU.",
                ]), windows


MAX_BYTES = 32 * 1024 * 1024
MAX_SECONDS = 20
FREQUENCY = 149
PERF_HEADER = re.compile(rb"^\s*(?:\d+/)?(\d+)\s+(\d+)\.(\d{6,9}):\s*(.*)$")
PERF_FRAME = re.compile(rb"^\s*(?:0x)?[0-9a-fA-F]{1,16}\s+(.+?)\s*$")
SYMBOL = re.compile(rb"[A-Za-z_$.][A-Za-z0-9_$.:@-]{0,1023}")


def safe_symbol(raw):
    # No addresses, paths, source lines, C strings, offsets or raw stack text.
    name = re.sub(rb"\+0x[0-9a-fA-F]+$", b"", raw)
    if not SYMBOL.fullmatch(name) or re.fullmatch(rb"[A-Fa-f0-9]{6,}", name):
        return "[unknown]"
    return name.decode("ascii")


class Samples:
    def __init__(self, tid):
        self.tid = tid
        self.leaves = defaultdict(list)
        self.inclusive = defaultdict(list)
        self.ignored = self.unparsed = self.total = 0

    def read(self, lines):
        stamp = leaf = None
        names = set()

        def flush():
            if stamp is not None:
                self.total += 1
                self.leaves[leaf or "[unknown]"].append(stamp)
                for name in names:
                    self.inclusive[name].append(stamp)

        for line in lines:
            match = PERF_HEADER.fullmatch(line.rstrip(b"\n"))
            if match:
                flush()
                names.clear()
                leaf = stamp = None
                if int(match[1]) != self.tid:
                    self.ignored += 1
                    continue
                stamp = int(match[2]) * 1_000_000_000 + int(match[3].ljust(9, b"0"))
                line = match[4]
            elif not line.strip():
                flush()
                names.clear()
                leaf = stamp = None
                continue
            if stamp is None:
                if line.strip():
                    self.unparsed += 1
                continue
            frame = PERF_FRAME.fullmatch(line.rstrip(b"\n"))
            if frame:
                name = safe_symbol(frame[1])
                leaf = leaf or name
                if name != "[unknown]":
                    names.add(name)
        flush()

    def summary(self, begin, end, windows):
        edges = [edge for pair in windows for edge in pair]
        groups = {name: dict(leaf=Counter(), inclusive=Counter()) for name in ("tail", "outside_tail")}
        for field in ("leaf", "inclusive"):
            for name, times in getattr(self, field if field == "inclusive" else "leaves").items():
                for stamp in times:
                    if begin <= stamp < end:
                        group = "tail" if bisect_right(edges, stamp-begin) % 2 else "outside_tail"
                        groups[group][field][name] += 1
        for group in groups.values():
            group["sample_count"] = sum(group["leaf"].values())
            group["unknown_leaf"] = group["leaf"]["[unknown]"]
            for field in ("leaf", "inclusive"):
                group[field] = dict(group[field].most_common(40))
        return groups


def perf_tool():
    # Ubuntu's /usr/bin/perf can be a wrapper for a kernel version not installed.
    for path in [Path("/usr/bin/perf"), *sorted(Path("/usr/lib/linux-tools").glob("*/perf"), reverse=True),
                 *sorted(Path("/usr/lib").glob("linux-tools-*/perf"), reverse=True)]:
        try:
            if not (path.is_file() and path.stat().st_uid == 0 and os.access(path, os.X_OK)):
                continue
            if sp.run([path, "--version"], stdin=sp.DEVNULL, stdout=sp.DEVNULL, stderr=sp.DEVNULL,
                      timeout=2).returncode == 0:
                return str(path)
        except (OSError, sp.TimeoutExpired):
            pass
    return None


class LeaderPerf:
    """Stream perf record into perf script. No perf.data or raw profile files."""
    def __init__(self, tid):
        self.samples = Samples(tid)
        self.children = []
        self.readers = []
        self.errors = set()
        self.status = "unavailable"
        self.report = dict(event="cpu-clock:u", clock="mono", frequency_hz=FREQUENCY,
                           max_bytes=MAX_BYTES, max_seconds=MAX_SECONDS, call_graph="dwarf,8192",
                           target="sample_main_tid_only", counts="samples, not CPU nanoseconds",
                           outside_tail="all other samples including unpaired intervals")

    def read_errors(self, stream):
        for line in stream:
            text = line.lower()
            if any(key in text for key in (b"not permitted", b"permission", b"paranoid", b"access to")):
                self.errors.add("perf_permission_denied")
            if b"dwarf" in text or b"unwind" in text:
                self.errors.add("dwarf_unwind_warning")
            if b"lost" in text:
                self.errors.add("perf_reported_loss")
            if b"not supported" in text or b"unknown option" in text or b"invalid" in text:
                self.errors.add("unsupported_perf_option_or_event")

    def consume(self, fn, stream):
        def read():
            try:
                with stream:
                    fn(stream)
            except Exception:
                self.errors.add("perf_stream_error")
        reader = threading.Thread(target=read, daemon=True)
        reader.start()
        self.readers.append(reader)

    def start(self, tool, seconds):
        if not tool:
            self.errors.add("perf_unavailable_or_missing_kernel_tools")
            return
        env = dict(PATH="/usr/bin:/bin", LC_ALL="C", HOME=str(Path.home()), DEBUGINFOD_URLS="",
                   PERF_CONFIG_NOSYSTEM="1", PERF_PAGER="cat")
        def pipe(args, stdin):
            child = sp.Popen(args, stdin=stdin, stdout=sp.PIPE, stderr=sp.PIPE, env=env)
            self.children.append(child)
            if stdin != sp.DEVNULL:
                stdin.close()
            self.consume(self.read_errors, child.stderr)
            return child.stdout
        duration = min(MAX_SECONDS, seconds+1)
        try:
            raw = pipe(["timeout", "--foreground", "-k", "2s", "-s", "INT", str(duration)+"s",
                        tool, "record", "-o", "-", "-B", "-N", "--no-inherit", "-t", str(self.samples.tid),
                        "-e", "cpu-clock:u", "--clockid", "mono", "-F", str(FREQUENCY),
                        "--call-graph", "dwarf,8192"], sp.DEVNULL)
            limited = pipe(["head", "-c", str(MAX_BYTES)], raw)
            decoded = pipe(["timeout", "--foreground", "-k", "1s", str(duration+6)+"s",
                            tool, "script", "-i", "-", "--ns", "--no-demangle", "--max-stack", "64",
                            "-F", "tid,time,ip,sym"], limited)
            self.consume(self.samples.read, decoded)
            self.status = "recording"
        except OSError:
            self.errors.add("perf_or_coreutils_could_not_start")
            self.stop()

    def stop(self):
        if not self.children:
            return
        record = self.children[0]
        if record.poll() is None:
            with contextlib.suppress(ProcessLookupError):
                record.send_signal(signal.SIGINT)
        for child in self.children:
            try:
                child.wait(4)
            except sp.TimeoutExpired:
                self.errors.add("perf_time_limit")
                child.kill()
                child.wait()
        for reader in self.readers:
            reader.join(1)
            if reader.is_alive():
                self.errors.add("perf_stream_error")
        codes = [p.returncode for p in self.children]
        self.report["exit_codes"] = codes
        self.children.clear()
        if 124 in codes:
            self.errors.add("perf_time_limit")
        if len(codes) != 3 or codes[0] not in (0, -signal.SIGINT, 130) or any(codes[1:]):
            self.errors.add("perf_failed_or_stream_capped")
        self.status = "finished"

    def finish(self, begin, end, windows):
        report = self.report
        report.update(ignored_other_tid=self.samples.ignored, unparsed_lines=self.samples.unparsed)
        if self.status == "finished" and "perf_stream_error" not in self.errors:
            groups = self.samples.summary(begin, end, windows)
            if sum(g["sample_count"] for g in groups.values()):
                report["groups"] = groups
                if not any(g["inclusive"] for g in groups.values()):
                    self.errors.add("no_resolved_symbols")
                self.status = "partial" if self.errors else "ok"
            else:
                self.errors.add("no_decoded_samples_in_interval")
                self.status = "unavailable"
        else:
            self.status = "unavailable"
        return dict(report, status=self.status, limitations=sorted(self.errors))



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


def snapshot(proc, readings):
    # /proc/PID/stat counts the entire group. /proc/PID/task/PID/stat is its leader.
    tick = os.sysconf("SC_CLK_TCK")
    read_start = time.monotonic_ns()
    leader = Path(f"/proc/{proc.pid}/task/{proc.pid}/stat").read_text().rsplit(")", 1)[1].split()
    consumed = int(leader[11]) + int(leader[12])
    readings.append((read_start, time.monotonic_ns(), consumed))
    main = consumed / tick
    cpu = proc.cpu_times()
    return (time.monotonic(), cpu.user + cpu.system, main, proc.memory_info().rss / 1048576,
            proc.io_counters().write_chars)


def cpu_pct(a, b, field):
    return round(100 * (b[field] - a[field]) / (b[0] - a[0]), 3)


def measure(win, proc, files, seconds, readings):
    win.start()
    bins = []
    wal = wal_state(files)
    first = prev = snapshot(proc, readings)
    rss = [first[3]]
    for i in range(1, seconds + 1):
        rectangles = win.until(first[0] + i)
        cur = snapshot(proc, readings)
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


def observe(child, home, gate, spec, cmd, perf):
    import psutil
    proc = psutil.Process(child.pid)
    win = Window(child.pid)
    try:
        time.sleep(spec["settle"])
        files = sorted(home.rglob("*-wal"))
        frozen = win.crop()
        before = wal_state(files)
        start = proc.io_counters().write_chars
        time.sleep(1)
        quiet_writes = proc.io_counters().write_chars - start
        quiet_wal = wal_state(files) != before if files else None
        baseline = win.crop()
        check(not gate.exists(), "Stress gate was already open")
        if spec["rate"]:
            gate.touch(exist_ok=False)
        time.sleep(spec["warmup"])
        initial = win.crop()
        files = sorted(home.rglob("*-wal"))
        tool = perf_tool()
        verify(child, cmd)
        readings = []
        try:
            perf.start(tool, spec["seconds"])
            first = time.monotonic_ns()
            result = measure(win, proc, files, spec["seconds"], readings)
            result["span_ns"] = (first, time.monotonic_ns())
            final = win.crop()
        finally:
            perf.stop()
        result["leader_reads"] = [(a-first, b-first, count-readings[0][2]) for a, b, count in readings]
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
            if (result["wal_changed_bins"] or 0) < math.ceil(0.5 * spec["seconds"]):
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
    app = Path(spec["app"])
    env["LD_LIBRARY_PATH"] = str(app.parent)
    env["LOOM_TIMING_ONLY"] = "1"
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
            perf = LeaderPerf(child.pid)
            result = observe(child, home, gate, spec, cmd, perf)
            verify(child, cmd)
            check(opened(), "Stress peer marker changed")
            result.update(pid=child.pid, peer=peer, stress_peer=True, offline_seeded=True, size=SIZE)
            begin, end = result.pop("span_ns")
            with log.open("rb") as stream_in:
                rows, total, malformed = markers(stream_in, begin, end)
            result["rows_clock"] = rows_clock(rows)
            result["startup_included_records"] = total
            timeline, windows = analyze(rows, malformed, result.pop("leader_reads"), os.sysconf("SC_CLK_TCK"))
            result["tail_cost"] = dict(timeline, span_ns=end-begin)
            result["perf"] = perf.finish(begin, end, windows)
            if not rows or not windows:
                result["warnings"].append("No complete publication/drain pairs for CPU bounds")
            if any(g["inconsistent_bounds"] for g in timeline["aggregates"].values()):
                result["warnings"].append("Inconsistent wall and CPU bounds")
            print("cpu (stages overlap)", result["rows_clock"], flush=True)
            print("Tail", timeline["group_counts"], timeline["aggregates"].get("all_paired"),
                  "perf", result["perf"]["status"], result["perf"]["limitations"], flush=True)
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
            rows = launcher.fixtures.history(args.count, hard=hard)
            launcher.fixtures.prepare(seed, rows)
            check(json.loads((seed / "stress.json").read_bytes())["rows"] == rows, "Seed mismatch")
            seeds[hard] = (seed, seed_digest(seed))
        seed, digest = seeds[hard]
        samples[rate] = []
        print(f"rate={rate} hard={hard} rows={args.count} seed={digest}", flush=True)
        for rnd in range(1, args.rounds + 1):
            for position, side in enumerate("ABBA", 1):
                name = f"rate{rate}-r{rnd}-{position}{side}"
                spec = dict(source=str(args.client.resolve()), app=str(apps[side]), seed=str(seed),
                            rate=rate, count=args.count, settle=args.settle, warmup=args.warmup, seconds=args.seconds)
                with tempfile.TemporaryDirectory(prefix="run-", dir=work) as path:
                    t0 = time.monotonic()
                    result = run_one(Path(path), spec)
                    elapsed = round(time.monotonic() - t0, 2)
                check(seed_digest(seed) == digest, "Shared fixture was modified")
                result.update(id=name, side=side, round=rnd, rate=rate, hard=hard, count=args.count,
                              seed_sha256=digest, warmup=args.warmup, settle=args.settle, run_seconds=elapsed)
                (out / (name + ".json")).write_text(json.dumps(result, indent=2) + "\n")
                samples[rate].append(result)
                print(name, elapsed, "s", {k: result[k] for k in (*METRICS, "timed_changed_px", "warnings")},
                      flush=True)
        summary = {k: summarize(v) for k, v in samples.items()}
        (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
        print(f"rate={rate} all blocks unflagged={summary[rate]['unflagged']}",
              summary[rate]["descriptive_medians_all_blocks"], flush=True)


def arguments():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("client", "before", "after", "out"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--rounds", type=int, default=3, help="complete ABBA blocks for each rate")
    parser.add_argument("--rates", nargs="+", type=int, choices=[0, 100], default=[0, 100])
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
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        one(json.loads(sys.argv[2]))
    else:
        with tempfile.TemporaryDirectory(prefix="stressprobe-") as workdir:
            run(args, Path(workdir))
