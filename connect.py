"""Private Linux CI only. spin_pair.py SOURCE BUNDLE/Telegram PROOF/BUILD.
Run under unshare --net as the ordinary runner user. Needs forum.py beside it.
"""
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

# The cold path of sessions.sh, with neither a chat nor a persistent profile opened.
SCRIPT = Path(__file__).resolve()
if not SCRIPT.with_name("forum.py").exists():
    sys.path.insert(0, str(SCRIPT.parents[1]))
import forum as f

WAIT, SECONDS = 45, 20
BOX = (236, 20, 247, 31)
SIZE = (900, 640)
MODE = ("off", "on")
RETRY_STATIC = 42


def check(ok, why):
    if not ok:
        raise RuntimeError(why)


def bus(enabled):
    # GetAddress starts the local bus. It does not set org.a11y.Status.IsEnabled.
    from gi.repository import Gio, GLib
    f.GLib = GLib
    session = Gio.bus_get_sync(Gio.BusType.SESSION)
    name, path = "org.a11y.Bus", "/org/a11y/bus"
    props, status = "org.freedesktop.DBus.Properties", "org.a11y.Status"

    def ask(conn, dest, obj, interface, method, args=None):
        return conn.call_sync(dest, obj, interface, method, args, None,
                              Gio.DBusCallFlags.NONE, 5000, None).unpack()

    for prop, value in (("ScreenReaderEnabled", False), ("IsEnabled", enabled)):
        ask(session, name, path, props, "Set",
            GLib.Variant("(ssv)", (status, prop, GLib.Variant("b", value))))
    address, = ask(session, name, path, name, "GetAddress")
    check(address.startswith("unix:"), "Expected a private Unix accessibility bus")
    flags = Gio.DBusConnectionFlags
    at = Gio.DBusConnection.new_for_address_sync(
        address, flags.AUTHENTICATION_CLIENT | flags.MESSAGE_BUS_CONNECTION, None, None)

    def verify(pid=None):
        values, = ask(session, name, path, props, "GetAll", GLib.Variant("(s)", (status,)))
        children, = ask(at, "org.a11y.atspi.Registry", "/org/a11y/atspi/accessible/root",
                        "org.a11y.atspi.Accessible", "GetChildren")
        pids = {ask(at, "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                    "GetConnectionUnixProcessID", GLib.Variant("(s)", (owner,)))[0] for owner, _ in children}
        check(values["IsEnabled"] is enabled and values["ScreenReaderEnabled"] is False,
              f"Unexpected AT-SPI flags {values}")
        if pid is not None:
            check((pid in pids) == enabled, f"Telegram PID {pid} and registry {pids} disagree with {enabled}")
        return dict(enabled=values["IsEnabled"], screen_reader=values["ScreenReaderEnabled"],
                    registered_pids=sorted(pids))

    verify()
    return verify


def burst():
    # Pixel reads are outside the timed interval. With 40 ms per step, endpoints alone can alias.
    images = [f.window.read()]
    for _ in range(11):
        time.sleep(.049)
        images.append(f.window.read())
    return images


def pixels(images):
    check(all(image.size == SIZE for image in images), "Expected the 900 x 640 debug client")
    first = images[0]
    changes = [f.diff(first, image)["box"] for image in images[1:]]
    boxes = [b for b in changes if b]
    frames = [image.crop(BOX).tobytes() for image in images]
    if not boxes:
        return dict(kind="static", phases=1)
    left, top, right, bottom = zip(*boxes)
    bounds = (min(left), min(top), max(right), max(bottom))
    check(bounds == BOX and len(set(frames)) >= 4, f"Not the 11 x 11 spinner: {bounds}, {len(set(frames))} phases")
    return dict(kind="spinning", phases=len(set(frames)), box=bounds)


def fingerprint(img):
    # Only the two row timestamps and the independently verified spinner may differ between runs.
    masked = img.copy()
    for box in (BOX, (214, 90, 300, 114), (214, 160, 300, 184)):
        masked.paste((0, 0, 0), box)
    return hashlib.sha256(masked.tobytes()).hexdigest()


def inspect_bus(verify, active):
    f.proc.check_active()
    check(f.run("xdotool", "getwindowname", f.proc.window) == "Telegram", "Not the chat list window")
    info = verify(f.proc.pid)
    if active:
        ns = f.validate("list")
        shield, = f.buttons(ns, "Proxy settings")
        check(shield["box"] == [226, 10, 30, 30], "Unexpected proxy shield placement")
        info.update(page=f.status(ns), shield=shield["box"])
    return info


def sample(mode, verify, digest):
    from PIL import Image
    active = mode == "on"
    if active:
        f.enable()
    f.proc = f.App()
    f.window = f.Window()
    f.SECONDS = SECONDS
    try:
        started = time.monotonic()
        if active:
            f.stable("list", timeout=35)
        time.sleep(max(0., WAIT - (time.monotonic() - started)))
        before = inspect_bus(verify, active)
        f.record("bus-before", mode=mode, **before)
        one = burst()
        check(f.save_image("before", one[0]), "Screenshot cap exceeded")
        seen = pixels(one)
        if seen["kind"] == "static":
            f.record("excluded", reason="static shield", mode=mode)
            return RETRY_STATIC
        time.sleep(.8)
        warm = time.monotonic() - started
        raw = f.measure(mode)
        two = burst()
        after = inspect_bus(verify, active)
        f.record("bus-after", mode=mode, **after)
        check(f.save_image("after", two[0]), "Screenshot cap exceeded")
        phases = Image.new("RGB", (132, 22))
        for i, image in enumerate(one + two):
            phases.paste(image.crop(BOX), (i % 12 * 11, i // 12 * 11))
        check(f.save_image("indicator", phases), "Screenshot cap exceeded")
        second = pixels(two)
        check(second["kind"] == "spinning", "Spinner stopped during the sample")
        pixels(one + two)
        main, = [t for t in raw["hot_threads"] if t["main"]]
        raw.update(pid=f.proc.pid, seed=digest, main_cpu_one_core=main["cpu_one_core"],
                   before=before, after=after, settle_s=round(warm, 3), spinner=[seen, second],
                   page_hash=fingerprint(one[0]))
        (f.out / "sample.json").write_text(json.dumps(raw, indent=2))
        return 0
    finally:
        f.window.close()


def compare(pair):
    results = {}
    check(pair["off"]["seed"] == pair["on"]["seed"], "Fixture mismatch")
    check(pair["off"]["page_hash"] == pair["on"]["page_hash"], "Page pixels differ beyond the spinner and clocks")
    for mode in MODE:
        sample = pair[mode]
        for edge in ("before", "after"):
            bus = sample[edge]
            check(bus["enabled"] == (mode == "on") == (sample["pid"] in bus["registered_pids"])
                  and not bus["screen_reader"], "Unmatched AT-SPI activity")
        check(all(s["kind"] == "spinning" and tuple(s["box"]) == BOX for s in sample["spinner"]),
              "Both modes must have a moving proxy spinner")
        bins = sample["damage_rectangles_by_second"]
        check(sample["xdamage_valid"] and len(bins) == SECONDS and min(bins) > 0, "Inconclusive XDamage")
        check(sample["settle_s"] >= WAIT and abs(sample["seconds"] - SECONDS) < .25, "Timing mismatch")
        results[mode] = dict(process=sample["cpu_one_core"], main=sample["main_cpu_one_core"],
                             raw_xdamage=sum(bins), seconds=sample["seconds"])
    return results

count, peer = 282, (2 << 32) + 7770400


def offline(pid):
    proc = Path("/proc") / str(pid)
    interfaces = [s.split(":", 1)[0].strip() for s in (proc/"net/dev").read_text().splitlines()[2:]]
    if interfaces != ["lo"] or not (proc/"ns/net").samefile("/proc/self/ns/net"):
        sys.exit("Expected unshare --net before starting Xvfb, only loopback allowed")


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
    if dest.exists():
        check(json.loads(dest.read_text()) == info, "Synthetic fixtures changed")
    else:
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

def one(mode, seed, folder):
    cache = Path(os.environ["HOME"])
    f.out = folder
    verify_bus = bus(mode == "on")
    session = "stress-" + os.urandom(5).hex()
    home = cache / "sessions" / session
    home.mkdir(parents=True)
    env = dict(os.environ, LD_LIBRARY_PATH=str(app.parent), STRESS_CHAT_CACHE=str(cache))
    env.update(TG_ISOLATED_PROFILE=session, TG_OFFLINE_SEED=str(seed), TG_OFFLINE_SEED_STRESS=str(count),
               TG_OFFLINE_SEED_STRESS_RATE="0", TG_OFFLINE_SEED_STRESS_PEER=str(peer),
               TG_OFFLINE_SEED_STRESS_ROOT=str(home), TG_OFFLINE_SEED_STRESS_THEME="classic",
               TG_OFFLINE_SEED_ONLINE="0", TG_RUST_ONLY="1", SWIFT_DETERMINISTIC_HASHING="1")
    expected = [app, "--root", home / session, "--sample", seed, "--day"]
    log = cache / "cold.log"
    wm = sp.Popen(["openbox", "--sm-disable"], stdout=sp.DEVNULL, stderr=sp.DEVNULL)
    try:
        f.wait(lambda: "window id #" in f.run("xprop", "-root", "_NET_SUPPORTING_WM_CHECK"), "No window manager")
        with log.open("wb") as stream:
            child = sp.Popen(expected, cwd=cache, env=env, stdin=sp.DEVNULL,
                             stdout=stream, stderr=sp.STDOUT, start_new_session=True)
        fd = os.pidfd_open(child.pid)
        try:
            proc = verify(child.pid, expected)
            wait_seeded(proc, log)
            os.environ["APP_PID"] = str(child.pid)
            rc = sample(mode, verify_bus, validate_seed(seed))
            verify(child.pid, expected)
            return rc
        finally:
            try:
                stop_verified(fd, child.pid, expected)
                child.wait(timeout=5)
            finally:
                os.close(fd)
    finally:
        if wm.poll() is None:
            wm.terminate()
            wm.wait(timeout=5)


def run(work):
    out.mkdir(parents=True, exist_ok=True)
    check(not any(out.iterdir()), "Use a fresh output directory")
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
    sys.path.insert(0, str(tools))
    import fixtures
    seed = work / "seed"
    fixtures.prepare(seed, fixtures.history(count, only=["code"]))
    validate_seed(seed)
    pair = {}
    for mode in MODE:
        # Only retry a static startup. Never discard an actual timing result.
        for n in range(1, 4):
            run_name = f"{mode}-{n}"
            home, folder = work / run_name, out / "code" / run_name
            home.mkdir()
            folder.mkdir(parents=True)
            env = dict(PATH="/usr/bin:/bin", LC_ALL="C.UTF-8", HOME=str(home), XDG_SESSION_TYPE="x11",
                       XDG_RUNTIME_DIR=str(home), XDG_CONFIG_HOME=str(home / ".config"),
                       XDG_CACHE_HOME=str(home / ".cache"), XDG_DATA_HOME=str(home / ".local/share"),
                       DBUS_SYSTEM_BUS_ADDRESS="unix:path=" + str(home / "no-system-bus"))
            cmd = ["xvfb-run", "-a", "-s", "-screen 0 1280x900x24 -nolisten tcp",
                   "dbus-run-session", "--", sys.executable, "-Bu", SCRIPT, source, app, out,
                   "--one", mode, seed, folder]
            result = sp.run(cmd, env=env, cwd=home, timeout=165)
            validate_seed(seed)
            if result.returncode == RETRY_STATIC:
                continue
            result.check_returncode()
            pair[mode] = json.loads((folder / "sample.json").read_text())
            break
        check(mode in pair, f"Inconclusive: {mode} showed a static shield on every clean start")
    summary = compare(pair)
    print(json.dumps(summary, indent=2))
    (out / "pair.json").write_text(json.dumps(summary, indent=2))


if __name__ == "__main__":
    check(sys.platform == "linux" and os.getuid() != 0, "Use an unprivileged Linux runner")
    offline("self")
    os.umask(0o077)
    source, app, out = (Path(arg).resolve() for arg in sys.argv[1:4])
    tools = source / "tools/stress-chat"
    if len(sys.argv) == 8 and sys.argv[4] == "--one":
        check(re.fullmatch(r":\d+(?:\.\d+)?", os.environ.get("DISPLAY", ""))
              and os.environ.get("DBUS_SESSION_BUS_ADDRESS"), "Expected private Xvfb and session bus")
        sys.exit(one(sys.argv[5], Path(sys.argv[6]), Path(sys.argv[7])))
    check(len(sys.argv) == 4, __doc__)
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="tg-spin-") as work:
        run(Path(work))
