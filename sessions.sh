#!/bin/bash
# Linux only. One build per invocation, inside a fresh unshare --net, Xvfb and session bus.
# bash optin.sh SOURCE BUNDLE/Telegram PROOF/BUILD /usr/bin/python3 -Bu "$PWD/navigation.py"
set -euo pipefail
test "$#" -ge 4
unset FW_LANE LANE_DIR WAYLAND_DISPLAY PYTHONPATH TG_RUST_UI_PAGES NO_AT_BRIDGE
export XDG_SESSION_TYPE=x11 LC_ALL=C.UTF-8 PYTHONDONTWRITEBYTECODE=1
exec /usr/bin/python3 -Bu - "$@" <<'PY'
import hashlib
import json
import os
from pathlib import Path
import re
import select
import signal
import subprocess as sp
import sys
import tempfile
import time

source, app, out = (Path(arg).resolve() for arg in sys.argv[1:4])
observer = sys.argv[4:]
tools = source / "tools/stress-chat"
cli = [sys.executable, "-B", str(tools / "stress-chat")]
if (not re.fullmatch(r":\d+(?:\.\d+)?", os.environ.get("DISPLAY", "")) or os.getuid() == 0
        or not os.environ.get("DBUS_SESSION_BUS_ADDRESS") or not sys.platform.startswith("linux")):
    sys.exit("Use an unprivileged Linux runner inside a private Xvfb and D-Bus session")
if not app.is_file() or app.name != "Telegram" or not (app.parent / "libloom_gpui.so").is_file():
    sys.exit("Expected the unpacked full Telegram bundle")
for name, blob in {
    "stress-chat": "33702a03d137dfeaa88e74f845c957adbaeb1566",
    "launcher.py": "05d0a99fc1a05b2528f3d04a6964413043c2c019",
    "fixtures.py": "897db251f832b75078cf2872ea37e706b92eb789",
    "history.json": "0a32411d3550b8ed1404716de863f10a34fc5677",
    "content.json": "53892536222f1131a8bea318ab6ccdbad08a4086",
}.items():
    if sp.check_output(["git", "hash-object", "--no-filters", tools / name], text=True).strip() != blob:
        sys.exit("Use tools/stress-chat from 7590bb54e8d20fdb1c1268d16f8985bc0016e9b8")

def offline(pid):
    proc = Path("/proc") / str(pid)
    interfaces = [s.split(":", 1)[0].strip() for s in (proc/"net/dev").read_text().splitlines()[2:]]
    if interfaces != ["lo"] or not (proc/"ns/net").samefile("/proc/self/ns/net"):
        sys.exit("Expected unshare --net before starting Xvfb, only loopback allowed")

offline("self")
os.umask(0o077)
out.mkdir(parents=True, exist_ok=True)
if any(out.iterdir()):
    sys.exit("Pass a separate, empty PROOF/BUILD per run")
count, peer = 282, (2 << 32) + 7770400
failed = []

def sha256(data):
    return hashlib.sha256(data).hexdigest()

def validate_seed(seed):
    payload = (seed / "stress.json").read_bytes()
    plan = json.loads(payload)
    rows = plan["rows"]
    if len(rows) != count or any(r["kind"] != "code" or "struct Orbit" not in r["text"] for r in rows):
        sys.exit("Unexpected synthetic history")
    # The generator enumerates media using Path.iterdir, so JSON key order may differ.
    stable = json.dumps(plan, sort_keys=True, separators=(",", ":")).encode()
    assets = {p.name: sha256(p.read_bytes()) for p in seed.iterdir()
              if p.is_file() and p.name not in ("stress.json", "stress-v2")}
    info = dict(raw_sha256=sha256(payload), canonical_sha256=sha256(stable),
                rows=count, rate=0, only="code", peer=peer, assets=assets)
    dest = out / "seed.json"
    if dest.exists() and json.loads(dest.read_text()) != info:
        sys.exit("Synthetic fixtures changed within a build")
    dest.write_text(json.dumps(info, indent=2, sort_keys=True))
    return info["canonical_sha256"]

def verify(pid, expected):
    offline(pid)
    proc = Path("/proc") / str(pid)
    args = (proc / "cmdline").read_bytes().split(b"\0")
    if (proc.stat().st_uid != os.getuid() or not (proc / "exe").samefile(app)
            or args != [os.fsencode(p) for p in expected] + [b""]):
        sys.exit("Unexpected Telegram process or profile")
    return proc

def wait_seeded(proc, log):
    deadline = time.monotonic() + 70
    with log.open("rb") as f:
        seen = b""
        while time.monotonic() < deadline:
            seen += f.read()
            if (b"StressChat: seeded 282 messages per history, rate 0" in seen
                    and b"OfflineAccountSeed: switched to the offline account" in seen):
                return
            if not (proc / "exe").exists():
                raise RuntimeError("The offline Telegram client exited")
            time.sleep(.2)
    raise RuntimeError("Stress chat seeding timed out")

def stop_verified(fd, pid, expected):
    # The stock 'stop' times out after 6 seconds. A pidfd targets only our exact sample.
    watcher = select.poll()
    watcher.register(fd, select.POLLIN)
    for sig, ms in [(signal.SIGTERM, 8500), (signal.SIGKILL, 5000)]:
        if watcher.poll(0):
            return
        try:
            verify(pid, expected)
            signal.pidfd_send_signal(fd, sig)
            print("Isolated profile cleanup", pid, sig.name)
        except (ProcessLookupError, FileNotFoundError):
            pass
        if watcher.poll(ms):
            return
    sys.exit("The verified sample process did not exit")

def observe(cache, session, pid, auto, log, child=None):
    if not re.fullmatch(r"stress-[0-9a-f]{10}", session) or pid <= 1:
        sys.exit("Invalid synthetic session")
    root, seed = cache / "sessions" / session / session, cache / "seed"
    expected = [app, "--root", root, "--sample", seed]
    if auto:
        expected += ["--open", "chat.screen", "--peer", str(peer)]
    expected += ["--day"]
    fd = os.pidfd_open(pid)
    try:
        proc = verify(pid, expected)
        try:
            if auto and (root / "stress-peer").read_bytes() != str(peer).encode():
                raise RuntimeError("Missing or incorrect peer marker")
            wait_seeded(proc, log)
            label = "open" if auto else "cold"
            target = out / "code" / label
            target.mkdir(parents=True)
            digest = validate_seed(seed)
            print(label, "PID", pid, "loopback only, canonical seed", digest)
            env = dict(os.environ, CASE="code", AUTO_OPEN=str(int(auto)), APP_PID=str(pid),
                       SAMPLE_PEER=str(peer), CASE_DIR=str(target), SEED_SHA256=digest)
            if sp.run(observer, env=env, timeout=465).returncode:
                failed.append(label)
            verify(pid, expected)
        finally:
            stop_verified(fd, pid, expected)
            if child is not None:
                child.wait(timeout=5)
    finally:
        os.close(fd)

def run_pair(cache):
    def env_for(name):
        home = cache / name
        home.mkdir()
        return dict(os.environ, HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"),
                    XDG_DATA_HOME=str(home / ".local/share"), XDG_CACHE_HOME=str(home / ".cache"),
                    LD_LIBRARY_PATH=str(app.parent), STRESS_CHAT_CACHE=str(cache))

    open_env = env_for("open-home")
    cmd = [*cli, "open", "--app", app, "--count", str(count), "--rate", "0", "--only", "code"]
    ready = sp.run(cmd, cwd=source, env=open_env)
    state = cache / "running.json"
    if ready.returncode:
        # A failed launcher can leave a session behind. Never start overlapping samples.
        if state.exists():
            info = json.loads(state.read_text())
            session, pid = info["session"], info["pid"]
            if not re.fullmatch(r"stress-[0-9a-f]{10}", session):
                sys.exit("Unexpected session")
            if (Path("/proc") / str(pid) / "exe").exists():
                fd = os.pidfd_open(pid)
                try:
                    stop_verified(fd, pid, [app, "--root", cache / "sessions" / session / session,
                                            "--sample", cache / "seed", "--open", "chat.screen",
                                            "--peer", str(peer), "--day"])
                finally:
                    os.close(fd)
        sys.exit("The original stress-chat launcher failed")
    info = json.loads(state.read_text())
    if info["session"] != info["marker"] or info["peer"] != peer or info["rate"] != 0:
        sys.exit("Unexpected launcher state")
    try:
        observe(cache, info["session"], info["pid"], True, cache / "app.log")
    except (OSError, RuntimeError, sp.TimeoutExpired) as exc:
        failed.append("open: " + str(exc))
    # Process exit is already confirmed; let the launcher remove its private state.
    sp.run([*cli, "stop"], cwd=source, env=open_env, check=True)

    session = "stress-" + os.urandom(5).hex()
    home = cache / "sessions" / session
    home.mkdir(parents=True)
    env = env_for("cold-home")
    seed = cache / "seed"
    env.update(TG_ISOLATED_PROFILE=session, TG_OFFLINE_SEED=str(seed), TG_OFFLINE_SEED_STRESS=str(count),
               TG_OFFLINE_SEED_STRESS_RATE="0", TG_OFFLINE_SEED_STRESS_PEER=str(peer),
               TG_OFFLINE_SEED_STRESS_ROOT=str(home), TG_OFFLINE_SEED_STRESS_THEME="classic",
               TG_OFFLINE_SEED_ONLINE="1", TG_RUST_ONLY="1", SWIFT_DETERMINISTIC_HASHING="1")
    log = cache / "cold.log"
    with log.open("wb") as stream:
        process = sp.Popen([app, "--root", home / session, "--sample", seed, "--day"],
                           cwd=cache, env=env, stdin=sp.DEVNULL, stdout=stream, stderr=sp.STDOUT,
                           start_new_session=True)
    observe(cache, session, process.pid, False, log, process)

def interrupted(*args):
    raise SystemExit(143)

signal.signal(signal.SIGTERM, interrupted)
with tempfile.TemporaryDirectory(dir="/tmp", prefix="tgsl-") as work:
    cache = Path(work)
    for key in list(os.environ):
        if key.startswith(("TG_OFFLINE_SEED", "TGDEV_", "TG_ISOLATED_PROFILE")):
            del os.environ[key]
    os.environ["DBUS_SYSTEM_BUS_ADDRESS"] = "unix:path=" + str(cache / "no-system-bus")
    wm = None
    wm_check = sp.run(["xprop", "-root", "_NET_SUPPORTING_WM_CHECK"], text=True, capture_output=True)
    if "window id #" not in wm_check.stdout:
        wm = sp.Popen(["openbox", "--sm-disable"], env=dict(os.environ, HOME=work),
                      stdout=sp.DEVNULL, stderr=sp.DEVNULL)
    try:
        run_pair(cache)
    finally:
        if wm is not None and wm.poll() is None:
            wm.terminate()
            try:
                wm.wait(timeout=5)
            except sp.TimeoutExpired:
                wm.kill()
                wm.wait()

if failed:
    sys.exit("Failed cases: " + ", ".join(failed))
PY
