#!/usr/bin/python3
"""Check the real X11 pointer over a selectable Stress Lab message.
  python3 -B TextCursor.py SOURCE TELEGRAM NEW_OUTPUT [--normal] [--only plain|shift]
Use the private Linux namespace from PointerPanel.py, FixedSeek.py and Capture.py.
Each order runs both trials with a fresh sample. No clicks or clipboard access.
"""
import argparse
import contextlib
import ctypes as c
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time

sys.dont_write_bytecode = True
import FixedSeek as f
from Capture import check
cap = f.cap
ORDERS = ("plain", "shift")


class Cursor(c.Structure):
    _fields_ = ([("x", c.c_short), ("y", c.c_short)] +
                [(s, c.c_ushort) for s in ("width", "height", "xhot", "yhot")] +
                [("serial", c.c_ulong), ("pixels", c.POINTER(c.c_ulong)),
                 ("atom", c.c_ulong), ("name", c.c_char_p)])


class ThemeImage(c.Structure):
    _fields_ = [(s, c.c_uint32) for s in ("version", "size", "width", "height", "xhot", "yhot", "delay")] + [
        ("pixels", c.POINTER(c.c_uint32))]


def bind(lib, name, result, *args):
    fn = getattr(lib, name)
    fn.restype, fn.argtypes = result, args
    return fn


def raster(image):
    w, h = image.width, image.height
    check(0 < w <= 256 and 0 < h <= 256 and image.pixels and image.xhot < w and image.yhot < h,
          "Invalid cursor raster")
    # XFixes uses unsigned long, Xcursor uses packed uint32, even on LP64.
    # On LP64 a CARD32 with bit 31 set can be sign-extended by Xlib.
    # Discard only the upper storage bits. Preserve all 32 ARGB bits.
    data = b"".join((word & 0xFFFFFFFF).to_bytes(4, "little") for word in image.pixels[:w*h])
    key = (w, h, image.xhot, image.yhot, hashlib.sha256(data).hexdigest())
    return key, data


@contextlib.contextmanager
def cursors(out, catalog):
    from PIL import Image
    ptr, integer = c.c_void_p, c.c_int
    lib = c.CDLL("libX11.so.6")
    fix = c.CDLL("libXfixes.so.3")
    xc = c.CDLL("libXcursor.so.1")
    fetch = bind(fix, "XFixesGetCursorImage", c.POINTER(Cursor), ptr)
    free = bind(lib, "XFree", integer, ptr)
    load = bind(xc, "XcursorLibraryLoadImage", c.POINTER(ThemeImage), c.c_char_p, c.c_char_p, integer)
    dispose = bind(xc, "XcursorImageDestroy", None, ptr)
    display = bind(lib, "XOpenDisplay", ptr, c.c_char_p)(None)
    check(display, "Cannot open the private X display")
    try:
        version = bind(fix, "XFixesQueryVersion", integer, ptr, c.POINTER(integer), c.POINTER(integer))
        major, minor = integer(5), integer(0)
        check(version(display, c.byref(major), c.byref(minor)) and major.value >= 2, "XFixes 2 required")
        theme = bind(xc, "XcursorGetTheme", c.c_char_p, ptr)(display)
        size = bind(xc, "XcursorGetDefaultSize", integer, ptr)(display)
        aliases = {"text": ("text", "xterm"), "arrow": ("default", "left_ptr", "arrow", "top_left_arrow"),
                   "hand": ("pointer", "hand2", "hand1", "pointing_hand")}
        known = {}
        for role, names in aliases.items():
            for name in names:
                for n in {size, 16, 20, 24, 28, 32, 48, 64}:
                    ref = load(name.encode(), theme, n)
                    if ref:
                        try:
                            known.setdefault(raster(ref.contents)[0], set()).add(role)
                        finally:
                            dispose(ref)

        def read(root):
            p = fetch(display)
            check(p, "Empty XFixes reply")
            try:
                cur = p.contents
                check((cur.x, cur.y) == root, "XFixes cursor is outside the verified position")
                key, raw = raster(cur)
                name = (cur.name or b"").decode("ascii", "replace")[:40] if cur.atom else ""
                high_words = sum(word > 0xFFFFFFFF for word in cur.pixels[:cur.width*cur.height])
                serial = cur.serial
            finally:
                free(p)
            w, h, hx, hy, digest = key
            tag = f"{digest[:16]}-{w}-{h}-{hx}-{hy}"
            if tag not in catalog:
                pixels = Image.frombytes("RGBA", (w, h), raw, "raw", "BGRA")
                visible = pixels.getchannel("A").point(lambda x: 255 if x >= 100 else 0).getbbox()
                check(visible, "Empty cursor image")
                pixels.save(out/(tag+".png"))
                matches = known.get(key, set())
                names = {r for r, group in aliases.items() if name in group}
                x, y, right, bottom = visible
                a, b = right-x, bottom-y
                centered = abs(hx-x-(a-1)/2) <= a*.24 and abs(hy-y-(b-1)/2) <= b*.22
                # Xvfb may supply a core-font cursor without a name or theme.
                mask = pixels.getchannel("A")
                middle = [sum(mask.getpixel((u, j)) >= 100 for u in range(x, right))
                          for j in range(y+b//4, bottom-b//4)]
                shape = "unknown"
                if centered and b >= 10 and b >= 1.15*a and 0 < min(middle) and max(middle) <= max(4, a*.68):
                    shape = "text"
                elif b >= 10 and a >= 6 and hx-x < a*.31 and hy-y < b*.26:
                    shape = "arrow"
                evidence = matches | names
                role = next(iter(evidence)) if len(evidence) == 1 else "unknown"
                catalog[tag] = dict(cursor=role, name=name if names else None, theme=sorted(matches), shape=shape,
                                    pixels_with_upper_bits=high_words,
                                    size=[w, h], hotspot=[hx, hy], alpha_bounds=visible, argb_sha256=digest)
            return dict(id=tag, serial=serial, cursor=catalog[tag]["cursor"], root=root)
        yield read
    finally:
        bind(lib, "XCloseDisplay", integer, ptr)(display)


def category(name):
    match = re.search(r"(?<!\w)Orbit sample [1-4](?!\d)", name)
    if match:
        return match[0]
    if name.startswith(("Message in ", "Write a message")):
        return "editor"
    if name.split(",")[0] == "Stress Lab":
        return "Stress Lab"


def locate(nodes):
    editor = f.single(nodes, "editor", "entry")
    if not editor:
        return
    ex, ey, ew, _ = editor[2]
    heads = [b for role, key, b, *_ in nodes if role == "push button" and key == "Stress Lab"
             and b[0] < ex+ew and b[0]+b[2] > ex and b[1]+b[3] < ey]
    if len(heads) != 1:
        return
    head = heads[0]
    rows = [(label, role, box) for role, label, box, *_ in nodes
            if role in ("panel", "group", "list item") and label.startswith("Orbit sample ")
            and box[0] <= ex and box[0]+box[2] >= ex+ew and box[1] > head[1]+head[3]
            and box[1]+box[3] < ey and box[0]+box[2] <= cap.SIZE[0]]
    if rows and len(set(name for name, *_ in rows)) == len(rows):
        label, role, box = max(rows)
        return dict(header=head, editor=editor[2], message=label, role=role, row=box)


def targets(layout, image):
    # The accessible message is a whole row. Only sample points in that
    # named row, aligned with the named editor. Verify the one-line black
    # lettering against white paper before any pointer events are sent.
    x, y, w, h = layout["row"]
    ex, ey, ew, _ = layout["editor"]
    check(28 <= h <= 125 and w >= 320 and ew >= 180, "Unexpected plain row geometry")
    anchor = ex + ew//10
    check(x < anchor-ew//16 < anchor+ew//16 < x+w//2, "Message outside the chat column")
    probes = []
    for j in range(1, 7):
        line = y + h*j//8
        strip = image.crop((anchor-ew//16, line-3, anchor+ew//16, line+4))
        ink = sum(max(rgb) <= 100 for rgb in strip.getdata())
        white = sum(min(rgb) >= 238 for rgb in strip.getdata())
        if white > .47*strip.width*strip.height and ink >= 18:
            probes.append((ink, line))
    check(probes, "Named message has no confirmed line of selectable text")
    ink, line = max(probes)
    sx = x + w*5//6
    outside = (sx, (y+h+ey)//2)
    check(y+h < outside[1] < ey and outside[1] < ey-16, "No separate background control")
    layout.update(body=(anchor, line), gutter=(sx, line), outside=outside, ink=ink)
    return layout


@contextlib.contextmanager
def modifier(q, shift):
    from Xlib import XK
    from Xlib.ext import xtest
    display = q.win.d
    code = display.keysym_to_keycode(XK.string_to_keysym("Shift_L"))
    check(code > 0 and not q.surface().query_pointer().mask, "Unexpected initial modifier state")
    try:
        if shift:
            xtest.fake_input(display, q.win.x.KeyPress, code)
            display.sync()
        yield
    finally:
        if shift:
            xtest.fake_input(display, q.win.x.KeyRelease, code)
            display.sync()
        check(not q.surface().query_pointer().mask, "Modifier stuck after trial")


def trial(q, layout, read, mode):
    shifted = mode == "shift"
    rows = q.info["trials"][mode] = []
    start = time.monotonic()

    def sample(step, key, expected, move=True):
        xy = layout[key]
        check(cap.command("xdotool", "getactivewindow") == q.wid, "Unfocused chat")
        if move:
            q.hover(xy)
        states = []
        for delay in (.10, .16):
            time.sleep(delay)
            pos = q.surface().query_pointer()
            check(pos.same_screen and (pos.win_x, pos.win_y) == xy and pos.mask == int(shifted),
                  "Wrong X11 position, button or Shift mask")
            states.append(dict(t=round(time.monotonic()-start, 4), **read((pos.root_x, pos.root_y))))
        rows.append(dict(step=step, xy=xy, mask=pos.mask, expected=expected, samples=states,
                         ok=all(s["cursor"] == expected for s in states)))

    q.hover(layout["outside"])
    time.sleep(.2)
    with modifier(q, shifted):
        sample("before movement", "outside", "arrow", False)
        sample("row background", "gutter", "arrow")
        sample("enter", "body", "text")
        sample("leave", "outside", "arrow")
        sample("re-enter", "body", "text")
        sample("leave again", "gutter", "arrow")
    return all(r["ok"] for r in rows)


def test(q):
    from PIL import Image
    f.category = category
    previous = None
    changed = time.monotonic()
    def stable(nodes):
        nonlocal previous, changed
        found = locate(nodes)
        if found != previous:
            previous, changed = found, time.monotonic()
        elif found and time.monotonic()-changed > .50:
            return found
    try:
        layout = q.find("Stress Lab text row", stable, 12)
    finally:
        q.picture("chat")
    q.info["layout"] = targets(dict(layout), Image.open(q.out/"chat.png").convert("RGB"))
    q.info.update(cursors={}, trials={}, passed={})
    with cursors(q.out, q.info["cursors"]) as read:
        for mode in q.info["order"]:
            q.info["passed"][mode] = trial(q, q.info["layout"], read, mode)
            check(locate(f.tree(q.child.pid)) == layout, "Message bounds changed during motion")
    plain, shift = (q.info["passed"][k] for k in ORDERS)
    q.info["comparison"] = ("both" if shift else "only_plain") if plain else ("only_shift" if shift else "neither")
    for mode, trace in q.info["trials"].items():
        missed = [row["step"] for row in trace if not row["ok"]]
        if missed:
            q.info["errors"].append(mode+" missed "+", ".join(missed))


def verify(child, cmd, app):
    cap.verify(child, cmd)
    libs = {Path(s.split(maxsplit=5)[5]) for s in Path(f"/proc/{child.pid}/maps").read_text().splitlines()
            if s.endswith("/libloom_gpui.so")}
    check(len(libs) == 1 and next(iter(libs)).samefile(app.parent/"libloom_gpui.so"), "Unexpected Loom library")


def failure(exc):
    # Only local source labels and line numbers. No exception text, payload,
    # absolute paths, locals, raw input, or command-line arguments.
    scripts = {str(Path(path).resolve()): Path(path).name for path in (__file__, cap.__file__, f.__file__)}
    tb, frames = exc.__traceback__, []
    while tb:
        script = scripts.get(tb.tb_frame.f_code.co_filename)
        if script:
            frames.append(f"{script}:{tb.tb_lineno}")
        tb = tb.tb_next
    return type(exc).__name__ + " at " + (" -> ".join(frames) or "private worker")


def one(spec):
    cache = Path.home()
    kind = spec["kind"]
    app, out, seed = map(Path, (spec["app"], spec["out"], spec["seed"]))
    check(kind in ORDERS and Path.cwd() == cache and cache.name == "run-"+kind and seed == cache/"input"
          and os.environ.get("DISPLAY") and os.environ.get("DBUS_SESSION_BUS_ADDRESS"), "Private display required")
    os.environ["STRESS_CHAT_CACHE"] = str(cache)
    launcher = cap.load_tools(spec["source"])
    launcher.SEED = seed
    info = dict(kind=kind, rust_only=spec["strict"], errors=[], screen="chat.screen",
                order=[kind, "shift" if kind == "plain" else "plain"])
    log, fallback = cache/"app.log", cache/"fallback.log"
    try:
        info["media"] = f.validate(seed, "video")
        count = len(f.messages("video"))
        with cap.process(["openbox", "--sm-disable"]):
            cap.wait_until(lambda: "window id #" in cap.command("xprop", "-root", "_NET_SUPPORTING_WM_CHECK"), "WM start")
            f.enable()
            args = argparse.Namespace(channel=False, count=count, night=False, action="check")
            profile, home, peer, env = launcher.isolated(args, 0)
            check(profile.startswith("stress-") and home.is_relative_to(cache) and peer == cap.PEER and
                  not any(k.startswith(("TG_SAMPLE_", "TG_HEADER_")) for k in env), "Not a stock isolated profile")
            env.update(TG_RUST_ONLY=spec["strict"], TG_RUST_UI_FALLBACK=str(fallback), LD_LIBRARY_PATH=str(app.parent))
            cmd = launcher.desktop_command(app, home, profile, peer, False)
            check(cmd == [str(app), "--root", str(home/profile), "--sample", str(seed),
                          "--open", "chat.screen", "--peer", str(cap.PEER), "--day"], "Unexpected sample arguments")
            with log.open("wb") as stream, cap.process(cmd, env, stream) as child:
                proc = Path("/proc", str(child.pid))
                cap.wait_until(lambda: child.poll() is not None or (proc/"cmdline").read_bytes(),
                               "No arguments available for verification", 1)
                cap.verify(child, cmd)
                win = cap.Window(child.pid)
                cap.wait_ready(child, log, lambda: launcher.opened(home/profile, peer), count, 0)
                verify(child, cmd, app)
                try:
                    test(f.Probe(win, child, out, info))
                finally:
                    verify(child, cmd, app)
                    check(launcher.opened(home/profile, peer), "Stress Lab closed")
    except Exception as exc:
        info["errors"].append(failure(exc))
    info["fallback_lines"] = len(fallback.read_bytes().splitlines()) if fallback.exists() else None
    (out/"result.json").write_text(json.dumps(info, indent=2)+"\n")
    (cache/"sample.json").write_text(json.dumps({k: v for k, v in info.items() if k not in ("trials", "cursors", "events")}))


def run():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    for key in ("source", "app", "out"):
        parser.add_argument(key, type=Path)
    parser.add_argument("--normal", action="store_true")
    parser.add_argument("--only", choices=ORDERS)
    args = parser.parse_args()
    cap.offline()
    source, app, out = (p.resolve() for p in (args.source, args.app, args.out))
    lib = app.parent/"libloom_gpui.so"
    check(app.name == "Telegram" and os.access(app, os.X_OK) and lib.is_file(), "Expected a full Linux Telegram bundle")
    out.mkdir(parents=True, exist_ok=False)
    summary = dict(rust_only="0" if args.normal else "1", orders={}, errors=[])
    for path in (app, lib):
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024*1024), b""):
                digest.update(chunk)
        summary[path.name] = digest.hexdigest()
    with tempfile.TemporaryDirectory(prefix="text-pointer-") as root:
        os.environ["STRESS_CHAT_CACHE"] = root
        fixture = cap.load_tools(source).fixtures
        seed = Path(root).resolve()/"input"
        fixture.prepare(seed, f.messages("video"))
        summary["seed"] = hashlib.sha256((seed/"stress.json").read_bytes()).hexdigest()
        for kind in ([args.only] if args.only else ORDERS):
            cache, dest = Path(root).resolve()/("run-"+kind), out/kind
            cache.mkdir(mode=0o700)
            dest.mkdir()
            seed = seed.rename(cache/"input")
            try:
                row = cap.run_one(cache, dict(source=str(source), app=str(app), out=str(dest),
                                              seed=str(seed), strict=summary["rust_only"], kind=kind))
                check(hashlib.sha256((seed/"stress.json").read_bytes()).hexdigest() == summary["seed"], "Seed changed")
            except (RuntimeError, f.sp.TimeoutExpired) as exc:
                row = dict(errors=[failure(exc)])
            summary["orders"][kind] = row
            summary["errors"].extend(kind+" "+error for error in row["errors"])
            print(kind, row.get("comparison"), row["errors"], flush=True)
            (out/"result.json").write_text(json.dumps(summary, indent=2)+"\n")
    check(not summary["errors"], "See TextCursor result.json")


if __name__ == "__main__":
    os.umask(0o077)
    check(sys.platform == "linux" and os.getuid() != 0, "Unprivileged Linux only")
    cap.SCRIPT = Path(__file__).resolve()
    if sys.argv[1:2] == ["--one"]:
        cap.offline()
        one(json.loads(sys.argv[2]))
    else:
        run()
