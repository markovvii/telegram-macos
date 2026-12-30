#!/usr/bin/python3
"""Probe Telegram's real two-pane divider in a private Linux Xvfb session.

python3 -Bu DividerPointer.py SOURCE TELEGRAM NEW_OUTPUT [--normal] [--only plain|shift]
Use FixedSeek.py and Capture.py alongside this file, under unshare --net.
--only picks the first modifier. Each profile always checks both modifiers.
"""
import contextlib
import ctypes as C
import hashlib
import json
import os
from pathlib import Path
import sys
import time

sys.dont_write_bytecode = True
import FixedSeek as f
from Capture import check

cap = f.cap
NAMES = {
    "horizontal": "ew-resize sb_h_double_arrow col-resize size_hor h_double_arrow split_h",
    "arrow": "left_ptr default arrow top_left_arrow",
    "hand": "pointer hand2 hand1 pointing_hand",
    "text": "text xterm",
    "vertical": "ns-resize sb_v_double_arrow row-resize",
}


class Actual(C.Structure):
    _fields_ = ([("x", C.c_short), ("y", C.c_short)] +
                [(k, C.c_ushort) for k in ("w", "h", "hx", "hy")] +
                [("serial", C.c_ulong), ("pixels", C.POINTER(C.c_ulong)),
                 ("atom", C.c_ulong), ("name", C.c_char_p)])


class Reference(C.Structure):
    _fields_ = ([(k, C.c_uint32) for k in ("version", "size", "w", "h", "hx", "hy", "delay")] +
                [("pixels", C.POINTER(C.c_uint32))])


def image(c):
    check(0 < c.w <= 256 and 0 < c.h <= 256 and c.pixels, "Invalid cursor image")
    # XFixes uses unsigned long per pixel even on 64-bit X11. Xcursor uses CARD32.
    raw = bytes((C.c_uint32 * (c.w*c.h))(*c.pixels[:c.w*c.h]))
    return (c.w, c.h, c.hx, c.hy, hashlib.sha256(raw).hexdigest()), raw


class Cursors:
    def __init__(self, out, info):
        x, fix, lib = C.CDLL("libX11.so.6"), C.CDLL("libXfixes.so.3"), C.CDLL("libXcursor.so.1")
        ptr, integer, string = C.c_void_p, C.c_int, C.c_char_p
        def bind(fn, result, *args):
            fn.argtypes, fn.restype = args, result
            return fn
        self.read = bind(fix.XFixesGetCursorImage, C.POINTER(Actual), ptr)
        self.free = bind(x.XFree, integer, ptr)
        self.close = bind(x.XCloseDisplay, integer, ptr)
        self.d = bind(x.XOpenDisplay, ptr, string)(None)
        check(self.d, "Cannot open the private X display")
        version = bind(fix.XFixesQueryVersion, integer, ptr, C.POINTER(integer), C.POINTER(integer))
        major, minor = integer(5), integer(0)
        check(version(self.d, C.byref(major), C.byref(minor)) and major.value >= 2, "XFixes 2 required")
        load = bind(lib.XcursorLibraryLoadImage, C.POINTER(Reference), string, string, integer)
        destroy = bind(lib.XcursorImageDestroy, None, C.POINTER(Reference))
        size = bind(lib.XcursorGetDefaultSize, integer, ptr)(self.d)
        theme = bind(lib.XcursorGetTheme, string, ptr)(self.d)
        self.out, self.refs, self.seen = out, {}, {}
        self.ids = info["cursors"] = {}
        info["xfixes"] = [major.value, minor.value]
        for kind, aliases in NAMES.items():
            for name in aliases.split():
                for n in {size, 16, 20, 24, 28, 32, 48, 64}:
                    ref = load(name.encode(), theme, n)
                    if ref:
                        try:
                            self.refs.setdefault(image(ref.contents)[0], set()).add(kind)
                        finally:
                            destroy(ref)

    def sample(self, pointer):
        cursor = self.read(self.d)
        check(cursor, "Missing XFixes cursor")
        try:
            c = cursor.contents
            check((c.x, c.y) == (pointer.root_x, pointer.root_y), "Cursor moved during sampling")
            code, raw = image(c)
            name = (c.name or b"").decode("ascii", "ignore") if c.atom else ""
            if (code, name) not in self.seen:
                from PIL import Image
                label = "cursor-" + str(len(self.seen))
                self.seen[code, name] = label
                kinds = self.refs.get(code, set())
                named = {kind for kind, names in NAMES.items() if name in names.split()}
                match = kinds | named
                self.ids[label] = dict(size=code[:2], hotspot=code[2:4], sha256=code[4],
                                       name=name if named else None, matches=sorted(kinds),
                                       kind=next(iter(match)) if len(match) == 1 else "unknown")
                Image.frombytes("RGBA", (c.w, c.h), raw, "raw", "BGRA").save(self.out/(label+".png"))
            return self.seen[code, name], c.serial
        finally:
            self.free(cursor)


def geometry(nodes, size):
    # SplitLayout.loom hides "handle" from accessibility. Its centre is the
    # trailing edge of the leading pane (rust/motion/src/split/columns.rs).
    width, height = size
    rows = []
    for peer in ("Stress Channel", "Stress Lab"):
        boxes = [b for role, name, b in nodes if role == "push button" and b[0] == 0
                 and name.startswith(peer + ",")]
        if len(boxes) != 1:
            return
        rows.append(boxes[0])
    a, b = sorted(rows, key=lambda r: r[1])
    edge = a[2]
    if b[2] != edge or a[1]+a[3] != b[1] or not edge < width/2:
        return
    headers = [r for role, name, r in nodes if role == "push button" and r[0] >= edge
               and (name == "Stress Lab" or name.startswith("Stress Lab,"))]
    panels = [r for role, _, r in nodes if role == "panel" and r[0] == edge and r[0]+r[2] == width]
    if len(headers) != 1 or not panels:
        return
    top = b[1]+b[3]
    bottom = min((r[1] for _, _, r in nodes if r[0] < edge and r[1] >= top), default=height)
    if bottom-top < b[3]:
        return
    # Choose the blank area below both rows and above the tab strip.
    mid = (top+bottom)//2
    return dict(rows=[a, b], header=headers[0], history_edge=panels[0][0],
                outside=(edge//2, mid), handle=(edge, mid), again=(edge, (top+mid)//2))


def inspect(q):
    for _ in range(64):
        if not f.GLib.MainContext.default().iteration(False):
            break
    desktop = f.Atspi.get_desktop(0)
    nodes = []
    def visit(a):
        role = a.get_role_name()
        iface = a.get_component_iface()
        if iface:
            b = iface.get_extents(f.Atspi.CoordType.WINDOW)
            if b.x >= 0 and b.y >= 0 and b.width > 0 and b.height > 0:
                nodes.append((role, (a.get_name() or "") if role == "push button" else "",
                              (b.x, b.y, b.width, b.height)))
        for i in range(a.get_child_count()):
            child = a.get_child_at_index(i)
            if child:
                visit(child)
    for i in range(desktop.get_child_count()):
        app = desktop.get_child_at_index(i)
        if app and app.get_process_id() == q.child.pid:
            app.clear_cache()
            visit(app)
    q.info["button_bounds"] = [b for role, _, b in nodes if role == "push button"][:24]
    return geometry(nodes, cap.SIZE)


def active(q):
    check(q.win.sized() and cap.command("xdotool", "getactivewindow") == q.wid,
          "Private sample lost focus or changed size")
    return q.surface()


@contextlib.contextmanager
def modifier(q, shift):
    from Xlib import XK
    from Xlib.ext import xtest
    active(q)
    d, x = q.win.d, q.win.x
    key = d.keysym_to_keycode(XK.string_to_keysym("Shift_L"))
    check(key > 0 and q.win.win.query_pointer().mask == 0, "Unexpected input state")
    try:
        if shift:
            xtest.fake_input(d, x.KeyPress, key)
            d.sync()
        yield
    finally:
        if shift:
            xtest.fake_input(d, x.KeyRelease, key)
            d.sync()
        check(q.win.win.query_pointer().mask == 0, "Shift did not release")


def probe(q, cursors, layout, mode):
    shifted = mode == "shift"
    def read(label, target, on_edge, move=True):
        view = active(q)
        if move:
            q.hover(target)
        trace = []
        start = time.monotonic()
        for delay in (.05, .18, .32):
            time.sleep(max(0, start+delay-time.monotonic()))
            p = view.query_pointer()
            check(p.same_screen and (p.win_x, p.win_y) == target and p.mask == int(shifted),
                  "Unexpected pointer, button, or modifier")
            code, serial = cursors.sample(p)
            trace.append((round(1000*(time.monotonic()-start)), code, serial))
        q.events.append(dict(mode=mode, step=label, window=target, root=[p.root_x, p.root_y],
                             mask=p.mask, samples=trace))
        stable = trace[-1][1] == trace[-2][1]
        kind = cursors.ids[code]["kind"]
        return code, stable and (kind == "horizontal" if on_edge else kind != "horizontal")

    away = layout["outside"]
    active(q)
    q.hover(away)
    time.sleep(.25)
    with modifier(q, shifted):
        base, ready = read("parked", away, False, False)
        first, entered = read("enter", layout["handle"], True)
        left, exited = read("leave", away, False)
        again, returned = read("return", layout["again"], True)
        last, restored = read("leave again", away, False)
    result = dict(ready=ready, entered=entered, exited=exited and left == base,
                  returned=returned and first == again, restored=restored and last == base)
    result["passed"] = all(result.values()) and cursors.ids[first]["sha256"] != cursors.ids[base]["sha256"]
    return result


def measure(q):
    previous = None
    def stable():
        nonlocal previous
        active(q)
        try:
            now = inspect(q)
        except f.GLib.Error:
            now = None
        same = previous == now
        previous = now
        return now if same else None
    layout = cap.wait_until(stable, "No stable two-pane Stress Lab tree", timeout=15)
    q.info["geometry"] = layout
    q.picture("split")
    cursor = Cursors(q.out, q.info)
    try:
        order = ["plain", "shift"]
        if q.info["kind"] == "shift":
            order.reverse()
        q.info["trial_order"] = order
        trials = q.info["trials"] = {}
        for mode in order:
            trials[mode] = probe(q, cursor, layout, mode)
            check(stable() == layout, "Split changed during hover")
        passed = [name for name in order if trials[name]["passed"]]
        q.info["comparison"] = ("neither", "only_"+"".join(passed), "both")[len(passed)]
        check(len(passed) == 2, "Unconfirmed horizontal resize cursor or failed restoration")
    finally:
        cursor.close(cursor.d)


def one(spec):
    cache, app, out = Path.home(), Path(spec["app"]), Path(spec["out"])
    kind, seed = spec["kind"], Path(spec["seed"])
    check(Path.cwd() == cache and cache.name == "run-"+kind and kind in f.CASES
          and seed == cache/"input" and os.environ.get("DISPLAY"), "Expected private Xvfb")
    os.environ["STRESS_CHAT_CACHE"] = str(cache)
    launcher = cap.load_tools(spec["source"])
    launcher.SEED = seed
    info = dict(kind=kind, rust_only=spec["strict"], media=f.validate(seed, "video"), errors=[])
    count = len(f.messages("video"))
    log = cache/"app.log"
    with cap.process(["openbox", "--sm-disable"]):
        cap.wait_until(lambda: "window id #" in cap.command("xprop", "-root", "_NET_SUPPORTING_WM_CHECK"), "WM start")
        f.enable()
        args = f.argparse.Namespace(channel=False, count=count, night=False, action="check")
        profile, home, peer, env = launcher.isolated(args, 0)
        check(profile.startswith("stress-") and home.is_relative_to(cache) and peer == cap.PEER
              and not any(k.startswith(("TG_SAMPLE_", "TG_HEADER_")) for k in env), "Bad synthetic profile")
        env.update(TG_RUST_ONLY=spec["strict"], LD_LIBRARY_PATH=str(app.parent),
                   TG_RUST_UI_FALLBACK=str(cache/"fallback.log"))
        # Capture.py creates a clean environment. Forward only a named diagnostic
        # arm when the caller explicitly requests one on an instrumented build.
        route = spec.get("route")
        check(route in (None, "default", "force"), "Unsupported motion arm")
        if route:
            env["QA_DELIVER_MOTION"] = route
        info["motion_env"] = env.get("QA_DELIVER_MOTION", "unset")
        cmd = launcher.desktop_command(app, home, profile, peer, False)
        check(cmd[1:] == ["--root", str(home/profile), "--sample", str(seed), "--open",
                          "chat.screen", "--peer", str(cap.PEER), "--day"], "Unexpected sample arguments")
        info["screen"] = "chat.screen"
        with log.open("wb") as stream, cap.process(cmd, env, stream) as child:
            cap.verify(child, cmd)
            win = cap.Window(child.pid)
            cap.wait_ready(child, log, lambda: launcher.opened(home/profile, peer), count, 0)
            cap.verify(child, cmd)
            libs = {Path(s.split(maxsplit=5)[5]) for s in Path(f"/proc/{child.pid}/maps").read_text().splitlines()
                    if s.endswith("/libloom_gpui.so")}
            check(len(libs) == 1 and next(iter(libs)).samefile(app.parent/"libloom_gpui.so"), "Unexpected Loom library")
            q = f.Probe(win, child, out, info)
            try:
                measure(q)
                cap.verify(child, cmd)
            except Exception as exc:
                info["errors"].append(type(exc).__name__+": "+(str(exc)[:155] if isinstance(exc, RuntimeError) else "input or window failure"))
                with contextlib.suppress(Exception):
                    cap.verify(child, cmd)
                    q.picture("failed")
            finally:
                (out/"result.json").write_text(json.dumps(info, indent=2)+"\n")
                (cache/"sample.json").write_text(json.dumps(info))


if __name__ == "__main__":
    os.umask(0o077)
    check(sys.platform == "linux" and os.getuid() != 0, "Unprivileged Linux only")
    cap.offline()
    cap.SCRIPT = Path(__file__).resolve()
    f.CASES = {"plain": measure, "shift": measure}
    if sys.argv[1:2] == ["--one"]:
        one(json.loads(sys.argv[2]))
    else:
        check(not any(a.startswith("--p") or a.split("=")[-1] == "speaker" for a in sys.argv[4:]),
              "Use --normal and/or --only plain|shift")
        start = cap.run_one
        summary = {}
        def report(home, spec):
            route = os.environ.get("QA_DELIVER_MOTION")
            row = start(home, dict(spec, route=route))
            summary[spec["kind"]] = {k: row.get(k) for k in ("trial_order", "rust_only", "motion_env",
                                                             "geometry", "trials", "comparison", "errors")}
            (Path(spec["out"]).parent/"result.json").write_text(json.dumps(summary, indent=2)+"\n")
            return row
        cap.run_one = report
        f.run()
