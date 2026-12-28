"""LABEL=before|after /usr/bin/python3 -Bu profile.py <Telegram> <fresh output dir>

Only for a dedicated Linux Xvfb and session bus. No credentials or existing profile.
"""
import contextlib
import json
import os
from pathlib import Path
import re
import signal
import subprocess as sp
import sys
import tempfile
import time

import gi
gi.require_version("Atspi", "2.0")
from gi.repository import Atspi, Gio, GLib


FIELD_ROLES = ("entry", "text", "search box", "multi-line text")
FIELDS = ("First Name", "Last Name", "A few words about you")
INITIAL = ("Media", "Lab", "")
MARKS = ("qx", "qy", "qz")
ROUTES = ("TG_RUST_KEYS", "TG_RUST_UI_PAGES", "TG_RUST_UI", "TG_RUST_ONLY", "TG_LOOM_SWIFT_OFF")


def configure():
    global exe, out, build
    build = os.environ.get("LABEL")
    if build not in ("before", "after") or len(sys.argv) != 3:
        raise SystemExit(__doc__)
    if not re.fullmatch(r":\d+(?:\.\d+)?", os.environ.get("DISPLAY", "")):
        raise SystemExit("Use a private local Xvfb display")
    exe = Path(sys.argv[1]).resolve(strict=True)
    out = Path(sys.argv[2]).resolve()
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        raise RuntimeError("Use a new output directory for each run")


def record(event, **details):
    line = json.dumps(dict(at=time.time_ns() // 1000, event=event, **details), ensure_ascii=False)
    with (out / "events.jsonl").open("a", encoding="utf-8") as f:
        print(line, file=f)
    print(line[:620], flush=True)


def run(*cmd, optional=False):
    p = sp.run(cmd, capture_output=True, text=True, timeout=10)
    if p.returncode and not optional:
        raise RuntimeError((cmd, p.stderr[:200]))
    return p.stdout.strip()


def wait(read, reason, timeout=8):
    deadline = time.monotonic() + timeout
    error = None
    while time.monotonic() < deadline:
        for _ in range(48):
            if not GLib.MainContext.default().iteration(False):
                break
        try:
            answer = read()
            if answer:
                return answer
        except GLib.Error as exc:
            error = exc
        time.sleep(.09)
    raise RuntimeError(reason) from error


@contextlib.contextmanager
def desktop():
    wm = sp.Popen(["openbox", "--sm-disable"], stdout=sp.DEVNULL, stderr=sp.DEVNULL)
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        for prop, value in (("ScreenReaderEnabled", False), ("IsEnabled", True)):
            bus.call_sync("org.a11y.Bus", "/org/a11y/bus", "org.freedesktop.DBus.Properties", "Set",
                          GLib.Variant("(ssv)", ("org.a11y.Status", prop, GLib.Variant("b", value))), None, 0, -1, None)
        Atspi.init()
        record("access", enabled=True, build=build)
        yield
    finally:
        wm.terminate()
        wm.wait(5)


def find_window(proc):
    if proc.poll() is not None:
        raise RuntimeError(f"sample exited with {proc.returncode}")
    for w in run("xdotool", "search", "--onlyvisible", "--name", "^Telegram", optional=True).split():
        if run("xdotool", "getwindowpid", w, optional=True) == str(proc.pid):
            return w


@contextlib.contextmanager
def client(base):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("TG_", "LOOM_")) or k in ROUTES}
    for key in ("NO_AT_BRIDGE", "WAYLAND_DISPLAY", "AT_SPI_BUS_ADDRESS"):
        env.pop(key, None)
    env.update(HOME=str(base), TG_ISOLATED_PROFILE="profile-" + os.urandom(4).hex(),
               TG_OFFLINE_SEED_MESSAGES="1", TG_OFFLINE_SEED_ONLINE="1", LC_ALL="C.UTF-8",
               XDG_CONFIG_HOME=str(base / ".config"), XDG_CACHE_HOME=str(base / ".cache"),
               XDG_DATA_HOME=str(base / ".local/share"), XDG_SESSION_TYPE="x11",
               LD_LIBRARY_PATH=os.pathsep.join(filter(None, [str(exe.parent), env.get("LD_LIBRARY_PATH")])),
               TG_RUST_UI_FALLBACK=str(out / "fallback.tsv"))
    (out / "fallback.tsv").touch()
    record("route-options", settings={k: env.get(k) for k in ROUTES}, verbose=True)
    cmd = [str(exe), "--sample", str(base / "sample"), "--root", str(base / "root"),
           "--day", "--size", "1160,800", "--verbose"]
    with (out / "response.txt").open("wb") as stream:
        proc = sp.Popen(cmd, stdin=sp.DEVNULL, stdout=stream, stderr=sp.STDOUT, env=env, start_new_session=True)
    try:
        w = wait(lambda: find_window(proc), "no Telegram window for sample PID", 55)
        time.sleep(2)
        run("xdotool", "windowactivate", "--sync", w)
        record("open", window=w, pid=proc.pid, geometry=run("xdotool", "getwindowgeometry", "--shell", w))
        yield proc, w
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGTERM)
            try:
                proc.wait(4)
            except sp.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait(5)


def active(proc, w):
    if (proc.poll() is not None or run("xdotool", "getactivewindow") != w or
            run("xdotool", "getwindowpid", w, optional=True) != str(proc.pid)):
        raise RuntimeError("main sample window lost focus")


def keys(proc, w, *names):
    active(proc, w)
    record("key", keys=names)
    run("xdotool", "key", "--delay", "90", *names)


def snapshot(proc):
    if proc.poll() is not None:
        raise RuntimeError(f"Telegram exited with {proc.returncode}")
    nodes = []

    def visit(n, parent):
        n.clear_cache()
        role = n.get_role_name()
        component = n.get_component_iface()
        box = None
        if component:
            b = component.get_extents(Atspi.CoordType.WINDOW)
            box = [b.x, b.y, b.width, b.height]
        a = n.get_action_iface()
        names = [Atspi.Action.get_action_name(a, j) for j in range(Atspi.Action.get_n_actions(a))] if a else []
        text = n.get_text_iface() if role in FIELD_ROLES else None
        value = caret = None
        if text:
            with contextlib.suppress(GLib.Error):
                value = (Atspi.Text.get_text(text, 0, Atspi.Text.get_character_count(text)) or "")[:160]
                caret = Atspi.Text.get_caret_offset(text)
        states = n.get_state_set()
        index = len(nodes)
        nodes.append(dict(name=(n.get_name() or "")[:192], role=role, parent=parent, box=box, actions=names,
                          focus=states.contains(Atspi.StateType.FOCUSED), checked=states.contains(Atspi.StateType.CHECKED),
                          value=value, caret=caret, _node=n))
        for j in range(n.get_child_count()):
            child = n.get_child_at_index(j)
            if child:
                visit(child, index)

    root = Atspi.get_desktop(0)
    for i in range(root.get_child_count()):
        app = root.get_child_at_index(i)
        if app and app.get_process_id() == proc.pid:
            visit(app, None)
            break
    return nodes


def scan(proc, predicate=bool, reason="empty accessibility tree", timeout=8):
    def read():
        nodes = snapshot(proc)
        if nodes and predicate(nodes):
            return nodes
    return wait(read, reason, timeout)


def visible(n):
    return n["box"] and min(n["box"][2:]) > 0


def unique(nodes, role, name):
    hits = [n for n in nodes if n["role"] == role and n["name"] == name and visible(n)]
    return hits[0] if len(hits) == 1 else None


def press(proc, w, node):
    if not node or node["actions"].count("click") != 1:
        raise RuntimeError("no unique AT-SPI click target")
    active(proc, w)
    ok = Atspi.Action.do_action(node["_node"].get_action_iface(), node["actions"].index("click"))
    record("press", role=node["role"], target=node["name"], ok=ok)
    if not ok:
        raise RuntimeError("AT-SPI click rejected")


def form(nodes):
    if not unique(nodes, "push button", "Done"):
        return
    entries = [n for n in nodes if n["role"] in FIELD_ROLES and visible(n)]
    fields = []
    for label in FIELDS:
        hits = [n for n in entries if n["name"].casefold() == label.casefold()]
        if len(hits) != 1:
            return
        fields.append(hits[0])
    return fields


def ready(nodes, values, target):
    fields = form(nodes)
    return bool(fields and tuple(n["value"] for n in fields) == tuple(values)
                and [n for n in nodes if n["focus"] and n["role"] in FIELD_ROLES] == [fields[target]])


def info(nodes):
    return [{k: n[k] for k in ("name", "role", "value", "caret", "focus")} for n in nodes
            if n["focus"] or n["role"] in FIELD_ROLES]


def capture(proc, w, label, diagnosing=False):
    nodes = []
    try:
        nodes = scan(proc, timeout=1 if diagnosing else 7)
    finally:
        public = [{k: v for k, v in n.items() if k != "_node"} for n in nodes]
        (out / (label + ".json")).write_text(json.dumps(public, ensure_ascii=False, indent=2), encoding="utf-8")
        record("capture", label=label, fields=info(nodes), frames=[n["name"] for n in nodes if n["role"] == "frame"],
               fallbackLines=len((out / "fallback.tsv").read_bytes().splitlines()))
        if proc.poll() is None and run("xdotool", "getwindowpid", w, optional=True) == str(proc.pid):
            run("import", "-silent", "-window", w, str(out / (label + "-main.png")))
            other = run("xdotool", "getactivewindow", optional=True)
            if other and other != w and run("xdotool", "getwindowpid", other, optional=True) == str(proc.pid):
                run("import", "-silent", "-window", other, str(out / (label + "-dialog.png")))
    return nodes


def read_trace():
    sessions = []
    expected = [s + m for s, m in zip(INITIAL, MARKS)]
    for line in (out / "response.txt").read_text(errors="replace").splitlines():
        match = re.search(r'LoomDesktop: field (\d+) "([^"]*)" selection (\d+)\.\.(\d+) marked ', line)
        if not match or match[2] not in expected:
            continue
        session = int(match[1])
        owner = "swift" if 0 < session < 65536 else "rust" if 2**32-65536 < session < 2**32 else "unknown"
        sessions.append(dict(field=FIELDS[expected.index(match[2])], session=session, ownerHint=owner,
                             anchor=int(match[3]), caret=int(match[4])))
    fallback = (out / "fallback.tsv").read_text(errors="replace").splitlines()
    record("field-trace", published=sessions, profileFallback=[s for s in fallback if "EditAccount.Title" in s])


def navigate(proc, w):
    def seeded(ns):
        return (unique(ns, "radio button", "Settings")
                and any(n["role"] == "push button" and n["name"].startswith(
                    "Message Lab, Alice Cooper, Thanks, see the list, ") and visible(n) for n in ns)
                and b"OfflineAccountSeed: switched to the offline account" in (out / "response.txt").read_bytes())

    scan(proc, seeded, "missing offline Message Lab or Settings tab", 30)
    time.sleep(.65)
    ns = capture(proc, w, "start")
    if not seeded(ns):
        raise RuntimeError("offline seed changed before activation")
    press(proc, w, unique(ns, "radio button", "Settings"))

    def editing(ns):
        tab = unique(ns, "radio button", "Settings")
        return tab and tab["checked"] and unique(ns, "push button", "Edit Profile")

    scan(proc, editing, "Settings did not expose Edit Profile", 15)
    time.sleep(.6)
    ns = capture(proc, w, "settings")
    press(proc, w, editing(ns))
    scan(proc, form, "expected First Name, Last Name, Bio and Done in the standard profile editor", 18)
    time.sleep(.65)
    ns = capture(proc, w, "edit")
    fields = form(ns)
    if not fields or any(n["value"] not in (None, value) for n, value in zip(fields, INITIAL)):
        raise RuntimeError("unexpected editor or initial values")


def exercise(proc, w):
    navigate(proc, w)
    values = list(INITIAL)
    for i, stage in enumerate(("first", "last", "bio")):
        fields = form(scan(proc, form, "lost profile editor"))
        target = fields[i]
        active(proc, w)
        ok = target["_node"].get_component_iface().grab_focus()
        record("request-focus", name=target["name"], accepted=ok, alreadyFocused=target["focus"])
        scan(proc, lambda ns: ready(ns, values, i), f"{stage}: focus or previous drafts not confirmed")
        time.sleep(.35)
        ns = capture(proc, w, "focus-" + stage)
        if not ready(ns, values, i):
            raise RuntimeError(stage + ": unstable field before input")
        keys(proc, w, "End", *MARKS[i])
        values[i] += MARKS[i]
        scan(proc, lambda ns: ready(ns, values, i), f"{stage}: unexpected text, focus or neighboring fields")
        time.sleep(.4)
        ns = capture(proc, w, stage)
        if not ready(ns, values, i):
            raise RuntimeError(stage + ": field changed after input")
        record("input", name=FIELDS[i], values=values, caret=form(ns)[i]["caret"])

    keys(proc, w, "Escape")
    time.sleep(1)
    ns = capture(proc, w, "escape")
    prompts = [n["name"] for n in ns if "discard" in n["name"].lower() or "unsaved" in n["name"].lower()]
    fields = form(ns)
    record("escape", formVisible=bool(fields), prompts=prompts, fields=info(ns))
    if not prompts and fields and fields[-1]["focus"]:
        raise RuntimeError("Escape left Bio focused without a visible prompt")
    record("success", build=build, verifiedFields=FIELDS)


if __name__ == "__main__":
    configure()
    with desktop(), tempfile.TemporaryDirectory(prefix="peer-profile-") as home:
        try:
            with client(Path(home)) as (proc, w):
                try:
                    exercise(proc, w)
                except Exception:
                    if proc.poll() is None:
                        with contextlib.suppress(Exception):
                            capture(proc, w, "exception", diagnosing=True)
                    raise
        except Exception as exc:
            record("failure", error=str(exc))
            sys.exit(1)
        finally:
            if (out / "response.txt").exists():
                read_trace()
