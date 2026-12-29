"""Check the location and content of a visible reply in an isolated sample window."""
import contextlib
from dataclasses import dataclass
import json
import os
from pathlib import Path
import signal
import subprocess as sp
import sys
import tempfile
import time

import gi
gi.require_version("Atspi", "2.0")
from gi.repository import Atspi, Gio, GLib


@dataclass(frozen=True)
class Message:
    key: str
    author: str
    text: str

    def panel(self, selected=False):
        sender = "Your message" if self.key == "emoji" else self.author
        return sender + ", " + ("Selected\n" if selected else "") + self.text


ALICE = Message("alice", "Alice Cooper", "Thanks, see the list")
BOB = Message("bob", "Bob Marley", "The second pinned note about the rig")
EMOJI = Message("emoji", "Media Lab", "😀")
ROWS = (ALICE, BOB, EMOJI)
OPEN = "Open message menu"
REPLY = "Reply"


def configure():
    global exe, out, build
    build = os.environ["LABEL"]
    if build not in ("before", "after") or len(sys.argv) != 3:
        raise SystemExit(__doc__)
    exe = Path(sys.argv[1]).resolve(strict=True)
    out = Path(sys.argv[2]).resolve()
    out.mkdir(parents=True, exist_ok=True)
    if (out / "events.jsonl").exists():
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
    # Poll reads only. An action or keystroke must never be retried on a replaced tree.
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
def desktop(orca=False):
    wm = sp.Popen(["openbox", "--sm-disable"], stdout=sp.DEVNULL, stderr=sp.DEVNULL)
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        settings = [("IsEnabled", True), ("ScreenReaderEnabled", orca)]
        for prop, value in (settings if orca else reversed(settings)):
            bus.call_sync("org.a11y.Bus", "/org/a11y/bus", "org.freedesktop.DBus.Properties", "Set",
                          GLib.Variant("(ssv)", ("org.a11y.Status", prop, GLib.Variant("b", value))), None, 0, -1, None)
        Atspi.init()
        record("access", enabled=True, orca=orca, build=build)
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
def client(base, logname="response"):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("TG_QA_", "TG_OFFLINE_SEED_"))}
    for key in ("NO_AT_BRIDGE", "TG_MENU_COUNT", "LOOM_GPUI_DAMAGE"):
        env.pop(key, None)
    env.update(HOME=str(base), TG_ISOLATED_PROFILE="text-menu", TG_OFFLINE_SEED_MESSAGES="1",
               TG_OFFLINE_SEED_ONLINE="1", XDG_CONFIG_HOME=str(base / ".config"),
               XDG_CACHE_HOME=str(base / ".cache"), XDG_DATA_HOME=str(base / ".local/share"),
               LD_LIBRARY_PATH=str(exe.parent) + ":" + env.get("LD_LIBRARY_PATH", ""))
    cmd = [str(exe), "--sample", str(base / "sample"), "--root", str(base / "root"), "--day", "--size", "1160,800"]
    with (out / (logname + ".txt")).open("wb") as stream:
        proc = sp.Popen(cmd, stdin=sp.DEVNULL, stdout=stream, stderr=sp.STDOUT, env=env, start_new_session=True)
    try:
        w = wait(lambda: find_window(proc), "no Telegram window for sample PID", 55)
        time.sleep(4)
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


def keys(proc, *names):
    w = run("xdotool", "getactivewindow")
    if proc.poll() is not None or run("xdotool", "getwindowpid", w, optional=True) != str(proc.pid):
        raise RuntimeError("focus left the sample process")
    run("xdotool", "key", "--delay", "80", *names)


def snapshot(proc):
    if proc.poll() is not None:
        raise RuntimeError(f"Telegram exited with {proc.returncode}")
    nodes = []

    def visit(n, parent):
        role = n.get_role_name()
        component = n.get_component_iface()
        box = None
        if component:
            b = component.get_extents(Atspi.CoordType.WINDOW)
            box = [b.x, b.y, b.width, b.height]
        a = n.get_action_iface()
        names = [Atspi.Action.get_action_name(a, j) for j in range(Atspi.Action.get_n_actions(a))] if a else []
        text = n.get_text_iface() if role in ("entry", "text", "search box") else None
        value = Atspi.Text.get_text(text, 0, Atspi.Text.get_character_count(text))[:160] if text else None
        states = n.get_state_set()
        index = len(nodes)
        nodes.append(dict(name=(n.get_name() or "")[:192], role=role, parent=parent, box=box, actions=names,
                          focus=states.contains(Atspi.StateType.FOCUSED), checked=states.contains(Atspi.StateType.CHECKED),
                          value=value, _node=n))
        for j in range(n.get_child_count()):
            child = n.get_child_at_index(j)
            if child:
                visit(child, index)

    root = Atspi.get_desktop(0)
    for i in range(root.get_child_count()):
        app = root.get_child_at_index(i)
        if app and app.get_process_id() == proc.pid:
            app.clear_cache()
            visit(app, None)
            break
    return nodes


def scan(proc, predicate=bool, reason="empty accessibility tree", timeout=8):
    def read():
        nodes = snapshot(proc)
        if nodes and predicate(nodes):
            return nodes
    return wait(read, reason, timeout)


def capture(proc, w, label):
    ns = scan(proc)
    public = [{k: v for k, v in n.items() if k != "_node"} for n in ns]
    (out / (label + ".json")).write_text(json.dumps(public, ensure_ascii=False, indent=2), encoding="utf-8")
    run("import", "-silent", "-window", w, str(out / (label + "-main.png")))
    record("capture", label=label, menu=menu(ns), frames=[n["name"] for n in ns if n["role"] == "frame"])
    return ns


def press(nodes, description):
    if len(nodes) != 1 or nodes[0]["actions"] != ["click"]:
        raise RuntimeError(f"expected a single clickable {description}, found {len(nodes)}")
    ok = Atspi.Action.do_action(nodes[0]["_node"].get_action_iface(), 0)
    record("press", target=description, actions=nodes[0]["actions"], ok=ok)
    if not ok:
        raise RuntimeError("AT-SPI rejected " + description)


def named(ns, role, name):
    return [n for n in ns if n["role"] == role and n["name"] == name]


def panel_index(ns, msg, selected=False):
    title = msg.panel(selected)
    matches = [i for i, n in enumerate(ns) if n["role"] == "panel" and n["box"] and min(n["box"][2:]) > 0
               and (n["name"] == title or n["name"].startswith(title + "\n"))]
    return matches[0] if len(matches) == 1 else None


def children(ns, index):
    # Synthetic actions can have zero extents. Visibility belongs to their message panel.
    return [n for n in ns if n["parent"] == index] if index is not None else []


def row_action(proc, msg, action):
    ns = scan(proc, lambda ns: panel_index(ns, msg) is not None, "lost " + msg.panel())
    press(named(children(ns, panel_index(ns, msg)), "push button", action), msg.key + "/" + action)


def row_state(ns, mode="normal"):
    result = {}
    for msg in ROWS:
        index = panel_index(ns, msg, selected=mode == "selected" and msg == ALICE)
        if index is None:
            return None
        direct = children(ns, index)
        actions = [c["name"] for c in direct if c["name"] in (OPEN, REPLY)]
        expected = []
        if mode not in ("selecting", "selected"):
            if msg == EMOJI or build == "after":
                expected.append(OPEN)
            if mode != "editing":
                expected.append(REPLY)
        if sorted(actions) != sorted(expected):
            return None
        for action in actions:
            buttons = named(direct, "push button", action)
            if len(buttons) != 1 or buttons[0]["actions"] != ["click"]:
                return None
        result[msg.key] = [c["name"] for c in direct if c["name"]]
    return result


def check_rows(proc, phase, mode="normal"):
    ns = scan(proc, lambda ns: not menu(ns) and row_state(ns, mode), f"unexpected direct actions at {phase}")
    record("row-actions", phase=phase, mode=mode, children=row_state(ns, mode))
    return ns


def menu(ns):
    return [n["name"].lower().rstrip(".…") for n in ns if n["role"].startswith("menu item")]


def open_menu(proc, msg=None, required=("reply", "forward")):
    if msg is None:
        press(named(scan(proc), "push button", "More"), "header/More")
        required = ("edit",)
    else:
        row_action(proc, msg, OPEN)
    previous = None

    def settled(ns):
        nonlocal previous
        labels = menu(ns)
        ready = labels == previous and set(required) <= set(labels)
        previous = labels
        return ready

    time.sleep(.32)
    return scan(proc, settled, f"missing stable menu items {required}")


def menu_item(proc, name):
    press(named(scan(proc), "menu item", name), "menu/" + name)


def close_menu(proc):
    keys(proc, "Escape")
    scan(proc, lambda ns: not menu(ns) and panel_index(ns, ALICE) is not None, "menu stayed open")
    time.sleep(.35)


def reply_preview(ns, msg):
    title = "Reply to " + msg.author
    combined = named(ns, "push button", title + ". " + msg.text)
    labels = named(ns, "label", title) and named(ns, "label", msg.text)
    return bool(not menu(ns) and named(ns, "push button", "Discard") and (combined or labels))


def confirm_reply(proc, w, msg, source, label=None):
    scan(proc, lambda ns: reply_preview(ns, msg), "wrong reply author or quote for " + msg.key)
    time.sleep(.65)
    ns = capture(proc, w, label) if label else scan(proc)
    if not reply_preview(ns, msg):
        raise RuntimeError("reply preview changed after presentation")
    observed = [n["name"] for n in ns if n["role"] in ("label", "push button")
                and (n["name"].startswith("Reply to ") or n["name"] == msg.text)]
    record("reply", source=source, target=msg.key, author=msg.author, quote=msg.text, observed=observed)
    keys(proc, "Escape")

    def cleared(nodes):
        return (not menu(nodes) and named(nodes, "frame", "Message Lab")
                and not named(nodes, "push button", "Discard")
                and not any(n["role"] in ("label", "push button") and n["name"].startswith("Reply to ") for n in nodes)
                and row_state(nodes))

    scan(proc, cleared, "Escape did not clear the reply and restore Message Lab")
    record("reply-cancelled", source=source, target=msg.key)
    time.sleep(.4)


def navigate(proc):
    # The quick switcher can still be open when Return races its results.
    # Open the seeded conversation by its visible AT-SPI row, once.
    def seed(ns):
        prefix = f"Message Lab, {ALICE.author}, {ALICE.text}, "
        return [n for n in ns if n["role"] == "push button" and n["name"].startswith(prefix)
                and n["box"] and min(n["box"][2:]) > 0]

    ns = scan(proc, lambda ns: len(seed(ns)) == 1 and seed(ns)[0]["actions"] == ["click"],
              "missing clickable Message Lab seed with Alice's preview", 20)
    press(seed(ns), "chat-list/Message Lab")
    ns = scan(proc, lambda ns: len(named(ns, "frame", "Message Lab")) == 1
              and all(panel_index(ns, msg) is not None for msg in ROWS),
              "Message Lab did not expose all three visible rows", 25)
    record("conversation", frame="Message Lab", panels=[ns[panel_index(ns, msg)]["name"] for msg in ROWS])
    time.sleep(1.2)
    check_rows(proc, "loaded")



def pictures(proc, w, label):
    from PIL import Image, ImageStat
    nodes = capture(proc, w, label)
    run("import", "-silent", "-window", "root", str(out / (label + "-desktop.png")))
    local = Image.open(out / (label + "-main.png")).convert("RGB")
    assert local.height == 800
    extents={}
    for n in nodes:
        if n['name'] not in ('Send media', 'Reply to Alice Cooper', 'Discard', 'Thanks, see the list') or not n['box']:
            continue
        x,y,a,b = n['box']
        if x < 298 or a < 4 or b < 5 or y < 630:
            continue
        # Count actual ink at the extents reported by the accessibility service.
        stats = ImageStat.Stat(local.crop((x,y,x+a,y+b)))
        extents[n['name']]=[n['box'],round(max(stats.stddev),2),stats.extrema]
    record('geometry', label=label, size=local.size, target=extents, valid=reply_preview(nodes, ALICE))


if __name__ == "__main__":
    configure()
    assert os.geteuid() and os.environ['DISPLAY'].startswith(':')
    assert all(s.split(':')[0].strip() == 'lo' for s in Path('/proc/net/dev').read_text().splitlines()[2:])
    with desktop(), tempfile.TemporaryDirectory() as h, client(Path(h)) as (proc,w):
        try:
            navigate(proc)
            pictures(proc, w, "loaded")
            row_action(proc, ALICE, REPLY)
            scan(proc, lambda ns: reply_preview(ns, ALICE), "reply not found")
            time.sleep(.8)
            pictures(proc,w,"reply")
            time.sleep(3)
            pictures(proc,w,"rest")
            run("xdotool", "windowsize", "--sync", w, "1100", "800")
            time.sleep(1.3)
            pictures(proc,w,"resized")
            assert reply_preview(snapshot(proc),ALICE)
            record("passed", mode=os.getenv("TG_RUST_UI_PAGES","default"), build=build)
        except Exception as exc:
            record('failure', error=str(exc))
            if proc.poll() is None:
                with contextlib.suppress(Exception):
                    capture(proc, w, "exception")
            raise
