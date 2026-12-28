"""Fresh X11 desktop and offline sample per run. No AT-SPI clients or coordinate input."""
import collections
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

CASES = {
    # person, stories, stayOnline, run the two extra phases
    "stories": ("Lydia", True, False, True),
    "online": ("Alice Cooper", False, True, True),
    "alice-stories": ("Alice Cooper", True, False, False),
    "alice-both": ("Alice Cooper", True, True, False),
}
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


def trial(program, out, mode, case, home):
    person, stories, online, full = CASES[case]
    env = dict(os.environ, HOME=str(home), TG_ISOLATED_PROFILE="idle-" + case,
               TG_OFFLINE_SEED_MESSAGES="1", NO_AT_BRIDGE="1", LD_LIBRARY_PATH=str(program.parent),
               XDG_CONFIG_HOME=str(home / ".config"), XDG_CACHE_HOME=str(home / ".cache"),
               XDG_DATA_HOME=str(home / ".local/share"))
    if online: env["TG_OFFLINE_SEED_ONLINE"] = "1"
    if stories: env["TG_OFFLINE_SEED_STORIES"] = "1"
    if mode == "probe": env.update(LOOM_GPUI_DAMAGE="1", TG_MENU_COUNT="1")
    sample = home / "sample"
    sample.mkdir()
    raw = home / "private.log"
    report = dict(case=case, mode=mode, target=person, stories=stories, stay_online=online, intervals=[], cycles=[])
    with raw.open("wb") as stream:
        app = sp.Popen([program, "--root", home / "root", "--sample", sample, "--day"],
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

    def shot(name, small=False):
        resize = ["-resize", "260x", "-quality", "84"] if small else []
        run("import", "-silent", "-window", w, *resize, str(out / (name + (".jpg" if small else ".png"))))

    def minimised():
        state = run("xprop", "-id", w, "WM_STATE", optional=True)
        info = run("xwininfo", "-id", w, optional=True)
        return "Iconic" in state and re.search(r"Map State:\s*IsUn(?:mapped|viewable)", info, re.I)

    def at_rest(phase):
        check = minimised if phase == "minimised" else chat
        time.sleep(3)
        if not check(): raise RuntimeError("wrong state before " + phase)
        if phase != "minimised":
            shot(phase)
            time.sleep(.6)
        result = measure(app, phase)
        report["intervals"].append(result)
        if not check(): raise RuntimeError("wrong state after " + phase)
        if phase != "minimised": shot(phase + "-end")
        print(mode, case, phase, "CPU", result["cpu_one_core"], "RSS KiB", result["after_kib"].get("VmRSS"),
              "hot threads", result["hot_threads"][:3], flush=True)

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
        keys("ctrl+k")
        time.sleep(.65)
        keys(*person.lower().split()[0])
        time.sleep(.85)
        shot("search")
        keys("Return")
        report["chat_title"] = wait(chat, "selected " + person)
        report["geometry"] = run("xdotool", "getwindowgeometry", "--shell", w)
        at_rest("chat")
        if full:
            for index in range(1, 21):
                keys("ctrl+k")
                time.sleep(.39)
                shot(f"quick-{index:02}", small=index not in (1, 20))
                keys("Escape")
                time.sleep(.37)
                report["cycles"].append(wait(chat, "chat after Escape", 2))
            at_rest("after20")
            run("xdotool", "windowminimize", "--sync", w)
            wait(minimised, "iconified and unmapped X11 window")
            report["wm_state"] = run("xprop", "-id", w, "WM_STATE")
            at_rest("minimised")
    except Exception as e:
        report["error"] = str(e)
        if w and app.poll() is None and not minimised():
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
        with tempfile.TemporaryDirectory() as profile:
            trial(Path(program).resolve(strict=True), out, mode, case, Path(profile))
    finally:
        wm.terminate()
        wm.wait(5)


if __name__ == "__main__":
    sys.exit(main())
