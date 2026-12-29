#!/usr/bin/python3
"""Run from the root of each disposable ChatTrace.py build, as a normal user
inside unshare --net. The script starts a private Xvfb and session bus.

    LABEL=before /usr/bin/python3 -Bu ChatGesture.py /abs/Telegram /abs/result-a
    LABEL=after  /usr/bin/python3 -Bu ChatGesture.py /abs/Telegram /abs/result-b

The full TelegramHost runs in its built-in --shot mode. --scroll injects
pixel deltas through gpui, with rest detected by time. No physical touch-up
or momentum is synthesized. Only gesture.json survives the private homes.
"""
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
COUNT, PEER = 300, (2 << 32) + 7770400
GESTURES = (("up", 48), ("down", -24))
PULSES = 3
TOOLS = {  # tools/stress-chat at c74c7799
    "fixtures.py": "aeb5c31476682a5549c7ffcc9d545d96312269cf",
    "launcher.py": "5fc67f5c87cc7a4b5a64ef8354b2cc10a1337326",
    "content.json": "53892536222f1131a8bea318ab6ccdbad08a4086",
    "history.json": "0a32411d3550b8ed1404716de863f10a34fc5677",
}
ALLOWED = frozenset("""
    attached send.up send.down page.up page.down page.still history.swift
    history.changed model.begin model.end model.duplicate model.live model.idle
    track.begin track.end track.live track.idle other.begin other.end pause settled
""".split())
PHASES = ("model.begin", "track.begin", "model.end", "track.end")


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


def history(tree):
    rows = tree.get("history", []) if isinstance(tree, dict) else []
    require(len(rows) == 1, "expected exactly one visible history scroll view")
    require(rows[0].get("rust") is True, "history is not drawn by Rust")
    frame = rows[0]["frame"]
    require(len(frame) == 4 and all(math.isfinite(x) for x in frame), "invalid history geometry")
    x, y, w, h = frame
    left, top, right, bottom = max(0, x), max(0, y), min(WIDTH, x + w), min(HEIGHT, y + h)
    require(right - left >= 180 and bottom - top >= 180, "history has insufficient visible area")
    return [round(v, 2) for v in (left, top, right, bottom)]


def steps(point):
    # Startup is asynchronous. Let the run loop advance through multiple
    # frames after the offline account switches and rows are laid out.
    result = ["--wait", "0.125"] * 72
    if point:
        x, y = point
        for _, dy in GESTURES:
            result += ["--scroll", f"{x},{y},0,{dy}", "--wait", "0.03125"] * PULSES
            result += ["--wait", "0.5", "--wait", "0.0625"]
        result += ["--wait", "0.375"]  # expose late or duplicate ends
    return result


def markers(raw, run):
    seed = f"StressChat: seeded {COUNT} messages per history, rate 0".encode()
    switched = b"OfflineAccountSeed: switched to the offline account"
    prefix = raw.partition(b"[chat-gesture] send.")[0]
    run["seeded"] = seed in prefix
    run["offline"] = switched in prefix
    events = [m.decode("ascii") for m in re.findall(rb"\[chat-gesture\] ([a-z.]+)\r?\n", raw)]
    require(all(e in ALLOWED for e in events), "unknown trace marker")
    run["counts"] = dict(Counter(events))
    # These are fixed marker names only. Do not copy any original log lines.
    run["sequence"] = events[:128]
    return events


def analyze(events, label, run):
    def active(v):
        return v in PHASES or v in ("history.changed", "model.live", "track.live", "model.duplicate")

    require("attached" in events and "send.up" in events and events.index("attached") < events.index("send.up"),
            "history observer was not installed before input")
    require(not {"history.swift", "page.still", "model.duplicate", "other.begin", "other.end"}.intersection(events),
            "unexpected route, unmoved history or duplicate callback")
    require(not any(active(e) or e.startswith("page.") for e in events[:events.index("send.up")]),
            "activity before the first gesture")
    require(events.count("settled") == len(GESTURES), "missing rest checkpoints")
    run["gestures"] = []
    start = events.index("send.up")
    for direction, dy in GESTURES:
        end = events.index("settled", start)
        group = events[start:end]
        start = end + 1
        row = dict(direction=direction, dy=dy, pulses=PULSES, counts=dict(Counter(group)))
        run["gestures"].append(row)
        route = [e for e in group if e.startswith(("send.", "page.")) or e == "pause"]
        require(route == [f"send.{direction}", f"page.{direction}"] * PULSES + ["pause"],
                "each pixel input must move the Rust history in the requested direction")
        if label == "before":
            require(not any(active(e) for e in group), "baseline already delivers live scroll")
            continue
        require([e for e in group if e in PHASES] == list(PHASES),
                "expected one model and trackpad begin/end pair per gesture")
        begin, pause, finish = group.index("track.begin"), group.index("pause"), group.index("model.end")
        require(0 < group.index("model.begin") < begin < group.index(f"send.{direction}", 1)
                and begin < pause < finish, "incorrect gesture or rest boundary")
        moving = group[begin + 1:pause]
        require(moving.count("history.changed") >= PULSES and
                moving.count("history.changed") == group.count("history.changed"),
                "missing or late accepted history changes")
        require("model.live" in moving and "track.live" in moving
                and moving.index("model.live") < moving.index("track.live"),
                "no changed history position during trackpad tracking")
    require(not any(active(e) or e.startswith(("page.", "send.")) for e in events[start:]),
            "unexpected trailing callback")


def capture(launcher, exe, point, run):
    spec = argparse.Namespace(channel=False, count=COUNT, night=False, action="check")
    profile, home, peer, env = launcher.isolated(spec, 0)
    root = home / profile
    require(peer == PEER and home.resolve().is_relative_to(Path.home()) and not root.exists(),
            "expected a new stress profile")
    env.update(HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"),
               XDG_CACHE_HOME=str(home / ".cache"), XDG_DATA_HOME=str(home / ".local/share"),
               TG_CHAT_GESTURE="1", TG_RUST_UI_PAGES="1", TG_RUST_WHEEL="1", TG_RUST_UI="1",
               LD_LIBRARY_PATH=os.environ["CHAT_LIBS"])
    tree, image = home / "bounds.json", home / "shot.png"
    cmd = launcher.desktop_command(exe, home, profile, peer, False)
    require(cmd == [str(exe), "--root", str(root), "--sample", str(launcher.SEED),
                    "--open", "chat.screen", "--peer", str(PEER), "--day"], "wrong sample route")
    cmd += ["--size", f"{WIDTH}x{HEIGHT}", "--scale", "1", "--shot", str(image), "--tree", str(tree)]
    cmd += steps(point)
    run["opened"] = False
    with tempfile.TemporaryFile() as logs:
        child = sp.Popen(cmd, cwd=home, env=env, stdin=sp.DEVNULL, stdout=logs, stderr=sp.STDOUT)
        try:
            proc = isolated(child.pid)
            require(proc.stat().st_uid == os.getuid() and (proc / "exe").samefile(exe) and
                    (proc / "cmdline").read_bytes() == b"".join(os.fsencode(v) + b"\0" for v in cmd),
                    "unexpected sample process")
            deadline = time.monotonic() + 130
            while child.poll() is None:
                run["opened"] |= launcher.opened(root, peer)
                require(time.monotonic() < deadline, "sample capture timed out")
                time.sleep(.1)
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()
        run["opened"] |= launcher.opened(root, peer)
        run["exit"] = child.returncode
        logs.seek(0)
        raw = logs.read(16 * 1024 * 1024)
        require(not logs.read(1), "excessive diagnostic output")
        events = markers(raw, run)
    require(child.returncode == 0 and image.is_file() and tree.is_file(), "sample capture failed")
    with image.open("rb") as stream:
        header = stream.read(24)
    require(header[:8] == b"\x89PNG\r\n\x1a\n" and int.from_bytes(header[16:20], "big") == WIDTH and
            int.from_bytes(header[20:24], "big") == HEIGHT, "unexpected capture dimensions")
    require(run["seeded"] and run["offline"] and run["opened"], "offline stress peer not confirmed")
    require(tree.stat().st_size <= 4096, "expected sanitized history geometry")
    run["bounds"] = history(json.loads(tree.read_bytes()))
    if point:
        l, t, r, b = run["bounds"]
        require(l + 32 <= point[0] <= r - 32 and t + 32 <= point[1] <= b - 32,
                "gesture point left the visible history")
    else:
        require("attached" in events and set(events) <= {"attached", "model.idle", "track.idle"},
                "calibration was not an idle chat")
    return events


def worker(source, exe, label, report):
    require(Path.cwd() == Path.home() and Path.home().name.startswith("chat-gesture-") and
            os.environ.get("DISPLAY") and os.environ.get("DBUS_SESSION_BUS_ADDRESS"), "missing private desktop")
    os.environ["STRESS_CHAT_CACHE"] = str(Path.home())
    launcher = load_launcher(source)
    rows = launcher.fixtures.history(COUNT, only=("text",))
    launcher.fixtures.prepare(launcher.SEED, rows)
    recorded = json.loads((launcher.SEED / "stress.json").read_bytes())
    require(recorded["rows"] == rows, "unexpected seeded history")
    report["rows_sha256"] = hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()
    report["calibration"] = {}
    capture(launcher, exe, None, report["calibration"])
    l, t, r, b = report["calibration"]["bounds"]
    point = [round((l + r) / 2), round((t + b) / 2)]
    report.update(point=point, sample={})
    events = capture(launcher, exe, point, report["sample"])
    analyze(events, label, report["sample"])
    report["passed"] = True


def launch(args, source, exe, label):
    with tempfile.TemporaryDirectory(prefix="chat-gesture-", dir="/tmp") as work:
        base = Path(work)
        libs = [str(exe.parent)] + [s for s in os.getenv("LD_LIBRARY_PATH", "").split(":") if s.startswith("/")]
        env = dict(PATH="/usr/bin:/bin", LC_ALL="C.UTF-8", HOME=work, XDG_RUNTIME_DIR=work,
                   XDG_SESSION_TYPE="x11", XDG_CONFIG_HOME=work + "/config", TMPDIR=work,
                   XDG_DATA_HOME=work + "/data", XDG_CACHE_HOME=work + "/cache",
                   DBUS_SYSTEM_BUS_ADDRESS="unix:path=" + work + "/no-system-bus",
                   LABEL=label, CHAT_LIBS=":".join(dict.fromkeys(libs)))
        cmd = ["xvfb-run", "-a", "-s", "-screen 0 1280x900x24 -nolisten tcp",
               "dbus-run-session", "--", sys.executable, "-IBu", str(SCRIPT), "--worker", "--client",
               str(source), str(exe), str(args.out)]
        proc = sp.Popen(cmd, cwd=base, env=env, stdin=sp.DEVNULL, stdout=sp.DEVNULL, stderr=sp.DEVNULL,
                        start_new_session=True)
        try:
            status = proc.wait(timeout=350)
        finally:
            if proc.poll() is None:
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
        result = base / "summary.json"
        require(result.is_file(), "no isolated result, check Xvfb, xauth and dbus-run-session")
        report = json.loads(result.read_bytes())
        require(status == 0 or not report["passed"], "isolated runner failed on exit")
        return report


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("telegram", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--client", type=Path, default=Path.cwd())
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    label = os.getenv("LABEL")
    require(label in ("before", "after"), "set LABEL to before or after")
    require(sys.platform == "linux", "Linux only")
    isolated()
    os.umask(0o077)
    source, exe = args.client.resolve(strict=True), args.telegram.resolve(strict=True)
    require(exe.is_file() and os.access(exe, os.X_OK), "expected Telegram executable")
    if args.worker:
        require(Path.cwd() == Path.home() and Path.home().name.startswith("chat-gesture-"), "invalid worker")
        report = dict(label=label, passed=False, history_rows=COUNT, size=[WIDTH, HEIGHT], mode="gpui-capture")
        try:
            worker(source, exe, label, report)
        except Failure as error:
            report["error"] = str(error)
        except Exception as error:
            import traceback
            report["error"] = type(error).__name__
            report["locations"] = [[Path(t.filename).name, t.name, t.lineno] for t in traceback.extract_tb(error.__traceback__)[-6:]]
        with Path("summary.json").open("x") as f:
            json.dump(report, f)
        return int(not report["passed"])
    args.out.mkdir(parents=True, exist_ok=True)
    dest = args.out / "gesture.json"
    require(not dest.exists() and not dest.is_symlink(), "use a fresh result path")
    report = launch(args, source, exe, label)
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
