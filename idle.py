"""Fresh X11 desktop and offline sample per run. No AT-SPI clients or coordinate input."""
import collections
import gzip
import hashlib
import shutil
import json
import os
from pathlib import Path
import re
import signal
import subprocess as sp
import sys
import tempfile
import time

from analyze import summarize_log

CASES = ("empty", "no-sweep", "one-frame")
SHIMMER = "inline.sticker.shimmer.loomb"
HZ = os.sysconf("SC_CLK_TCK")


def run(*cmd, optional=False):
    p = sp.run(cmd, capture_output=True, text=True, timeout=9)
    if p.returncode and not optional:
        raise RuntimeError(f"{cmd[0]} exited {p.returncode} {p.stderr[:120]}")
    return p.stdout.strip()


def stats(path):
    head, fields = path.read_text().rsplit(")", 1)
    fields = fields.split()
    return head.split("(", 1)[1], int(fields[19]), int(fields[11]), int(fields[12])


def memory(root):
    values = {}
    for file in ("status", "smaps_rollup"):
        try:
            for line in (root / file).read_text().splitlines():
                name, _, raw = line.partition(":")
                if name in {"VmRSS", "VmHWM", "RssAnon", "VmSwap", "Pss", "Private_Clean", "Private_Dirty"}:
                    values[name] = int(raw.split()[0])
        except (FileNotFoundError, PermissionError):
            if file == "status": raise
    return values


def snapshot(root):
    threads = {}
    for task in (root / "task").iterdir():
        try:
            name, born, user, kernel = stats(task / "stat")
            threads[int(task.name), born] = (name, user, kernel)
        except (FileNotFoundError, ProcessLookupError):
            pass
    _, _, usr, sys_ticks = stats(root / "stat")
    return time.monotonic(), time.time_ns() // 1000, usr + sys_ticks, threads


def measure(proc, phase, seconds=11):
    root = Path("/proc") / str(proc.pid)
    before = memory(root)
    a = prev = snapshot(root)
    by_thread = collections.Counter()
    bins = []
    for second in range(1, seconds + 1):
        time.sleep(max(0, a[0] + second - time.monotonic()))
        if proc.poll() is not None: raise RuntimeError("application exited during " + phase)
        b = snapshot(root)
        elapsed = b[0] - prev[0]
        bins.append(round((b[2] - prev[2]) * 100 / HZ / elapsed, 2))
        for key, (name, usr, sys_ticks) in b[3].items():
            _, old_usr, old_sys = prev[3].get(key, ("", 0, 0))
            by_thread[key[0], name] += usr + sys_ticks - old_usr - old_sys
        prev = b
    duration = b[0] - a[0]
    scale = 100 / HZ / duration
    return dict(phase=phase, start_us=a[1], end_us=b[1], seconds=round(duration, 3),
                cpu_one_core=round((b[2] - a[2]) * scale, 2), cpu_by_second=bins,
                hot_threads=[dict(tid=tid, name=name, main=tid == proc.pid, cpu_one_core=round(n * scale, 2))
                             for (tid, name), n in by_thread.most_common(10) if n],
                threads_before=len(a[3]), threads_after=len(b[3]), before_kib=before, after_kib=memory(root))


def sticker():
    """One opaque blue disc. Original one-frame TGS with no animated properties."""
    def prop(value):
        return {"a": 0, "k": value}
    transform = dict(o=prop(100), r=prop(0), p=prop([256,256,0]), a=prop([0,0,0]), s=prop([100,100,100]))
    shapes = [dict(ty="el", d=1, p=prop([0,0]), s=prop([412,412])),
              dict(ty="fl", c=prop([0.06,0.42,0.95,1]), r=1, o=prop(100))]
    layer = dict(ty=4, ddd=0, ind=1, nm="Disc", sr=1, ks=transform, ao=0, shapes=shapes, st=0, ip=0, op=1, bm=0)
    data = dict(tgs=1, v="5.7.4", fr=60, ip=0, op=1, w=512, h=512, nm="Sample", ddd=0, assets=[], layers=[layer])
    return gzip.compress(json.dumps(data, separators=(",",":")).encode(), mtime=0)


def isolated_program(original, case, scratch):
    """Omit just the large sticker loading animation in a disposable copy. Keep the original intact."""
    resources = list(original.parent.rglob(SHIMMER))
    if len(resources) != 1 or resources[0].parent.name != "Loom":
        raise RuntimeError(f"expected a unique Loom/{SHIMMER}, got {len(resources)}")
    resource = resources[0]
    meta = dict(resource=str(resource.relative_to(original.parent)),
                sha256=hashlib.sha256(resource.read_bytes()).hexdigest(), available=case != "no-sweep")
    if case != "no-sweep":
        return original, meta
    target = scratch / "app"
    shutil.copytree(original.parent, target, copy_function=os.link, symlinks=True,
                    ignore=lambda folder, files: [SHIMMER] if Path(folder) == resource.parent else [])
    if (target / meta["resource"]).exists() or not resource.is_file():
        raise RuntimeError("incorrect isolation of the shimmer resource")
    return target / original.name, meta


def trial(program, out, mode, case, home, resource):
    person = "Alice Cooper"
    env = dict(os.environ, HOME=str(home), TG_ISOLATED_PROFILE="idle-" + case,
               TG_OFFLINE_SEED_MESSAGES="1", NO_AT_BRIDGE="1", LD_LIBRARY_PATH=str(program.parent),
               XDG_CONFIG_HOME=str(home / ".config"), XDG_CACHE_HOME=str(home / ".cache"),
               XDG_DATA_HOME=str(home / ".local/share"))
    env["TG_OFFLINE_SEED_ONLINE"] = "1"
    if mode == "probe": env.update(LOOM_GPUI_DAMAGE="1", TG_MENU_COUNT="1")
    sample = home / "sample"
    sample.mkdir()
    media = sticker() if case == "one-frame" else b""
    if media: (sample / "sticker.tgs").write_bytes(media)
    raw = home / "private.log"
    report = dict(case=case, mode=mode, target=person, resource=resource, sticker_bytes=len(media), intervals=[])
    with raw.open("wb") as stream:
        app = sp.Popen([program, "--root", home / "root", "--sample", sample, "--day", "--size", "900,640"],
                       stdout=stream, stderr=sp.STDOUT, env=env, start_new_session=True)
    pid, w = app.pid, None

    def wait(fn, what, timeout=7):
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            if app.poll() is not None: raise RuntimeError(f"sample exited with {app.returncode}")
            val = fn()
            if val: return val
            time.sleep(.085)
        raise RuntimeError("timeout waiting for " + what)

    def client():
        ids = run("xdotool", "search", "--onlyvisible", "--name", "^Telegram", optional=True).split()
        valid = [item for item in ids if run("xdotool", "getwindowpid", item, optional=True) in ("", str(pid))]
        if len(valid) == 1: return valid[0]

    def title():
        return run("xdotool", "getwindowname", w)

    def chat():
        current = title()
        return current if re.search(r"\b" + re.escape(person) + r"\b", current) else None

    def keys(*seq):
        if app.poll() is not None or run("xdotool", "getactivewindow") != w:
            raise RuntimeError("focus left the sample window")
        run("xdotool", "key", "--delay", "36", *seq)

    def shot(name):
        run("import", "-silent", "-window", w, str(out / (name + ".png")))

    def appearance():
        # Read the interior of the sticker after timing. Exclude the clock and the damage border.
        # This is visual evidence only. No input is routed through screenshot coordinates.
        samples = []
        stamps = []
        for i in range(8):
            if i: time.sleep(.19)
            stamps.append(time.monotonic())
            captured = sp.check_output(["import", "-silent", "-window", w, "png:-"], timeout=8)
            data = sp.check_output(["convert", "png:-", "+repage", "-crop", "120x120+363+378",
                                    "+repage", "-depth", "8", "rgb:-"], input=captured, timeout=8)
            if len(data) != 3 * 120 * 120:
                raise RuntimeError(f"unexpected appearance sample size {len(data)}")
            samples.append(data)
        def delta(f):
            change = [abs(a-b) for a,b in zip(samples[0], f)]
            return round(sum(change) / len(change), 3)
        return dict(crop=[363,378,120,120], exact_images=len(set(samples)),
                    times=[round(t-stamps[0], 3) for t in stamps],
                    mean_rgb_delta=[delta(frame) for frame in samples],
                    first_mean_rgb=[round(sum(samples[0][i::3]) / (120*120),2) for i in range(3)])

    try:
        w = wait(client, "Telegram window", 50)
        with raw.open("rb") as f:
            wait(lambda: any(b"OfflineAccountSeed: switched" in row for row in f), "synthetic seed", 30)
        time.sleep(1.7)
        lib = str(program.parent / "libloom_gpui.so")
        if lib not in Path(f"/proc/{pid}/maps").read_text(): raise RuntimeError("unexpected GPUI library")
        report["loaded_library"] = Path(lib).name
        run("xdotool", "windowactivate", "--sync", w)
        keys("Escape")
        time.sleep(.85)
        report["initial_title"] = title()
        if chat(): raise RuntimeError("expected a fresh profile")
        def visit(phase, name, query):
            nonlocal person
            person = name
            keys("ctrl+k")
            time.sleep(.65)
            keys(*["space" if letter == " " else letter for letter in query])
            time.sleep(.85)
            shot(phase + "-search")
            keys("Return")
            current = wait(chat, "selected " + name)
            geometry = run("xdotool", "getwindowgeometry", "--shell", w)
            if "WIDTH=900" not in geometry or "HEIGHT=640" not in geometry:
                raise RuntimeError("unexpected client size for prior sticker region")
            time.sleep(3)
            if not chat(): raise RuntimeError("chat closed before timing")
            shot(phase)
            time.sleep(.6)
            result = measure(app, phase)
            result.update(title=current, geometry=geometry)
            report["intervals"].append(result)
            if not chat(): raise RuntimeError("chat closed during timing")
            shot(phase + "-end")
            result["appearance"] = appearance()
            print(mode, case, phase, "CPU", result["cpu_one_core"], "region", result["appearance"], flush=True)
            return result
        opened = visit("chat", "Alice Cooper", "alice")
        # Same process. OfflineAccountSeed.swift supplies Lab Channel with two text-only posts.
        visit("offscreen", "Lab Channel", "lab channel")
        if case == "empty":
            visit("return", "Alice Cooper", "alice")
        if media:
            red, _, blue = opened["appearance"]["first_mean_rgb"]
            if blue - red < 75:
                raise RuntimeError("one-frame sticker not visibly decoded, inspect chat-end.png")
    except Exception as e:
        report["error"] = str(e)
        if w and app.poll() is None:
            try: shot("error")
            except Exception: pass
        raise
    finally:
        if app.poll() is None:
            os.killpg(pid, signal.SIGTERM)
            try: app.wait(3)
            except sp.TimeoutExpired:
                os.killpg(pid, signal.SIGKILL)
                app.wait()
        try:
            summarize_log(raw, report)
        except Exception as e:
            report["probe_error"] = str(e)
            if "error" not in report: raise
        finally:
            (out / "report.json").write_text(json.dumps(report, indent=2) + "\n")


def main():
    program, destination, mode, case = sys.argv[1:]
    if mode not in ("stock", "probe") or case not in CASES: raise ValueError("invalid mode or sample")
    if os.getenv("IDLE_X11_CHILD") != "1":
        blocked = ("DISPLAY", "XAUTHORITY", "WAYLAND_DISPLAY", "AT_SPI_BUS_ADDRESS", "NO_AT_BRIDGE", "LOOM_", "TG_", "XDG_", "DBUS_")
        env = {k:v for k,v in os.environ.items() if not k.startswith(blocked)}
        with tempfile.TemporaryDirectory() as h:
            env.update(HOME=h, XDG_RUNTIME_DIR=h, XDG_SESSION_TYPE="x11", LC_ALL="C.UTF-8", IDLE_X11_CHILD="1")
            return sp.call(["xvfb-run", "-a", "-s", "-screen 0 1280x900x24 -nolisten tcp",
                            "dbus-run-session", "--", "/usr/bin/python3", "-Bu", *sys.argv], env=env)
    out = Path(destination) / mode / case
    out.mkdir(parents=True, exist_ok=False)
    wm = sp.Popen(["openbox", "--sm-disable"], stdout=sp.DEVNULL, stderr=sp.DEVNULL)
    try:
        original = Path(program).resolve(strict=True)
        with tempfile.TemporaryDirectory() as profile, tempfile.TemporaryDirectory(dir=original.parent.parent) as scratch:
            program, resource = isolated_program(original, case, Path(scratch))
            trial(program, out, mode, case, Path(profile), resource)
    finally:
        wm.terminate()
        wm.wait(5)


if __name__ == "__main__":
    sys.exit(main())
