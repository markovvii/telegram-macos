#!/bin/bash
# Run inside an isolated network namespace containing Xvfb and dbus-run-session.
# bash launch.sh SOURCE_ROOT BUNDLE/Telegram OUTPUT observer [observer arguments...]
set -euo pipefail
test "$#" -ge 4
unset FW_LANE LANE_DIR WAYLAND_DISPLAY PYTHONPATH TG_RUST_UI_PAGES
export XDG_SESSION_TYPE=x11 LC_ALL=C.UTF-8 PYTHONDONTWRITEBYTECODE=1
exec /usr/bin/python3 -B - "$@" <<'PY'
import hashlib, json, os, re, signal, subprocess as sp, sys, tempfile, time
from pathlib import Path

source, app, out = (Path(arg).resolve() for arg in sys.argv[1:4])
observer = sys.argv[4:]
tools = source / "tools/stress-chat"
cli = [sys.executable, "-B", str(tools / "stress-chat")]
if not re.fullmatch(r":\d+(?:\.\d+)?", os.environ["DISPLAY"]) or os.getuid() == 0:
    sys.exit("Use a private local Xvfb as the unprivileged runner")
if not app.is_file() or not (app.parent / "libloom_gpui.so").is_file():
    sys.exit("Expected the unpacked full Telegram bundle")
for name, blob in {"stress-chat":"55299513521e64b2bf79495d36149096dab709fc",
                   "launcher.py":"350769dc303c13d949b0bc9fe36afe2fe5f57550",
                   "fixtures.py":"1338bbe6173c110c3b39a9670f004fe270f26e71",
                   "history.json":"973152f0055aa83c81f5d74f3b0758cf9d207647"}.items():
    if sp.check_output(["git", "hash-object", "--no-filters", tools/name], text=True).strip() != blob:
        sys.exit("Use tools/stress-chat from client 19cf7cd2 or e02acb77")

def offline(pid):
    proc = Path("/proc") / str(pid)
    interfaces = [s.split(":", 1)[0].strip() for s in (proc/"net/dev").read_text().splitlines()[2:]]
    if interfaces != ["lo"] or not (proc/"ns/net").samefile("/proc/self/ns/net"):
        sys.exit("Expected unshare --net before starting Xvfb, only loopback allowed")

offline("self")
os.umask(0o077)
out.mkdir(parents=True, exist_ok=True)
count, peer = 282, (2 << 32) + 7770400
failed = []
def stop(proc):
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=8)
        except sp.TimeoutExpired:
            proc.kill()
            proc.wait()

def visit(case, auto, pid, log, seed, root):
    offline(pid)
    proc = Path("/proc") / str(pid)
    args = (proc/"cmdline").read_bytes().split(b"\0")
    expected = [app, "--root", root, "--sample", seed]
    if auto:
        expected.extend(["--open", "chat.screen", "--peer", str(peer)])
    if not (proc/"exe").samefile(app) or args != [os.fsencode(p) for p in [*expected, "--day"]] + [b""]:
        sys.exit("Unexpected Telegram process or profile")
    deadline = time.monotonic() + 70
    with log.open("rb") as f:
        seen = b""
        while time.monotonic() < deadline:
            seen += f.read()
            if b"StressChat: seeded 282 messages per history, rate 0" in seen and b"OfflineAccountSeed: switched to the offline account" in seen:
                break
            if not (proc/"exe").exists():
                raise RuntimeError("The offline Telegram client exited")
            time.sleep(.2)
        else:
            raise RuntimeError("Stress chat seeding timed out")
    target = out / case / ("open" if auto else os.environ["ROUTE"])
    target.mkdir(parents=True)
    seed_bytes = (seed/"stress.json").read_bytes()
    rows = json.loads(seed_bytes)["rows"]
    if len(rows) != count or rows[-1]["kind"] != "code" or rows[-2]["kind"] != case:
        sys.exit("Unexpected history")
    digest = hashlib.sha256(seed_bytes).hexdigest()
    print(case, "AUTO_OPEN", int(auto), "PID", pid, "loopback only, seed", digest, flush=True)
    env = dict(os.environ, CASE=case, AUTO_OPEN=str(int(auto)), APP_PID=str(pid), APP_LOG=str(log),
               SAMPLE_PEER=str(peer), CASE_DIR=str(target), SEED_SHA256=digest)
    if sp.run(observer, env=env).returncode:
        failed.append(str(target))
    offline(pid)

def pair(case, tmp):
    cache = tmp/case
    seed = cache/"seed"
    only = "code" if case == "code" else "gifs,code"
    def environment(tag):
        home = cache/tag
        home.mkdir(parents=True)
        return dict(os.environ, HOME=str(home), XDG_CONFIG_HOME=str(home/".config"),
                    XDG_DATA_HOME=str(home/".local/share"), XDG_CACHE_HOME=str(home/".cache"),
                    LD_LIBRARY_PATH=str(app.parent), STRESS_CHAT_CACHE=str(cache))
    env = environment("open")
    try:
        result = sp.run([*cli, "open", "--app", app, "--count", str(count), "--rate", "0", "--only", only],
                        cwd=source, env=env)
        if result.returncode:
            failed.append(f"{case} launcher")
        else:
            info = json.loads((cache/"running.json").read_text())
            session = info["session"]
            try:
                visit(case, True, info["pid"], cache/"app.log", seed, cache/"sessions"/session/session)
            except (FileNotFoundError, ProcessLookupError, RuntimeError) as error:
                failed.append(f"{case} launcher: {error}")
    finally:
        sp.run([*cli, "stop"], cwd=source, env=env, check=True)

    for route in ("click", "key", "channel"):
        os.environ["ROUTE"] = route
        cold(case, route, cache, seed, environment)

def cold(case, route, cache, seed, environment):
    session = "stress-" + os.urandom(5).hex()
    home = cache/"sessions"/session
    home.mkdir(parents=True)
    env = environment("cold-" + route)
    env.update(TG_ISOLATED_PROFILE=session, TG_OFFLINE_SEED=str(seed), TG_OFFLINE_SEED_STRESS=str(count),
               TG_OFFLINE_SEED_STRESS_RATE="0", TG_OFFLINE_SEED_STRESS_PEER=str(peer),
               TG_OFFLINE_SEED_STRESS_ROOT=str(home), TG_OFFLINE_SEED_STRESS_THEME="classic",
               TG_OFFLINE_SEED_ONLINE="1", TG_RUST_ONLY="1", SWIFT_DETERMINISTIC_HASHING="1")
    log = cache/"cold.log"
    with log.open("wb") as stream:
        process = sp.Popen([app, "--root", home/session, "--sample", seed, "--day"], cwd=cache, env=env,
                           stdin=sp.DEVNULL, stdout=stream, stderr=sp.STDOUT, start_new_session=True)
    try:
        visit(case, False, process.pid, log, seed, home/session)
    finally:
        stop(process)

def interrupted(*args):
    raise SystemExit(143)

signal.signal(signal.SIGTERM, interrupted)
with tempfile.TemporaryDirectory(dir="/tmp", prefix="tgsl-") as work:
    tmp = Path(work)
    for key in list(os.environ):
        if key.startswith(("TG_OFFLINE_SEED", "TGDEV_")):
            del os.environ[key]
    os.environ["DBUS_SYSTEM_BUS_ADDRESS"] = "unix:path=" + str(tmp/"no-system-bus")
    wm = None
    wm_check = sp.run(["xprop", "-root", "_NET_SUPPORTING_WM_CHECK"], text=True, capture_output=True)
    if "window id #" not in wm_check.stdout:
        wm = sp.Popen(["openbox", "--sm-disable"], env=dict(os.environ, HOME=work),
                      stdout=sp.DEVNULL, stderr=sp.DEVNULL)
    try:
        for case in ("code",):
            pair(case, tmp)
    finally:
        if wm:
            stop(wm)
if failed:
    sys.exit("Failed cases: " + ", ".join(failed))
PY
