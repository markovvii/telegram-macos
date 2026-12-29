#!/usr/bin/env python3
"""Temporary Linux x86_64 sample-chat timing for Loom 201099181.

python3 -B EngineProbe.py patch app/packages/Loom | git -C app/packages/Loom apply -
python3 -Bu EngineProbe.py run CLIENT_32174598 STOCK/Telegram PROBE/Telegram OUT --rounds 1 --hard --rates 100
python3 -B EngineProbe.py report OUT

Run the middle command under VisibleMount.py's network namespace. The two Telegram
files must be identical. Only the second window library contains this probe.
Keep VisibleMount.py next to this file. The patch command reads git objects only.
"""
import difflib
import hashlib
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
PIN = "201099181a845c2ea828f7e6393e845cb884360c"
STAGES = ("step", "rowData", "rowCallback", "prepareRow", "perform", "arrange", "sync", "draw")
KINDS = ("none", "mark", "clear", "list", "read", "render", "place", "send", "media")

# A single thread-local ledger is shared by the runtime and bridge. Every nested
# scope adds only its own time to covered, so even nested calls of the same kind
# are counted once. No timing syscalls outside targeted history requests.
RUNTIME = r'''
#[doc(hidden)]
pub mod history_probe {
    use std::cell::{Cell, RefCell};
    pub const STEP: usize = 0;
    pub const ROW: usize = 1;
    pub const CALLBACK: usize = 2;
    pub const PREPARE: usize = 3;
    pub const PERFORM: usize = 4;
    pub const ARRANGE: usize = 5;
    pub const SYNC: usize = 6;
    pub const DRAW: usize = 7;

    #[derive(Default)]
    pub struct Totals {
        pub stages: [[u64; 3]; 8],
        pub bytes: usize,
        pub covered: u64,
        depth: u32,
    }
    thread_local! {
        static CLOCK: Cell<Option<fn() -> u64>> = const { Cell::new(None) };
        static DATA: RefCell<Totals> = RefCell::new(Totals::default());
    }
    pub fn begin(clock: fn() -> u64) -> bool {
        if CLOCK.get().is_some() { return false; }
        CLOCK.set(Some(clock));
        true
    }
    pub fn end() -> Totals {
        CLOCK.set(None);
        DATA.with(|cell| cell.take())
    }
    pub fn in_row() -> bool {
        CLOCK.get().is_some() && DATA.with(|cell| cell.borrow().depth != 0)
    }
    pub fn bytes(n: usize) {
        DATA.with(|cell| cell.borrow_mut().bytes += n);
    }
    pub struct Span {
        which: usize,
        start: u64,
        below: u64,
        clock: fn() -> u64,
    }
    #[inline]
    pub fn enter(which: usize) -> Option<Span> {
        let clock = CLOCK.get()?;
        let below = DATA.with(|cell| {
            let mut data = cell.borrow_mut();
            if which == ROW { data.depth += 1; }
            data.covered
        });
        Some(Span { which, start: clock(), below, clock })
    }
    impl Drop for Span {
        fn drop(&mut self) {
            let elapsed = (self.clock)().saturating_sub(self.start);
            DATA.with(|cell| {
                let mut data = cell.borrow_mut();
                if self.which == ROW { data.depth -= 1; }
                let own = elapsed.saturating_sub(data.covered - self.below);
                data.covered += own;
                let row = &mut data.stages[self.which];
                row[0] += 1;
                row[1] += elapsed;
                row[2] += own;
            });
        }
    }
}
'''

BRIDGE = r'''
mod history_probe {
    use loom_runtime::{history_probe as meter, model::Value, session::{Input, Session}};
    use std::{cell::{Cell, RefCell}, fmt::Write as _, io::Write as _};

    use rustix::time::{ClockId, clock_gettime};
    fn nanos(id: ClockId) -> u64 {
        let t = clock_gettime(id);
        t.tv_sec as u64 * 1_000_000_000 + t.tv_nsec as u64
    }
    fn cpu() -> u64 { nanos(ClockId::ThreadCPUTime) }
    fn wall() -> u64 { nanos(ClockId::Monotonic) }
    const MARK: u8 = 1;
    const CLEAR: u8 = 2;
    const LIST: u8 = 3;
    const READ: u8 = 4;
    const RENDER: u8 = 5;
    const PLACE: u8 = 6;
    const SEND: u8 = 7;
    const MEDIA: u8 = 8;
    const LIMIT: u32 = 32768;
    #[derive(Clone, Copy)]
    struct Last { id: u64, revision: u64, kind: u8, at: u64, read: bool }
    thread_local! {
        static ENABLED: bool = rustix::thread::gettid().as_raw_nonzero().get() as u32 == std::process::id()
            && std::env::var("LOOM_TIMING_ONLY").as_deref() == Ok("1")
            && std::env::var("TG_OFFLINE_SEED_STRESS_PEER").as_deref() == Ok("8597704992")
            && std::env::var_os("TG_OFFLINE_SEED_STRESS").is_some()
            && std::env::var_os("TG_ISOLATED_PROFILE").is_some();
        static LAST: Cell<Option<Last>> = const { Cell::new(None) };
        static SEQ: Cell<u32> = const { Cell::new(0) };
        static LINE: RefCell<String> = RefCell::new(String::with_capacity(400));
    }
    fn history_slot(s: &Session<'_>) -> Option<usize> {
        let mut rows = None;
        let mut flags = 0u8;
        let v = s.values();
        for (i, slot) in s.document().slots.iter().enumerate() {
            match v.string(slot.name).ok()? {
                "rows" => rows = Some(i),
                "chromeHover" => flags |= 1,
                "focusKeyframes" => flags |= 2,
                "flights" => flags |= 4,
                "senderLoading" => flags |= 8,
                _ => {}
            }
        }
        rows.filter(|_| flags.count_ones() >= 2)
    }

    fn field<'a>(fields: &[(&str, Input<'a>)], key: &str) -> Option<Input<'a>> {
        fields.iter().find(|f| f.0 == key).map(|f| f.1)
    }
    // Verify a pure signal clear against the indexed old row. Generic updates,
    // moves, missing indices and partial patches must never be labelled clear.
    fn clears(s: &Session<'_>, rows: usize, op: Input<'_>) -> Option<bool> {
        let Input::List([Input::Int(1), Input::Int(key), Input::Record(f), Input::Int(index)]) = op else { return None };
        if f.len() != 5 || !matches!(field(f, "ins"), Some(Input::Int(0)))
            || !matches!(field(f, "upd"), Some(Input::Null)) { return None; }
        let Input::Int(k) = field(f, "k")? else { return None };
        let Input::Int(rev) = field(f, "r")? else { return None };
        let h = match field(f, "h")? {
            Input::Int(i) => i as f64, Input::Double(n) => n, _ => return None,
        };
        let v = s.values();
        let Value::List(items) = *s.state().get(rows)? else { return None };
        let Value::Record(r) = *v.list(items).ok()?.get(usize::try_from(*index).ok()?)? else { return None };
        let (names, data) = v.record(r).ok()?;
        let old = |name: &str| names.iter().position(|&n| v.string(n).ok() == Some(name)).map(|n| data[n]);
        Some(names.len() == 5 && k == *key && old("k") == Some(Value::Int(k))
            && old("r") == Some(Value::Int(rev)) && v.double(old("h")?) == Some(h)
            && (matches!(old("ins"), Some(Value::Int(n)) if n != 0) || old("upd") == Some(Value::Bool(true))))
    }
    fn marks(op: Input<'_>) -> bool {
        let Input::List([Input::Int(0 | 1), _, Input::Record(f), ..]) = op else { return false };
        matches!(field(f, "ins"), Some(Input::Int(n)) if n != 0) || matches!(field(f, "upd"), Some(Input::Bool(true)))
    }
    pub struct Request {
        id: u64, kind: u8, source: u8, count: usize, start: u64, before: u64,
        pub after: u64, pub read_bytes: usize,
    }
    pub fn begin(id: u64, s: &Session<'_>, request: &[Input<'_>]) -> Option<Request> {
        if !ENABLED.with(|v| *v) || SEQ.get() > LIMIT { return None; }
        if !matches!(request.first(), Some(Input::Text("send" | "read" | "render" | "place" | "mediaChanged"))) {
            return None;
        }
        let rows = history_slot(s)?;
        let (kind, count) = match request {
            [Input::Text("send"), _, Input::List([Input::Int(7), Input::Int(slot), Input::Null, _, Input::List(ops), ..]), ..]
                if *slot == rows as i64 => {
                    let kind = if !ops.is_empty() && ops.iter().all(|&op| clears(s, rows, op) == Some(true)) {
                        CLEAR
                    } else if ops.iter().any(|&op| marks(op)) { MARK } else { LIST };
                    (kind, ops.len())
                }
            [Input::Text("read"), Input::Int(slot)] if *slot == rows as i64 => (READ, 0),
            [Input::Text("render"), ..] => (RENDER, 0),
            [Input::Text("place"), ..] => (PLACE, 0),
            [Input::Text("send"), ..] => (SEND, 0),
            [Input::Text("mediaChanged"), ..] => (MEDIA, 0),
            _ => return None,
        };
        if !meter::begin(cpu) { return None; }
        let before = s.revision();
        let mut source = 0;
        // A follow-up is an association, not a causal attribution. Require the
        // same page, same revision and the normal publishList read before render.
        if let Some(mut last) = LAST.take()
            && last.id == id && last.revision == before && wall().saturating_sub(last.at) <= 100_000_000
        {
            if kind == READ {
                source = last.kind;
                last.read = true;
                LAST.set(Some(last));
            } else if last.read && matches!(kind, RENDER | PLACE) {
                source = last.kind;
            }
        }
        Some(Request { id, kind, source, count, start: cpu(), before, after: before, read_bytes: 0 })
    }
    impl Drop for Request {
        fn drop(&mut self) {
            let elapsed = cpu().saturating_sub(self.start);
            let data = meter::end();
            let stamp = wall();
            if self.kind <= LIST && self.after != self.before {
                LAST.set(Some(Last { id: self.id, revision: self.after, kind: self.kind, at: stamp, read: false }));
            }
            let seq = SEQ.get() + 1;
            SEQ.set(seq);
            if seq > LIMIT {
                let _ = std::io::stderr().lock().write_all(b"\n[engine-clock-limit]\n");
                return;
            }
            LINE.with(|cell| {
                let mut out = cell.borrow_mut();
                out.clear();
                let _ = write!(out, "\n[engine-clock] {} {} {} {} {} {} {} {}",
                    seq, stamp, self.kind, self.source, self.count, self.read_bytes, data.bytes, elapsed);
                for [n, sum, own] in data.stages { let _ = write!(out, " {n} {sum} {own}"); }
                out.push('\n');
                let _ = std::io::stderr().lock().write_all(out.as_bytes());
            });
        }
    }
}
'''


def sources(repo):
    """Yield the exact original and modified Rust sources without using the working tree."""
    env = dict(os.environ, GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0")

    def show(path):
        return subprocess.check_output(["git", "-C", repo, "show", f"{PIN}:{path}"], env=env).decode()

    def edit(path, replacements):
        old = new = show(path)
        for needle, repl in replacements:
            if new.count(needle) != 1:
                raise ValueError(f"{path}: expected a single anchor {needle[:60]!r}")
            new = new.replace(needle, repl)
        return path, old, new

    # The window build already pins rustix. Use it for time and thread IDs in this diagnostic build.
    yield edit("rust/bridge/Cargo.toml", [("[dependencies]\n", '[dependencies]\nrustix = { version = "=1.1.6", features = ["time", "thread"] }\n')])
    lock = "Devkit/gpui/Cargo.lock"
    old = show(lock)
    offset = old.index('\n]\n', old.index('name = "loom-bridge"'))
    assert old.count('name = "rustix"\nversion = "1.1.6"') == 1
    yield lock, old, old[:offset] + '\n "rustix",' + old[offset:]

    for crate, module in [("runtime", RUNTIME), ("bridge", BRIDGE)]:
        path = f"rust/{crate}/src/lib.rs"
        old = show(path)
        yield path, old, old + module

    state = "rust/bridge/src/page/state.rs"
    step = "s.step_at(now, events, hosted, tracing, (positions.is_some() || record.is_some()) && current)?"
    read_end = """                            *session.state().get(integer::<usize>(index)?)?,
                            0,
                        )?;
                    }
"""
    yield edit(state, [
        ("let mut drop_result = None;",
         "let mut history_sample = crate::history_probe::begin(id, session, request);\n            let mut drop_result = None;"),
        (read_end, read_end + "                    if let Some(t) = &mut history_sample { t.read_bytes = out.0.len(); }\n"),
        ("let edits = " + step + ";", """let edits = {
                                use loom_runtime::history_probe as meter;
                                let _timer = meter::enter(meter::STEP);
                                """ + step + """
                            };"""),
        ("let session = live.page.snapshot().ok()?.session;\n            if profile {",
         """let session = live.page.snapshot().ok()?.session;
            if let Some(t) = &mut history_sample { t.after = session.revision(); }
            if profile {"""),
    ])
    yield edit("rust/bridge/src/page/library.rs", [
        ("return self.ask(FUNCTION, |w| w.string(name), args, call);",
         """use loom_runtime::history_probe as meter;
            let _row = if matches!(name, "app.rowData" | "rowData") { meter::enter(meter::ROW) } else { None };
            return self.ask(FUNCTION, |w| w.string(name), args, call);"""),
        ("if asker.ask_with(super::host::ROW_PREPARE,",
         """use loom_runtime::history_probe as meter;
        let _prepare = meter::enter(meter::PREPARE);
        if asker.ask_with(super::host::ROW_PREPARE,"""),
    ])
    yield edit("rust/bridge/src/page/host.rs", [
        ("""let mut guard = FastGuard { request, into: None, active: true };
        (self.call)(self.host, kind, id, len);""",
         """let mut guard = FastGuard { request, into: None, active: true };
        use loom_runtime::history_probe as meter;
        let row_callback = kind == FUNCTION && meter::in_row();
        let callback = if row_callback { meter::enter(meter::CALLBACK) } else { None };
        (self.call)(self.host, kind, id, len);
        drop(callback);"""),
        ("let out = slot.reply().and_then(parse);",
         """let answer = slot.reply();
        if row_callback { meter::bytes(answer.map_or(0, |b| b.len())); }
        let out = answer.and_then(parse);"""),
    ])
    yield edit("rust/runtime/src/page.rs", [
        ("self.layout.draws_frame = self.framed_at != Some(surface.now);",
         """let _perform = crate::history_probe::enter(crate::history_probe::PERFORM);
        self.layout.draws_frame = self.framed_at != Some(surface.now);"""),
        ("fn draw(&mut self, surface: Surface) -> Result<()> {",
         """fn draw(&mut self, surface: Surface) -> Result<()> {
        let _draw = crate::history_probe::enter(crate::history_probe::DRAW);"""),
    ])
    yield edit("rust/runtime/src/session/appearance.rs", [
        ("self.project(|session| {\n            layout.show(session, host, proposal)?;",
         """let _arrange = crate::history_probe::enter(crate::history_probe::ARRANGE);
        self.project(|session| {
            layout.show(session, host, proposal)?;"""),
    ])
    yield edit("rust/runtime/src/layout/page.rs", [
        ("fn sync_with_bounds(&mut self, session: &Session<'_>, bounds: bool) -> Result<()> {",
         """fn sync_with_bounds(&mut self, session: &Session<'_>, bounds: bool) -> Result<()> {
        let _sync = crate::history_probe::enter(crate::history_probe::SYNC);"""),
    ])


def patch(repo):
    changes = []
    for path, old, new in sources(repo):
        changes.extend(difflib.unified_diff(old.splitlines(True), new.splitlines(True),
                                            fromfile="a/" + path, tofile="b/" + path))
    sys.stdout.writelines(changes)


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def summarize(events):
    times = sorted(row[7] for row in events)
    phases = {}
    own = sum(times)
    for i, stage in enumerate(STAGES):
        j = 8 + 3 * i
        count, total, single = (sum(row[k] for row in events) for k in range(j, j + 3))
        own -= single
        if count:
            phases[stage] = dict(calls=count, inclusive_ms=round(total / 1e6, 4), own_ms=round(single / 1e6, 4))
    require(own >= 0, "Negative unassigned time in engine counters")
    return dict(calls=len(events), ops=sum(r[4] for r in events), read_bytes=sum(r[5] for r in events),
                row_reply_bytes=sum(r[6] for r in events), cpu_ms=round(sum(times) / 1e6, 4),
                p95_us=round(times[(95 * len(times) - 1) // 100] / 1000, 3) if times else None,
                request_own_ms=round(own / 1e6, 4), stages=phases)


def analyze(log, span, expected, rate):
    """Keep only integer counters. Never copy the app log or individual payloads."""
    lo, hi = span
    seq = last_ns = 0
    groups = {"all": []}
    with log.open("rb") as stream:
        for line in stream:
            if line.startswith(b"[engine-clock-limit]"):
                raise RuntimeError("Engine record budget exceeded. Reduce --seconds or --warmup")
            if not line.startswith(b"[engine-clock] "):
                continue
            fields = line.split()[1:]
            require(len(fields) == 8 + 3 * len(STAGES) and all(f.isdigit() for f in fields),
                    "Malformed engine timing record")
            row = tuple(map(int, fields))
            n, timestamp, kind, source = row[:4]
            require(n == seq + 1 and timestamp >= last_ns and 0 < kind < len(KINDS) and source <= 3,
                    "Missing or out-of-order engine timing record")
            seq, last_ns = n, timestamp
            if not lo <= timestamp < hi:
                continue
            require(sum(row[10::3]) <= row[7], "Overlapping exclusive timers")
            groups["all"].append(row)
            groups.setdefault(KINDS[kind], []).append(row)
            if source:
                groups.setdefault(KINDS[kind] + "_after_" + KINDS[source], []).append(row)
    require(bool(seq) == expected, "No history counters in probe, or probe present in stock")
    if not expected:
        return None
    totals = {name: summarize(group) for name, group in groups.items()}
    if rate:
        stages = totals["all"]["stages"]
        counts = {name: v["calls"] for name, v in totals.items()}
        require(totals["all"]["cpu_ms"] > 0 and any(k in totals for k in ("mark", "clear", "list")),
                f"No timed history list calls at nonzero rate, counts={counts}")
        require("read" in totals and ("render" in totals or "place" in totals) and "step" in stages,
                f"Missing history read, step or placement, counts={counts}")
        require("rowData" in stages and "rowCallback" in stages,
                f"No timed host rowData callback, counts={counts}, stages={sorted(stages)}")
    return totals


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def worker(mount, spec):
    # VisibleMount's one() removes the timing bounds from its JSON. Retain them
    # in memory, then read the log once the child has exited and flushed stderr.
    observe = mount.observe
    spans = []

    def timed(*args):
        result = observe(*args)
        spans.append(result["span_ns"])
        return result

    mount.observe = timed
    mount.one(spec)
    require(len(spans) == 1, "Expected a single measurement window")
    cache = Path.home()
    result_path = cache / "sample.json"
    result = json.loads(result_path.read_text())
    require(not result.pop("startup_included_records", 0) and not result.pop("rows_clock", {}),
            "Expected the uninstrumented Swift release artifact")
    result["engine_clock"] = analyze(cache / "app.log", spans[0], spec["probe"], spec["rate"])
    if result["engine_clock"] is not None:
        total = result["engine_clock"]["all"]
        main_ms = 10 * result["seconds"] * result["main_cpu"]
        result["engine_main_measured_ms"] = round(main_ms, 2)
        result["engine_covered_pct"] = round(100 * total["cpu_ms"] / main_ms, 2) if main_ms else None
        require(total["cpu_ms"] <= main_ms + 100, "Engine CPU exceeds measured main thread CPU")
        print("History bridge CPU ms", total["cpu_ms"], "of main", round(main_ms, 2),
              "by command", {k: v["calls"] for k, v in result["engine_clock"].items()}, flush=True)
    result_path.write_text(json.dumps(result))


def run():
    import VisibleMount as mount
    os.umask(0o077)
    require(sys.platform == "linux" and os.getuid() != 0, "Use an unprivileged Linux runner")
    mount.offline()
    if sys.argv[1] == "--one":
        worker(mount, json.loads(sys.argv[2]))
        return
    del sys.argv[1]
    args = mount.arguments()
    a, b = args.before.resolve(strict=True), args.after.resolve(strict=True)
    require(a != b and digest(a) == digest(b), "Expected two copies of the same Telegram executable")
    require(digest(a.parent / "libloom_gpui.so") != digest(b.parent / "libloom_gpui.so"),
            "The two window libraries must differ")
    invoke = mount.run_one

    def sample(home, spec):
        return invoke(home, dict(spec, probe=Path(spec["app"]) == b))

    mount.SCRIPT = Path(__file__).resolve()
    mount.run_one = sample
    with tempfile.TemporaryDirectory(prefix="stressprobe-") as workdir:
        mount.run(args, Path(workdir))
    report(args.out)


def report(path):
    data = {}
    for file in sorted(path.glob("rate*-r*-[1-4][AB].json")):
        row = json.loads(file.read_text())
        key = (row["rate"], row["count"], row["hard"])
        data.setdefault(key, []).append(row)
    require(data, "No engine samples")
    for key, rows in data.items():
        require("".join(r["side"] for r in rows) == "ABBA" * (len(rows) // 4), "Incomplete ABBA block")
        require(len({r["seed_sha256"] for r in rows}) == 1, "Different fixtures within one series")
        print("rate, messages, hard", key, "warnings", [r["id"] for r in rows if r["warnings"]])
        for side in "AB":
            group = [r for r in rows if r["side"] == side]
            print(side, "median CPU %", {k: round(statistics.median(r[k] for r in group), 2)
                                         for k in ("main_cpu", "process_cpu")})
        probes = [r["engine_clock"] for r in rows if r["side"] == "B"]
        require(all(p is not None for p in probes), "No B timing data")
        for row in (r for r in rows if r["side"] == "B"):
            probe = row["engine_clock"]
            calls = lambda k: probe.get(k, {}).get("calls", 0)
            clears = calls("clear")
            follow = calls("place_after_clear") + calls("render_after_clear")
            print("Clear-shaped operations",row["id"], "mark",calls("mark"), "clear", clears,
                  "readAfter", calls("read_after_clear"), "placeOrRenderAfter", follow,
                  "share", round(follow/clears,3) if clears else None)
            for name in ("clear","place_after_clear","render_after_clear"):
                t = probe.get(name, {})
                n = calls(name)
                print(name,"per request ms",round(t.get("cpu_ms",0)/n,4) if n else None,
                      "perform", t.get("stages",{}).get("perform",{}).get("calls",0))
            if not clears or not follow or follow < .9*clears:
                print("Incomplete attribution. Timed follow-ups describe only matched requests.")
        print("Medians in CPU ms. Top-level commands are disjoint. Follow-ups are subsets.")
        for name in sorted(set().union(*probes)):
            entries = [p.get(name, {}) for p in probes]
            med = lambda field: round(statistics.median(v.get(field, 0) for v in entries), 3)
            phases = {stage: round(statistics.median(v.get("stages", {}).get(stage, {}).get("own_ms", 0)
                                                     for v in entries), 3) for stage in STAGES}
            phases["request"] = med("request_own_ms")
            print(name, "calls", med("calls"), "total", med("cpu_ms"), "own",
                  {k: v for k, v in sorted(phases.items(), key=lambda p: -p[1]) if v})


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "patch":
        patch(sys.argv[2])
    elif len(sys.argv) == 3 and sys.argv[1] == "report":
        report(Path(sys.argv[2]))
    elif sys.argv[1:2] in (["run"], ["--one"]):
        run()
    else:
        raise SystemExit(__doc__)
