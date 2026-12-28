import argparse
import json
import os
from pathlib import Path
import re
import signal
import subprocess as sp
import sys
import tempfile
from time import monotonic, sleep


def wait(check, what, seconds=6):
    deadline = monotonic() + seconds
    while monotonic() < deadline:
        context = GLib.MainContext.default()
        for _ in range(32):
            if not context.iteration(False):
                break
        try:
            result = check()
            if result:
                return result
        except GLib.Error:
            pass
        sleep(0.055)
    raise RuntimeError(f"Timed out waiting for {what}")


def run(*command, optional=False):
    result = sp.run(command, capture_output=True, text=True, timeout=8)
    if result.returncode and not optional:
        raise RuntimeError(f"{command[0]} failed: {result.stderr.strip()}")
    return result.stdout.strip()


def walk(node):
    yield node
    for i in range(node.get_child_count()):
        child = node.get_child_at_index(i)
        if child:
            yield from walk(child)


def nodes(pid):
    desktop = Atspi.get_desktop(0)
    for i in range(desktop.get_child_count()):
        app = desktop.get_child_at_index(i)
        if app and app.get_process_id() == pid:
            app.clear_cache()
            yield from walk(app)
            return


def focused_input(pid):
    for node in nodes(pid):
        if node.get_role_name() in ("entry", "text", "search box") and node.get_state_set().contains(Atspi.StateType.FOCUSED):
            if node.get_text_iface():
                return node


def value(node):
    iface = node.get_text_iface()
    return Atspi.Text.get_text(iface, 0, Atspi.Text.get_character_count(iface))


def selected(node, text):
    if value(node) != text or Atspi.Text.get_n_selections(node.get_text_iface()) != 1:
        return False
    span = Atspi.Text.get_selection(node.get_text_iface(), 0)
    offsets = (span.start_offset, span.end_offset) if hasattr(span, "start_offset") else tuple(span)
    return offsets == (0, len(text))


def cpu_ticks(pid):
    fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    return int(fields[11]) + int(fields[12])


def trial(case, out, profile):
    started = monotonic()
    env = dict(os.environ, HOME=str(profile), TG_ISOLATED_PROFILE=f"qa-{case}",
               TG_OFFLINE_SEED_STORIES="1", TG_OFFLINE_SEED_MESSAGES="1")
    if args.plain:
        env.pop("TG_OFFLINE_SEED_STORIES")
        env["TG_OFFLINE_SEED_ONLINE"] = "1"
    if case != "normal":
        env["TG_QA_SLOW_DISCOVERY"] = "1"
    env["LD_LIBRARY_PATH"] = os.pathsep.join(filter(None,(str(args.program.parent),env.get("LD_LIBRARY_PATH"))))
    env["XDG_CONFIG_HOME"] = str(profile / ".config")
    env["XDG_CACHE_HOME"] = str(profile / ".cache")
    env["XDG_DATA_HOME"] = str(profile / ".local/share")
    env.pop("NO_AT_BRIDGE", None)
    sample = profile / "sample"
    sample.mkdir()
    log = profile / "telegram.log"
    with log.open("wb") as stream:
        app = sp.Popen([args.program, "--root", profile / "root", "--sample", sample, "--day"],
                       stdout=stream, stderr=sp.STDOUT, env=env, start_new_session=True)
    pid, window = app.pid, None

    def record(event, **details):
        item = dict(case=case, t=round(monotonic()-started, 3), event=event, **details)
        print(args.label, json.dumps(item), flush=True)
        with (out / "trace.jsonl").open("a") as f:
            print(json.dumps(item), file=f)

    def alive():
        if app.poll() is not None:
            raise RuntimeError(f"Telegram exited with status {app.returncode}")
        return True

    def client():
        alive()
        ids = run("xdotool", "search", "--onlyvisible", "--pid", str(pid), optional=True).split()
        if not ids:
            ids = run("xdotool", "search", "--onlyvisible", "--name", "^Telegram", optional=True).split()
        for wid in ids:
            owner = run("xdotool", "getwindowpid", wid, optional=True)
            if owner in ("", str(pid)) and run("xdotool", "getwindowname", wid, optional=True).startswith("Telegram"):
                return wid

    def title():
        alive()
        return run("xdotool", "getwindowname", window)

    def keys(*names):
        alive()
        if run("xdotool", "getactivewindow") != window:
            raise RuntimeError("The sample window lost focus")
        record("keys", keys=list(names))
        run("xdotool", "key", "--delay", "28", *names)

    def shot(name):
        alive()
        run("import", "-silent", "-window", window, str(out / f"{name}.png"))

    def idle(where):
        start, ticks = monotonic(), cpu_ticks(pid)
        intervals = []
        while monotonic() - start < args.idle:
            at, old = monotonic(), cpu_ticks(pid)
            sleep(min(10,max(0, args.idle-(at-start))))
            alive()
            duration = monotonic()-at
            if duration > 0.1:
                intervals.append(round((cpu_ticks(pid)-old)*100 / os.sysconf("SC_CLK_TCK") / duration, 2))
        elapsed = monotonic()-start
        percent = (cpu_ticks(pid)-ticks)*100 / os.sysconf("SC_CLK_TCK") / elapsed
        record("idle", where=where, cpu_percent_one_core=round(percent, 2), seconds=round(elapsed, 2), parts=intervals)

    def read(text):
        def matches():
            nonlocal field
            alive()
            if value(field) == text:
                return True
            latest = focused_input(pid)
            if latest is not None:
                field = latest
            return value(field) == text
        wait(matches, f"field value {text!r}")
        record("field", text=text, title=title())

    term = "alice" if args.plain else "lydia"
    person = "Alice Cooper" if args.plain else "Lydia"

    def row():
        return next((n.get_name() for n in nodes(pid) if n.get_role_name() in ("button", "push button")
                     and re.search(r"\b" + person + "$", n.get_name() or "")), None)

    def select(text):
        if case in ("edit", "cut"):
            if not Atspi.Text.add_selection(field.get_text_iface(), 0, len(text)):
                raise RuntimeError("AT-SPI refused full text selection")
        else:
            keys("ctrl+a")
        wait(lambda: selected(field, text), f"full selection of {text!r}", 1.1)
        record("selected", text=text, method="AT-SPI" if case in ("edit", "cut") else "Ctrl+A")

    def opened():
        return re.search(r"\b" + person + r"\b", title())

    try:
        record("launch", pid=pid, delay=0 if case == "normal" else args.delay)
        window = wait(client, "Telegram window", 50)
        wait(lambda: alive() and b"OfflineAccountSeed: switched" in log.read_bytes(), "offline account", 55)
        sleep(1.5)
        run("xdotool", "windowactivate", "--sync", window)
        record("screen", entries=[(n.get_role_name(), n.get_name()[:80]) for n in nodes(pid) if n.get_name()][:27])
        keys("Escape")
        sleep(.8)
        initial = title()
        keys("ctrl+k")
        field = wait(lambda: focused_input(pid), "focused Quick Search field", 15)
        read("")
        record("focus", role=field.get_role_name(), label=field.get_name())
        shot("initial")
        first = monotonic()
        keys(*term)
        read(term)
        if case == "normal":
            record("ready", button=wait(row, person + " button"))
            shot("ready")
        elif row():
            raise RuntimeError("Lydia was already listed before the delayed test")
        else:
            record("not-listed", text=term)
        if case != "noenter":
            keys("Return")
        if case in ("clear", "edit", "cut", "erase"):
            if case == "erase":
                keys(*(["BackSpace"]*5))
            else:
                select(term)
                keys("x" if case == "edit" else "ctrl+x")
            read("x" if case == "edit" else "")
            shot("changed")
            if case == "edit":
                select("x")
            keys(*term)
        if case != "normal":
            read(term)
            elapsed = monotonic()-first
            if elapsed >= args.delay or title() != initial or row():
                raise RuntimeError("Input did not finish in the pending-results interval")
            record("pending", elapsed=round(elapsed, 3))
            shot("pending")
            sleep(args.delay+1)
        if case in ("normal", "pending"):
            wait(opened, person + " as the active chat")
        sleep(0.45)
        if opened():
            outcome = "chat"
        elif title() == initial:
            record("ready", button=wait(row, person + " button"))
            read(term)
            outcome = "search"
        else:
            raise RuntimeError(f"Unexpected chat title {title()!r}")
        record("result", outcome=outcome, title=title())
        shot("result")
        if outcome == "search":
            sleep(.4)
            if opened() or not row():
                raise RuntimeError("The result changed after the first stable frame")
        if case == "normal" and outcome == "chat" and args.idle:
            sleep(3)
            shot("chat")
            idle("chat")
            shot("after-minute")
            run("xdotool", "windowminimize", "--sync", window)
            wait(lambda: window not in run("xdotool", "search", "--onlyvisible", "--pid", str(pid), optional=True).split(), "minimised window")
            sleep(3)
            idle("minimised")
        if outcome == "search":
            keys("Return")
            wait(opened, person + " after a fresh Return")
            record("confirmed", title=title())
        expected = {"normal": "chat", "pending": "chat", "noenter": "search"}.get(case, args.expect)
        if expected and outcome != expected:
            raise RuntimeError(f"Expected {expected}, observed {outcome}")
    except Exception as exc:
        record("error", reason=str(exc))
        if app.poll() is None:
            record("window", windows=run("xdotool", "search", "--onlyvisible", "--name", ".", "getwindowname", "%@", optional=True).splitlines()[:8])
        if window and app.poll() is None:
            try:
                shot("error")
                record("tree", entries=[(n.get_role_name(), n.get_name()) for n in nodes(pid)][:100])
            except (GLib.Error, RuntimeError):
                pass
        lines = log.read_text(errors="replace").splitlines()
        for line in (lines[:5] + lines[-16:]):
            print(case, line[:240], file=sys.stderr)
        raise
    finally:
        if app.poll() is None:
            os.killpg(pid, signal.SIGTERM)
            try:
                app.wait(3)
            except sp.TimeoutExpired:
                os.killpg(pid, signal.SIGKILL)
                app.wait()


def session():
    bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    bus.call_sync("org.a11y.Bus", "/org/a11y/bus", "org.freedesktop.DBus.Properties", "Set",
                  GLib.Variant("(ssv)", ("org.a11y.Status", "IsEnabled", GLib.Variant("b", True))), None, 0, -1, None)
    Atspi.init()
    wm = sp.Popen(["openbox", "--sm-disable"], stdout=sp.DEVNULL)
    failed = []
    try:
        for case in args.cases:
            out = args.out / args.label / case
            out.mkdir(parents=True, exist_ok=False)
            with tempfile.TemporaryDirectory() as profile:
                try:
                    trial(case, out, Path(profile))
                except Exception as error:
                    failed.append(case)
                    print(case, error, file=sys.stderr, flush=True)
    finally:
        wm.terminate()
        wm.wait(5)
    if failed:
        raise SystemExit("Failed: " + ", ".join(failed))


def launch():
    blocked = ("DISPLAY", "XAUTHORITY", "WAYLAND_DISPLAY", "AT_SPI_BUS_ADDRESS", "NO_AT_BRIDGE", "TG_QA_SLOW_DISCOVERY")
    env = {k:v for k,v in os.environ.items() if k not in blocked and not k.startswith(("XDG_", "DBUS_", "TG_OFFLINE_SEED"))}
    with tempfile.TemporaryDirectory() as home:
        env.update(HOME=home, XDG_RUNTIME_DIR=home, XDG_SESSION_TYPE="x11", LC_ALL="C.UTF-8", QA_XVFB_CHILD="1")
        return sp.call(["xvfb-run", "-a", "-s", "-screen 0 1280x900x24 -nolisten tcp",
                        "dbus-run-session", "--", "/usr/bin/python3", "-B", *sys.argv], env=env)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("program", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--label", required=True)
    parser.add_argument("--plain", action="store_true")
    parser.add_argument("--delay", type=float, default=3)
    parser.add_argument("--idle", type=int, default=0)
    parser.add_argument("--expect", choices=["chat", "search"])
    parser.add_argument("--cases", nargs="+", choices="normal pending noenter clear edit cut erase".split(),
                        default="normal pending noenter clear edit".split())
    args = parser.parse_args()
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", args.label):
        parser.error("Use a single folder name for --label")
    args.program = args.program.resolve(strict=True)
    if not os.environ.get("QA_XVFB_CHILD"):
        sys.exit(launch())
    import gi
    gi.require_version("Atspi", "2.0")
    from gi.repository import Atspi, Gio, GLib
    session()
