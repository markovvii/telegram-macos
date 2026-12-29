"""Find a wheel target in StockWheel's private Linux Stress Lab sample.

Call enable_accessibility() before Telegram starts in the Xvfb/dbus worker.
find_target returns X11 client coordinates. Neither function sends any input.
"""
import os
from pathlib import Path
import re
import time


def enable_accessibility():
    global Atspi, GLib
    import gi
    gi.require_version("Atspi", "2.0")
    from gi.repository import Atspi, Gio, GLib
    if not os.environ.get("DBUS_SESSION_BUS_ADDRESS") or not os.environ.get("DISPLAY"):
        raise RuntimeError("Private X11 and D-Bus session required")
    bus = Gio.bus_get_sync(Gio.BusType.SESSION)

    def call(method, args):
        return bus.call_sync("org.a11y.Bus", "/org/a11y/bus", "org.freedesktop.DBus.Properties",
                             method, args, None, 0, 5000, None)

    for prop, value in (("ScreenReaderEnabled", False), ("IsEnabled", True)):
        call("Set", GLib.Variant("(ssv)", ("org.a11y.Status", prop, GLib.Variant("b", value))))
    if not call("Get", GLib.Variant("(ss)", ("org.a11y.Status", "IsEnabled"))).unpack()[0]:
        raise RuntimeError("AT-SPI bus disabled")
    Atspi.init()


def _window(display, pid, wid, width, height):
    from Xlib import X, Xatom
    root = display.screen().root
    win = display.create_resource_object("window", wid)
    owner = win.get_full_property(display.intern_atom("_NET_WM_PID"), Xatom.CARDINAL)
    active = root.get_full_property(display.intern_atom("_NET_ACTIVE_WINDOW"), Xatom.WINDOW)
    size = win.get_geometry()
    pos = root.translate_coords(win, 0, 0)
    if (not owner or list(owner.value) != [pid] or not active or list(active.value) != [wid]
            or win.get_attributes().map_state != X.IsViewable or (size.width, size.height) != (width, height)
            or not 0 <= pos.x <= display.screen().width_in_pixels-width
            or not 0 <= pos.y <= display.screen().height_in_pixels-height):
        raise RuntimeError("Sample window lost focus, ownership, size or visibility")
    return pos.x, pos.y


def _nodes(pid, width, height):
    for _ in range(64):
        if not GLib.MainContext.default().iteration(False):
            break
    desktop = Atspi.get_desktop(0)
    if not desktop:
        return []
    apps = [app for i in range(desktop.get_child_count())
            if (app := desktop.get_child_at_index(i)) and app.get_process_id() == pid]
    if len(apps) != 1:
        return []
    app, = apps
    app.clear_cache()
    nodes = []

    def visit(node):
        role = node.get_role_name()
        comp = node.get_component_iface()
        if comp:
            b = comp.get_extents(Atspi.CoordType.WINDOW)
            box = max(0, b.x), max(0, b.y), min(width, b.x+b.width), min(height, b.y+b.height)
            if box[0] < box[2] and box[1] < box[3]:
                name = (node.get_name() or "")[:512]
                # Some bridges expose only the speaker in the group name and
                # keep the message value separate. Confirm the group by its own
                # actions, never by the sender's avatar or the chat preview.
                if role in ("panel", "group", "list item") and re.fullmatch(r"Station (?:[1-9]|1[0-2])", name):
                    if any((child := node.get_child_at_index(i)) and child.get_role_name() == "push button"
                           and child.get_name() in ("Reply", "Open message menu")
                           for i in range(node.get_child_count())):
                        role = "message with action"
                nodes.append((role, name, box))
            elif role in ("panel", "list item", "group"):
                return
        # Buttons include virtual, zero-sized actions. They cannot be targets.
        if role not in ("push button", "entry", "label", "text", "link", "radio button"):
            for i in range(node.get_child_count()):
                child = node.get_child_at_index(i)
                if child:
                    visit(child)

    visit(app)
    return nodes


def _locate(nodes, width, height):
    """Use only the foreground chat column and visible accessibility rectangles."""
    frames = [(name, box) for role, name, box in nodes if role == "frame"]
    if (len(frames) != 1 or frames[0][0] not in ("Stress Lab", "Telegram")
            or frames[0][1] != (0, 0, width, height)
            or any(role in ("dialog", "alert", "menu", "menu item") for role, _, _ in nodes)):
        return None
    editors = [b for role, name, b in nodes if role == "entry" and
               name.startswith(("Message in ", "Write a message"))]
    if len(editors) != 1:
        return None
    editor, = editors
    # Keep only the header button over the editor. The chat preview has the same prefix.
    titles = [b for role, name, b in nodes if role == "push button" and name.split(",")[0] == "Stress Lab"
              and b[0] < editor[2] and b[2] > editor[0] and b[3] < editor[1]]
    if len(titles) != 1:
        return None
    title, = titles
    bottom = min([editor[1]] + [b[1] for role, name, b in nodes if role == "push button"
                                and name in ("Send media", "Emoji", "Voice message") and b[1] > title[3]])
    choices = []
    for role, name, box in nodes:
        if role not in ("panel", "group", "list item", "paragraph", "text", "label", "message with action"):
            continue
        x0, y0, x1, y1 = box
        if x1 <= editor[0] or x0 >= editor[2] or y1 <= title[3] or y0 >= bottom:
            continue
        mark = re.search(r"(?<!\w)R\.(\d{3})(?!\d)", name)
        if mark:
            number = int(mark[1])
            if number not in (298, 299, 300):
                continue
            source = (0, number)
        elif "Orbit report" in name or "The station looks over the valley" in name:
            source = (1, 0)
        elif role == "message with action" and x0 <= title[0] and x1 >= editor[2]:
            source = (2, int(name.split()[-1]))
        else:
            continue
        top, end = max(y0, title[3]), min(y1, bottom)
        if end-top < 2 or x1-x0 < 2:
            continue
        x, y = (x0+x1)//2, (top+end)//2
        if not editor[0] < x < editor[2]:
            continue
        if any(r in ("push button", "entry", "link", "menu item") and a <= x < c and b <= y < d
               for r, _, (a, b, c, d) in nodes):
            continue
        clipped = top != y0 or end != y1
        choices.append((source[0], clipped, source[1], -(end-top), box, role, (x, y)))
    if not choices:
        return None
    chosen = min(choices)
    if chosen[0] == 2 and len({c[4] for c in choices if c[0] == 2}) < 2:
        return None
    return title, editor, chosen


def find_target(pid, wid, width, height):
    """Require two independent stable AT-SPI observations of this exact X11 window."""
    from Xlib import display
    pid, wid = int(pid), int(str(wid), 0)
    proc = Path("/proc", str(pid))
    args = (proc/"cmdline").read_bytes().split(b"\0")
    if (proc.stat().st_uid != os.getuid() or b"--sample" not in args or
            not any(args[i:i+4] == [b"--open", b"chat.screen", b"--peer", b"8597704992"]
                    for i in range(len(args)))):
        raise RuntimeError("Expected the isolated Stress Lab sample process")
    if "Atspi" not in globals():
        enable_accessibility()
    d = display.Display()
    previous = None
    deadline = time.monotonic()+10
    count = panels = 0
    try:
        while time.monotonic() < deadline:
            origin = _window(d, pid, wid, width, height)
            try:
                nodes = _nodes(pid, width, height)
                count = len(nodes)
                panels = sum(role == "panel" for role, _, _ in nodes)
                target = _locate(nodes, width, height)
            except GLib.Error:
                target = None
            if target and previous == (origin, target) and origin == _window(d, pid, wid, width, height):
                return target[-1][-1]
            previous = (origin, target)
            time.sleep(.15)
    finally:
        d.close()
    raise RuntimeError(f"No stable accessible history target (visible nodes={count}, panels={panels})")
