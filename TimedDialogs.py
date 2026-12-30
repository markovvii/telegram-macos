"""One disposable Windows x64 Release. Only the child's DXGI Present enter/leave events."""
import collections
import ctypes as c
import json
import math
import os
from pathlib import Path
import plistlib
import statistics
import struct
import sys
import tempfile
import uuid
import zipfile

import VerifyZip
import SignedOutChecks

U8, U16, U32, U64, P = c.c_uint8, c.c_uint16, c.c_uint32, c.c_uint64, c.c_void_p
GUID = U8 * 16
DXGI = uuid.UUID("ca11c036-0102-4a2d-a6ad-f03cfed5d3c9").bytes_le


# Win64 evntrace.h, evntprov.h, evntcons.h. No other providers or kernel flags.
class Properties(c.Structure):
    _fields_ = [
        ("bytes", U32), ("reserved", U8 * 36), ("clock", U32), ("flags", U32),
        ("bufferKB", U32), ("minimum", U32), ("maximum", U32), ("limitMB", U32),
        ("mode", U32), ("flush", U32), ("enableFlags", U32), ("age", U32),
        ("buffers", U32), ("free", U32), ("eventsLost", U32), ("written", U32),
        ("buffersLost", U32), ("realTimeLost", U32), ("thread", P),
        ("fileOffset", U32), ("nameOffset", U32),
        ("session", c.c_wchar * 1024), ("file", c.c_wchar * 1024),
    ]


class Filter(c.Structure):
    _fields_ = [("address", U64), ("size", U32), ("kind", U32)]


class Parameters(c.Structure):
    _fields_ = [
        ("version", U32), ("properties", U32), ("flags", U32), ("source", GUID),
        ("filters", c.POINTER(Filter)), ("count", U32),
    ]


class Record(c.Structure):
    _fields_ = [
        ("prefix", U32), ("flags", U16), ("properties", U16), ("tid", U32),
        ("pid", U32), ("qpc", U64), ("provider", GUID), ("event", U16),
        ("version", U8), ("other", U8 * 41), ("extendedCount", U16),
        ("size", U16), ("extended", P), ("data", P),
    ]


class LogFile(c.Structure):
    _fields_ = [
        ("file", c.c_wchar_p), ("logger", P), ("time", U64), ("buffers", U32),
        ("mode", U32), ("event", U8 * 88), ("header", U8 * 256), ("frequency", U64),
        ("start", U64), ("clock", U32), ("lost", U32), ("bufferCallback", P),
        ("size", U32), ("filled", U32), ("eventsLost", U32), ("callback", P),
        ("kernelTrace", U32), ("context", P),
    ]


def bind(dll, name, result, *args):
    f = getattr(dll, name)
    f.argtypes, f.restype = args, result
    return f


class Trace:
    def __init__(self, base):
        assert c.sizeof(P) == 8 and Properties.session.offset == 120
        assert Parameters.filters.offset == 32 and c.sizeof(Parameters) == 48
        assert Record.size.offset == 86 and Record.data.offset == 96
        assert LogFile.callback.offset == 424 and c.sizeof(LogFile) == 448
        etw = c.WinDLL("advapi32", use_last_error=True)
        kernel = c.WinDLL("kernel32", use_last_error=True)
        self.start = bind(etw, "StartTraceW", U32, P, c.c_wchar_p, P)
        self.enable = bind(etw, "EnableTraceEx2", U32, U64, P, U32, U8, U64, U64, U32, P)
        self.control = bind(etw, "ControlTraceW", U32, U64, c.c_wchar_p, P, U32)
        self.open = bind(etw, "OpenTraceW", U64, P)
        self.process = bind(etw, "ProcessTrace", U32, P, U32, P, P)
        self.close = bind(etw, "CloseTrace", U32, U64)
        self.counter = bind(kernel, "QueryPerformanceCounter", U32, P)
        fq = U64()
        if not bind(kernel, "QueryPerformanceFrequency", U32, P)(c.byref(fq)) or not fq.value:
            raise OSError
        self.scale = 1000 / fq.value
        self.stat = dict(qpcHz=fq.value, foreign=0, malformed=0, test=0, occluded=0,
                         otherResult=0, orphan=0, starts=0, stops=0, success=0)
        self.handle = U64()
        self.path = base / "own-dxgi.etl"
        self.live = False
        self.events = []
        self.props = Properties(bytes=c.sizeof(Properties), clock=1, flags=0x20000,
                                bufferKB=64, limitMB=2, mode=0x10000001,
                                nameOffset=Properties.session.offset,
                                fileOffset=Properties.file.offset, file=str(self.path))
        self.name = "QaDxgi" + uuid.uuid4().hex

    def now(self):
        stamp = U64()
        if not self.counter(c.byref(stamp)):
            raise OSError
        return stamp.value

    def prepare(self):
        self.stat["start"] = self.start(c.byref(self.handle), self.name, c.byref(self.props))
        self.live = self.stat["start"] == 0

    def attach(self, proc):
        if not self.live or proc.poll() is not None:
            return
        self.pid = proc.pid
        owner = U32(self.pid)
        # EVENT_FILTER_EVENT_ID (include, reserved, count, ids). Require both filters.
        ids = (U16 * 4)(1, 2, 42, 43)
        filters = (Filter * 2)(Filter(c.addressof(owner), 4, 0x80000004),
                               Filter(c.addressof(ids), c.sizeof(ids), 0x80000200))
        params = Parameters(version=2, filters=filters, count=2)
        provider = GUID.from_buffer_copy(DXGI)
        self.stat["enable"] = self.enable(self.handle, c.byref(provider), 1, 5,
                                           0x8000000000000002, 0, 3000, c.byref(params))
        self.stat["enabledAt"] = self.ms(self.now())

    def ms(self, t):
        return round((t - self.zero) * self.scale, 4)

    def stop(self):
        if self.live:
            self.stat["endAt"] = self.ms(self.now())
            status = self.control(self.handle, None, c.byref(self.props), 1)
            self.stat.update(stop=status, lost=self.props.eventsLost, lostBuffers=self.props.buffersLost)
            self.live = status not in (0, 4201)

    def event(self, pointer):
        try:
            r = pointer.contents
            if bytes(r.provider) != DXGI:
                return
            if r.pid != self.pid:
                self.stat["foreign"] += 1
                return
            if (r.version or r.event not in (42, 43) or not r.data or r.flags & 0x20
                    or r.size < (16 if r.event == 42 else 4) or len(self.events) >= 30000):
                self.stat["malformed"] += 1
                return
            if r.event == 42:
                swap, flags = struct.unpack("<QI", c.string_at(r.data, 12))
                self.events.append((r.qpc, r.tid, swap, flags))
            else:
                self.events.append((r.qpc, r.tid, None, U32.from_address(r.data).value))
        except Exception:
            self.stat["malformed"] += 1

    def read(self):
        if self.stat.get("stop") != 0 or self.stat.get("enable") != 0:
            return
        callback = c.WINFUNCTYPE(None, c.POINTER(Record))(self.event)
        # PROCESS_TRACE_MODE_EVENT_RECORD | PROCESS_TRACE_MODE_RAW_TIMESTAMP.
        log = LogFile(file=str(self.path), mode=0x10001000, callback=c.cast(callback, P))
        reader = U64(self.open(c.byref(log)))
        if reader.value == 0xffffffffffffffff:
            self.stat["openError"] = c.get_last_error()
            return
        try:
            self.stat["parse"] = self.process(c.byref(reader), 1, None, None)
            self.stat.update(etwHz=log.frequency, etwClock=log.clock, readLost=log.lost)
        finally:
            self.stat["close"] = self.close(reader)

    def pairs(self):
        pending, chains = {}, collections.defaultdict(list)
        s = self.stat
        for t, thread, swap, value in sorted(self.events, key=lambda e: e[0]):
            if swap is not None:
                s["starts"] += 1
                if thread in pending:
                    s["orphan"] += 1
                pending[thread] = (t, swap, value)
                continue
            s["stops"] += 1
            if thread not in pending:
                s["orphan"] += 1
                continue
            start, key, flags = pending.pop(thread)
            if flags & 1:
                s["test"] += 1
            elif value == 0x087a0001:
                s["occluded"] += 1
            elif value:
                s["otherResult"] += 1
            elif not key or start < self.zero or self.ms(t) > s["endAt"] + 1:
                s["malformed"] += 1
            else:
                s["success"] += 1
                chains[key].append([self.ms(start), self.ms(t)])
        s["orphan"] += len(pending)
        return sorted((sorted(rows) for rows in chains.values()), key=len, reverse=True)


def distribution(series):
    a = sorted(series)
    if not a:
        return {"n": 0}
    return dict(n=len(a), median=round(statistics.median(a), 4),
                p95=round(a[math.ceil(.95 * len(a)) - 1], 4), maximum=round(a[-1], 4),
                over50=sum(v > 50 for v in a), over100=sum(v > 100 for v in a))


def describe(points, periods):
    report = {}
    for key, (start, end) in periods.items():
        rows = [p for p in points if start <= p[0] <= end]
        report[key] = dict(start=start, end=end, count=len(rows),
                           enterGaps=distribution([b[0]-a[0] for a, b in zip(rows, rows[1:])]),
                           inPresent=distribution([b-a for a, b in rows]),
                           firstEnterAfter=round(rows[0][0]-start, 4) if rows else -1)
    return report


def measure(exe, base, env):
    trace = Trace(base)
    ui, spans = {}, {}
    trace.prepare()
    try:
        SignedOutChecks.run(exe, base, env, trace, ui, spans)
    finally:
        trace.stop()
    try:
        trace.read()
        chains = trace.pairs()
    finally:
        trace.path.unlink(missing_ok=True)
    s = trace.stat
    good = (s.get("parse") == 0 and s["etwHz"] == s["qpcHz"] and s["etwClock"] == 1
            and not any(s[k] for k in ("foreign", "malformed", "orphan", "lost", "lostBuffers", "readLost"))
            and s["success"] >= 2)
    s["completePairs"] = int(good)
    s["enabledByWindow"] = int(s.get("enable") == 0 and s["enabledAt"] <= ui.get("window", {}).get("first", -1))
    s["qpcTickUs"] = round(trace.scale * 1000, 6)
    phases = [describe(points, spans) for points in chains]
    for event in ("open", "return"):
        s[event + "WithPresent"] = sum(
            any(group.get(event + str(i), {}).get("count", 0) > 0 for group in phases)
            for i in range(1, 4)
        )
    return dict(ui=ui, etw=s, periods=spans, chains=[
        dict(enterReturnMs=points, phases=group) for points, group in zip(chains, phases)
    ])


def numeric(value):
    if isinstance(value, dict):
        return {key: numeric(item) for key, item in value.items()}
    if isinstance(value, list):
        return [numeric(item) for item in value]
    if isinstance(value, bool):
        return int(value)
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError("Non-numeric result")
    return value


def main():
    if (sys.platform != "win32" or os.getenv("RUNNER_OS") != "Windows" or not __debug__
            or os.getenv("RUNNER_ENVIRONMENT") != "github-hosted"
            or os.getenv("GITHUB_REPOSITORY") != "markovvii/telegram-macos"):
        raise RuntimeError("Requires the disposable Windows runner")
    temp = Path(os.environ["RUNNER_TEMP"]).resolve()
    origin = temp / "native"
    out = temp / "shown"
    out.mkdir()
    original = VerifyZip.validate_inputs(origin)
    assert original[0].split()[0] == "9863f2b5c3c980ffb98717c6343f6c48c4d7550e6187b061740551e56b56f5c2"
    source = origin / (VerifyZip.NAME + ".zip")
    hashes = VerifyZip.catalog(source)
    system = Path(os.environ["SystemRoot"])
    env = {k: v for k, v in os.environ.items() if k.upper() in {
        "USERPROFILE", "APPDATA", "LOCALAPPDATA", "HOMEPATH", "HOMEDRIVE", "SYSTEMDRIVE",
        "PROGRAMFILES", "WINDIR", "SYSTEMROOT", "PROGRAMDATA", "TEMP", "TMP", "OS",
        "NUMBER_OF_PROCESSORS", "COMSPEC", "USERNAME", "USERDOMAIN", "COMPUTERNAME",
        "PUBLIC", "PROCESSOR_ARCHITECTURE", "PROCESSOR_IDENTIFIER", "ALLUSERSPROFILE",
        "COMMONPROGRAMFILES",
    }}
    env["PATH"] = str(system / "System32") + ";" + str(system)
    with tempfile.TemporaryDirectory(dir=temp) as name:
        base = Path(name)
        with zipfile.ZipFile(source) as bundle:
            bundle.extractall(base)
        app = base / VerifyZip.NAME
        exe = app / "Telegram.exe"
        assert all(VerifyZip.digest(app / f) == h for f, h in hashes.items())
        assert VerifyZip.digest(exe) == "53626e936c26eb89575b4f68ffb0ba608c84407ecb96da386b93ecfa78c4b966"
        with (app / "Info.plist").open("rb") as f:
            assert "DataFolder" not in plistlib.load(f)
        report = numeric(measure(exe, base, env))
        assert all(VerifyZip.digest(app / f) == h for f, h in hashes.items())
    (out / "timing.json").write_text(json.dumps(report, allow_nan=False, separators=(",", ":")))
    ui, s = report["ui"], report["etw"]
    print(ui.get("authReady", 0), ui.get("opened", 0), ui.get("returned", 0),
          ui.get("closed", 0), s.get("enable", -1), s["success"], s["completePairs"])
    assert ui.get("passed") and s["completePairs"]
    assert s["openWithPresent"] == s["returnWithPresent"] == 3


if __name__ == "__main__":
    main()
