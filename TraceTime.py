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
PULSES = (48, -24)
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


def box(row, origin):
    frame = row.get("frame", [])
    require(len(origin) == 2 and len(frame) == 4 and
            all(type(n) in (float, int) and math.isfinite(n) for n in [*origin, *frame]), "invalid live geometry")
    x, y, w, h = frame
    require(w > 0 and h > 0, "empty live geometry")
    return (x + origin[0], y + origin[1], w, h)


def history(tree, counts=None):
    """Return only geometry, keeping transient row keys inside this process."""
    matches = []
    stats = dict(pages=len(tree["loom"]), history=0, scrolls=0, messages=0)
    for page in tree["loom"]:
        visible = [e for e in page["elements"] if e.get("visible") is True and not e.get("offscreen")]
        for root in visible:
            if root.get("id") != "history":
                continue
            stats["history"] += 1
            prefix = root["path"] + "."
            scrolls = [e for e in visible if e["kind"] == "scroll" and (e is root or e["path"].startswith(prefix))]
            stats["scrolls"] += len(scrolls)
            for scroll in scrolls:
                children = [e for e in visible if e["kind"] != "spacer"
                            and re.fullmatch(r"m[0-9]+", e.get("id", ""))
                            and e["path"].startswith(scroll["path"] + ".")]
                if not children:
                    continue
                origin = page["origin"]
                frames = [box(e, origin) for e in (root, scroll)]
                bounds = (max(0, *(r[0] for r in frames)), max(0, *(r[1] for r in frames)),
                          min(WIDTH, *(r[0] + r[2] for r in frames)), min(HEIGHT, *(r[1] + r[3] for r in frames)))
                l, t, r, b = bounds
                require(r - l >= 180 and b - t >= 180, "history has insufficient visible area")
                rows = {}
                for child in children:
                    x, y, w, h = box(child, origin)
                    if x < r and y < b and x + w > l and y + h > t:
                        require(child["id"] not in rows, "ambiguous message identity")
                        rows[child["id"]] = (x, y, w, h)
                stats["messages"] += len(rows)
                matches.append((bounds, rows))
    if counts is not None:
        counts.update(stats)
    require(len(matches) <= 1, "multiple visible history lists")
    return matches[0] if matches and len(matches[0][1]) >= 2 else None


def displacement(previous, current, dy, result):
    bounds, old = previous
    require(current[0] == bounds, "history viewport moved")
    new = current[1]
    common = old.keys() & new.keys()
    result.update(rows_before=len(old), rows_after=len(new), common_rows=len(common))
    require(len(common) >= 2, "insufficient common visible messages")
    shifts = [new[k][1] - old[k][1] for k in common]
    result.update(min_dy=min(shifts), max_dy=max(shifts))
    require(all(abs(old[k][i] - new[k][i]) <= 1 for k in common for i in (0, 2, 3)),
            "message layout changed during scroll")
    require(all(abs(delta - dy) <= 2 for delta in shifts), "unexpected message displacement")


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


class Session:
    def __init__(self, process, root, log):
        self.process, self.root, self.log = process, root, log
        self.deadline = time.monotonic() + 180
        self.tree_counts = {}

    def check(self, until):
        require(self.process.poll() is None, "Telegram exited during live checks")
        require(time.monotonic() < min(until, self.deadline), "live checks timed out")

    def event(self, command, value="", point=(0, 0)):
        step, result = self.root / "step", self.root / "result"
        until = time.monotonic() + 12
        self.check(until)
        require(not step.exists() and not result.exists(), "stale live-check response")
        tmp = self.root / "step.tmp"
        with tmp.open("x") as f:
            json.dump([command, str(value), *point], f)
        tmp.replace(step)
        while not result.exists():
            self.check(until)
            time.sleep(.01)
        require(not step.exists() and not result.is_symlink() and result.stat().st_size <= 64 * 1024 * 1024,
                "invalid live-check response")
        data = result.read_bytes()
        result.unlink()
        if command == "tree":
            require(bool(data), "missing tree response")
            return history(json.loads(data), self.tree_counts)
        require(not data, "unexpected scroll response")

    def settled(self, previous=None, entry=None):
        start = time.monotonic()
        seen = 0
        until = time.monotonic() + (35 if previous is None else 10)
        last, since, samples = None, 0, 0
        while time.monotonic() < until:
            current = self.event("tree")
            events, seeded = markers(self.log)
            if entry is not None and len(events) > seen:
                entry.setdefault("emissions_ms", []).append((round((time.monotonic()-start)*1000), len(events)))
                seen = len(events)
            ready = current is not None and seeded and "attached" in events
            if previous is not None:
                ready = ready and current != previous
            if not ready or last != (current, events):
                last, since, samples = (current, events), time.monotonic(), 0
            samples += 1
            if ready and samples >= 3 and time.monotonic() - since >= (3.25 if previous is not None else 1.65):
                return current, events
            time.sleep(.09)
        raise Failure("no stable visible message rows" if previous is None else "history did not move and settle")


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
    cmd += ["--size", f"{WIDTH}x{HEIGHT}", "--scale", "1", "--shot", str(home / "end.png"), "--live-checks"]
    with tempfile.TemporaryFile() as logs:
        child = sp.Popen(cmd, cwd=home, env=env, stdin=sp.DEVNULL, stdout=logs, stderr=sp.STDOUT)
        try:
            proc = isolated(child.pid)
            require(proc.stat().st_uid == os.getuid() and (proc / "exe").samefile(exe) and
                    (proc / "cmdline").read_bytes() == b"".join(os.fsencode(v) + b"\0" for v in cmd),
                    "unexpected sample process")
            run = Session(child, root, logs)
            report["last_tree"] = run.tree_counts
            while not launcher.opened(root, peer):
                run.check(run.deadline - 85)
                time.sleep(.05)
            report["opened"] = True
            previous, events = run.settled()
            report.update(offline_seeded=True, bounds=previous[0], initial_counts=dict(Counter(events)))
            require(events.count("attached") == 1 and set(events) <= {"attached", *IDLE},
                    "history observer absent or non-idle startup")
            l, t, r, b = previous[0]
            point = [round((l + r) / 2), round((t + b) / 2)]
            report.update(point=point, gestures=[])
            groups = []
            for dy in PULSES:
                entry = dict(requested_dy=dy)
                report["gestures"].append(entry)
                require(markers(logs)[0] == events, "activity before the next gesture")
                run.event("scroll", dy, point)
                current, observed = run.settled(previous, entry)
                require(observed[:len(events)] == events, "trace changed unexpectedly")
                raw = observed[len(events):]
                entry["rust_path_steps"] = raw.count("wheel.rust")
                entry["observer_source"] = [m for m in raw if m.startswith("path.")]
                group = [m for m in raw if m not in ("path.page", "path.host", "wheel.rust")]
                entry.update(sequence=group[:32], counts=dict(Counter(group)))
                displacement(previous, current, dy, entry)
                groups.append(group)
                previous, events = current, observed
            time.sleep(.55)
            require(run.event("tree") == previous and markers(logs)[0] == events, "late movement or duplicate transition")
            require(child.poll() is None and launcher.opened(root, peer), "stress chat disappeared")
            report["wheel_owner_verified"] = all(step["rust_path_steps"] for step in report["gestures"])
            report["balanced"] = [balanced(g) for g in groups]
            require(all(any(e in g for e in ("track.live", "track.idle")) for g in groups), "bridge did not report movement")
            if label == "after":
                require(all(report["balanced"]), "missing or disordered gesture boundaries")
            report["observed_route"] = "page" if report["wheel_owner_verified"] else "host" if all(g["observer_source"] == ["path.host"] for g in report["gestures"]) else "unknown"
            require(report["observed_route"] != "unknown", "unknown wheel owner")
        finally:
            # The stock live-check loop has 4000 waits. Stop it explicitly as tools/stress-chat/live.py does.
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
    launcher.fixtures.prepare(launcher.SEED, rows)
    require(json.loads((launcher.SEED / "stress.json").read_bytes())["rows"] == rows, "seed mismatch")
    report["rows_sha256"] = hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()
    require(report["rows_sha256"] == SEED_SHA, "unexpected history digest")
    exercise(launcher, exe, label, report)
    report["passed"] = True


def launch(source, exe, label):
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
        report = dict(label=label, passed=False, history_rows=COUNT, size=[WIDTH, HEIGHT], mode="live-checks",
                      engine="8f968c9d1", evidence="visible message displacement and model/bridge events",
                      rust_only_requested=True, wheel_owner_verified=False,
                      unavailable=["page.up/down", "history.changed", "history.swift", "CLI send/pause/settled"])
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
    report = launch(source, exe, label)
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
