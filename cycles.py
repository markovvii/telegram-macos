"""Isolated Linux session. cycles.py SOURCE BUNDLE/Telegram PROOF/BUILD.
Offline chat connection indicator ABBA control. Requires forum.py beside it or one directory above.
Run only under unshare --net as the ordinary runner user in the private CI environment.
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
import forum as f

WAIT, SECONDS = 45, 20
SHIELD = (236, 20, 247, 31)
PILL = (30, 534, 50, 554)
CLOCKS = ((214, 90, 300, 114), (214, 160, 300, 184))
ZONES = {"shield": SHIELD, "connection": PILL}
# Diagnostic labels from the same binary. A different rendering never suppresses a CPU sample.
REFERENCE = {
    "9b9ad0ff9cf2ac007d5351e0a8b6ebe84ca3885ded1cbe151ea243906d22e541": "connecting",
    "39cbfeefeb164c4fb28aeaa46f3ede5b155d54b01d252361f8f53fcad1881e94": "forum-real",
    "1cc1987992b3e148896aa54e7ee0fe0736be1a41e4654ada071e3914cafa8655": "stock-result",
}
# InfiniteProgress grows and shrinks over 2.5 seconds, independent of the 40 ms shield step.
INTERVALS = (.083, .113, .107) * 9
STABLE_BURSTS, MAX_BURSTS = 3, 6
SIZE = (900, 640)
MODE = ("off", "on")
ORDER = (*MODE, *reversed(MODE))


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
    images, times = [f.window.read()], [time.monotonic()]
    for delay in INTERVALS:
        time.sleep(delay)
        images.append(f.window.read())
        times.append(time.monotonic())
    return images, [round((t - times[0]) * 1000, 2) for t in times]


def masked(image, clocks=False):
    image = image.copy()
    for box in (*ZONES.values(), *(CLOCKS if clocks else ())):
        image.paste((0, 0, 0), box)
    return image


def fingerprint(image):
    return sha256(masked(image, clocks=True).tobytes())


def changes(delta, origin=(0, 0)):
    from PIL import ImageChops
    x, y = origin
    bounds = delta.getbbox()
    if not bounds:
        return dict(box=[], pixels=0)
    left, top, right, bottom = bounds
    r, g, b = delta.crop(bounds).split()
    hist = ImageChops.lighter(ImageChops.lighter(r, g), b).histogram()
    return dict(box=[x + left, y + top, x + right, y + bottom], pixels=sum(hist[1:]))


def zones(delta):
    return {name: changes(delta.crop(box), box[:2]) for name, box in ZONES.items()}


def pixels(images):
    from PIL import Image, ImageChops
    first = images[0]
    check(all(image.size == first.size and image.mode == "RGB" for image in images), "Drawable changed")
    union = Image.new("RGB", first.size)
    frames = []
    for image in images[1:]:
        delta = ImageChops.difference(first, image)
        frames.append(changes(delta))
        union = ImageChops.lighter(union, delta)
    parts = zones(union)
    for name, box in ZONES.items():
        phases = len({image.crop(box).tobytes() for image in images})
        region = parts[name]
        motion = "still"
        if phases > 1:
            bounds = region["box"]
            complete = len(bounds) == 4 and max(abs(x - y) for x, y in zip(bounds, box)) <= int(name == "connection")
            motion = "moving" if phases >= 4 and complete else "partial"
        region.update(phases=phases, motion=motion)
    outside = changes(masked(union))
    kinds = [name for name, data in parts.items() if data["motion"] == "moving"]
    kind = "+".join(kinds) or "still"
    if outside["pixels"] or any(part["motion"] == "partial" for part in parts.values()):
        kind = "unclassified"
    page = fingerprint(first)
    return dict(kind=kind, size=first.size, page_hash=page, reference=REFERENCE.get(page),
                zones=parts, outside=outside, total=changes(union), vs_first=frames), union


def differences(a, b):
    from PIL import ImageChops
    if a.size != b.size:
        return dict(sizes=[a.size, b.size]), None
    d = ImageChops.difference(a, b)
    outside = masked(d, clocks=True)
    return dict(total=changes(d), zones=zones(d), outside=changes(masked(d)),
                outside_except_clocks=changes(outside)), outside


def stable_start():
    # The same visual criterion in both modes. Unknown motion is measured at the limit.
    probes, hits, prior = [], 0, None
    for attempt in range(1, MAX_BURSTS + 1):
        f.proc.check_active()
        images, times = burst()
        seen, delta = pixels(images)
        seen["read_ms"] = times
        signature = (seen["kind"], seen["page_hash"])
        if seen["kind"] == "unclassified":
            hits = 0
        else:
            hits = hits + 1 if signature == prior else 1
        if signature != prior and attempt <= 4:
            f.save_image(f"probe-{attempt}", images[0])
            f.save_image(f"probe-{attempt}-motion", delta)
        prior = signature
        probes.append(seen)
        f.record("probe", number=attempt, same=hits, kind=seen["kind"], reference=seen["reference"],
                 zones=seen["zones"], outside=seen["outside"])
        if hits >= STABLE_BURSTS:
            break
        if attempt != MAX_BURSTS:
            time.sleep(.42)
    return images, probes, hits >= STABLE_BURSTS, delta


def inspect_bus(verify, active):
    f.proc.check_active()
    check(f.run("xdotool", "getwindowname", f.proc.window) == "Telegram", "Not the private client")
    info = verify(f.proc.pid)
    if active:
        ns = f.wait(lambda: f.snapshot(f.proc), "Empty accessibility tree")
        info.update(page=f.status(ns), shield=[s["box"] for s in f.buttons(ns, "Proxy settings")],
                    chat_list=bool(f.buttons(ns, "Chats") and f.rows(ns, f.CHANNEL) and f.rows(ns, f.LAB)))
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
        time.sleep(WAIT)
        before = inspect_bus(verify, active)
        f.record("bus-before", mode=mode, **before)
        one, probes, stable, delta = stable_start()
        f.save_image("before", one[0])
        f.save_image("before-motion", delta)
        time.sleep(.8)
        f.proc.check_active()
        warm = time.monotonic() - started
        raw = f.measure(mode)
        main = next((t["cpu_one_core"] for t in raw["hot_threads"] if t["main"]), None)
        raw.update(pid=f.proc.pid, seed=digest, main_cpu_one_core=main, mock_online=False,
                   before=before, settle_s=round(warm, 3), stable=stable, probes=probes)
        dest = f.out / "sample.json"
        dest.write_text(json.dumps(raw, indent=2))
        two, times = burst()
        last, delta = pixels(two)
        last["read_ms"] = times
        f.save_image("after", two[0])
        f.save_image("after-motion", delta)
        drift, rest = differences(one[0], two[0])
        if rest is not None and rest.getbbox():
            f.save_image("page-change", rest)
        phases = Image.new("RGB", (20 * len(one), 64))
        for i, image in enumerate(one + two):
            x, y = 20 * (i % len(one)), 32 * (i // len(one))
            phases.paste(image.crop(SHIELD), (x + 4, y))
            phases.paste(image.crop(PILL), (x, y + 12))
        f.save_image("indicator", phases)
        after = inspect_bus(verify, active)
        f.record("bus-after", mode=mode, **after)
        raw.update(after=after, final=last, endpoint_difference=drift)
        dest.write_text(json.dumps(raw, indent=2))
        f.record("measured", mode=mode, stable=stable, before=probes[-1]["kind"], after=last["kind"],
                 cpu=raw["cpu_one_core"], main=main, damage=raw["damage_rectangles_by_second"],
                 final_zones=last["zones"], final_outside=last["outside"])
        return 0
    finally:
        f.window.close()


def profile(sample):
    first, last = sample["probes"][-1], sample["final"]
    reasons = []
    if not sample["stable"]:
        reasons.append("no stable visual baseline")
    if first["kind"] != last["kind"] or first["kind"] not in ("shield", "shield+connection"):
        reasons.append("missing, changed or unexplained motion")
    if first["page_hash"] != last["page_hash"] or sample["endpoint_difference"].get("outside", {}).get("pixels", 1):
        reasons.append("page changed inside timed interval")
    if any(tuple(item["size"]) != SIZE for item in (first, last)):
        reasons.append("unexpected window size")
    if min(first["read_ms"][-1], last["read_ms"][-1]) < 2500:
        reasons.append("incomplete connection animation cycle")
    for bus in (sample["before"], sample["after"]):
        enabled = sample["phase"] == "on"
        if (bus["enabled"] != enabled or (sample["pid"] in bus["registered_pids"]) != enabled
                or bus["screen_reader"] or (enabled and (not bus["chat_list"] or bus["shield"] != [[226, 10, 30, 30]]))):
            reasons.append("unverified list or accessibility state")
            break
    bins = sample["damage_rectangles_by_second"]
    total = sum(bins) if sample["xdamage_valid"] and all(n is not None for n in bins) else None
    if not total or len(bins) != SECONDS or min(bins) <= 0:
        reasons.append("missing or interrupted raw damage")
    if sample["settle_s"] < WAIT or abs(sample["seconds"] - SECONDS) >= .25:
        reasons.append("timing outside protocol")
    if sample["main_cpu_one_core"] is None:
        reasons.append("main thread absent from top ten")
    return dict(mode=sample["phase"], kind=first["kind"], reference=first["reference"],
                stable=sample["stable"], end_kind=last["kind"], page_hash=first["page_hash"],
                main=sample["main_cpu_one_core"], process=sample["cpu_one_core"], seconds=sample["seconds"],
                raw_xdamage=total, raw_damage_per_second=round(total / sample["seconds"], 3) if total is not None else None,
                exclusions=reasons)


def summarize(samples, folders, out):
    from PIL import Image
    check(tuple(s["phase"] for s in samples) == ORDER, "Expected off-on-on-off")
    check(len({s["seed"] for s in samples}) == 1, "Fixture mismatch")
    rows = [profile(s) for s in samples]
    reports, pairs = {}, []
    for i, folder in enumerate(folders):
        rows[i]["run"] = folder.name
        for j in range(i):
            name = folders[j].name + "_to_" + folder.name
            a, b = folders[j] / "before.png", folder / "before.png"
            if not (a.is_file() and b.is_file()):
                reports[name] = dict(missing_images=True)
                continue
            with Image.open(a) as left, Image.open(b) as right:
                diff, rest = differences(left.convert("RGB"), right.convert("RGB"))
            reports[name] = diff
            if rest is not None and rest.getbbox():
                rest.save(out / (name + "-outside.png"))
    for i in (0, 2):
        a, b = rows[i:i + 2]
        issues = sorted(set(a["exclusions"] + b["exclusions"]))
        if (a["kind"], a["page_hash"]) != (b["kind"], b["page_hash"]):
            issues.append("different motion or page outside indicators and clocks")
        rates = [r["raw_damage_per_second"] for r in (a, b)]
        if all(rates) and max(rates) > 1.05 * min(rates):
            issues.append("raw damage rates differ by more than 5%")
        off, on = (a, b) if a["mode"] == "off" else (b, a)
        pairs.append(dict(runs=[a["run"], b["run"]], kind=a["kind"] if a["kind"] == b["kind"] else None,
                          exclusions=issues, on_minus_off_cpu_points=None if issues else {
                              k: round(on[k] - off[k], 3) for k in ("process", "main")
                          }))
    comparable = not any(p["exclusions"] for p in pairs) and len({(r["kind"], r["page_hash"]) for r in rows}) == 1
    rates = [r["raw_damage_per_second"] for r in rows]
    comparable = comparable and max(rates) <= 1.05 * min(rates)
    return dict(order=ORDER, measurements=rows, pairs=pairs, visual_differences=reports,
                pooled_kind=rows[0]["kind"] if comparable else None,
                mean_on_minus_off_cpu_points={
                    k: round(sum(pair["on_minus_off_cpu_points"][k] for pair in pairs) / 2, 3)
                    for k in ("process", "main")
                } if comparable else None)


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
               TG_RUST_ONLY="1", SWIFT_DETERMINISTIC_HASHING="1")
    # OfflineAccountSeed configures a dead proxy. Do not replace .connecting with a synthetic .online.
    env.pop("TG_OFFLINE_SEED_ONLINE", None)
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
            costs=[s for s in log.read_text(errors="replace").splitlines() if s.startswith(("STAGE-COST ", "PAGE-WORK ", "PAGE-BIN "))]
            (folder/"frame.log").write_text("\n".join(costs)+"\n")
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
    samples, folders = [], []
    for n, mode in enumerate(ORDER, 1):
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
        result = sp.run(cmd, env=env, cwd=home, timeout=205)
        validate_seed(seed)
        result.check_returncode()
        samples.append(json.loads((folder / "sample.json").read_text()))
        folders.append(folder)
    summary = summarize(samples, folders, out)
    print(json.dumps(summary, indent=2))
    (out / "pair.json").write_text(json.dumps(summary, indent=2))
    if summary["pooled_kind"] is None:
        print("No pooled estimate. See individual samples and pair exclusions.")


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
