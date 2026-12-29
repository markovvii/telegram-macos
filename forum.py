"""Measure real Linux Telegram in the private Xvfb supplied by sessions.sh."""
import collections
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import select
import subprocess as sp
import sys
import time

LAB = "Stress Lab"
CHANNEL = "Stress Channel"
HZ = os.sysconf("SC_CLK_TCK")
SECONDS = 12
SETTLE = 4


def record(event, **details):
    line = json.dumps(dict(at=time.time_ns() // 1000, event=event, **details), ensure_ascii=False)
    with (out / "events.jsonl").open("a", encoding="utf-8") as f:
        print(line, file=f)
    print(line[:800], flush=True)


def run(*cmd, optional=False):
    p = sp.run(cmd, capture_output=True, text=True, timeout=10)
    if p.returncode and not optional:
        raise RuntimeError((cmd, p.stderr[:200]))
    return p.stdout.strip()


def enable():
    global Atspi, GLib
    import gi
    gi.require_version("Atspi", "2.0")
    from gi.repository import Atspi, Gio, GLib
    bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    for prop, value in [("ScreenReaderEnabled", False), ("IsEnabled", True)]:
        bus.call_sync("org.a11y.Bus", "/org/a11y/bus", "org.freedesktop.DBus.Properties", "Set",
                      GLib.Variant("(ssv)", ("org.a11y.Status", prop, GLib.Variant("b", value))),
                      None, 0, 5000, None)
    Atspi.init()


def wait(read, reason, timeout=8, period=.12):
    # Only observations may be retried. Never repeat an input on a replaced tree.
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
        time.sleep(period)
    raise TimeoutError(reason) from error


def stats(path):
    head, fields = path.read_text().rsplit(")", 1)
    fields = fields.split()
    if fields[0] in ("Z", "X"):
        raise ProcessLookupError("Telegram exited")
    return head.split("(", 1)[1], int(fields[19]), int(fields[11]), int(fields[12])


class App:
    def __init__(self):
        self.pid = int(os.environ["APP_PID"])
        self.proc = Path("/proc") / str(self.pid)
        self.initial = self.read()[1]
        self.window = wait(self.find_window, "No private Telegram window", timeout=30)
        run("xdotool", "windowactivate", "--sync", self.window)
        self.check_active()

    def read(self):
        parts = stats(self.proc / "stat")
        if parts[1] != getattr(self, "initial", parts[1]):
            raise RuntimeError("The sample process changed")
        return parts

    def find_window(self):
        self.read()
        for w in run("xdotool", "search", "--onlyvisible", "--pid", str(self.pid), optional=True).split():
            if (run("xdotool", "getwindowpid", w, optional=True) == str(self.pid)
                    and run("xdotool", "getwindowname", w, optional=True).startswith(("Telegram", LAB))):
                return w

    def check_active(self):
        self.read()
        if (run("xdotool", "getactivewindow") != self.window or
                run("xdotool", "getwindowpid", self.window, optional=True) != str(self.pid)):
            raise RuntimeError("The private Telegram window lost focus")

    def key(self, name):
        self.check_active()
        run("xdotool", "key", "--delay", "80", name)
        record("key", name=name)


def snapshot(proc):
    proc.read()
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
                          selected=states.contains(Atspi.StateType.SELECTED), value=value, _node=n))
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


def visible(n):
    return bool(n["box"] and min(n["box"][2:]) > 0)


def rows(ns, title):
    # Exclude the history header, whose accessible name also starts with the peer title.
    return [n for n in ns if n["role"] == "push button" and visible(n) and n["box"][0] < 30
            and n["name"].startswith(title + ",") and "click" in n["actions"]]


def buttons(ns, title):
    return [n for n in ns if visible(n) and n["role"] == "push button"
            and n["name"] == title and "click" in n["actions"]]


def status(ns):
    frames = [n["name"] for n in ns if n["role"] == "frame"]
    fields = [n for n in ns if n["role"] in ("entry", "search box") and visible(n)]
    panels = [n for n in ns if n["role"] == "panel" and visible(n) and "struct Orbit" in n["name"]]
    channel, lab = rows(ns, CHANNEL), rows(ns, LAB)
    search = [n for n in fields if n["name"] == "Search (Ctrl+K)"]
    editor = [n for n in fields if n["name"] in ("Message in General...", "Write a message...")]
    # The rail keeps both chat-row accessibility nodes even under the forum.
    # The bottom Chats tab also persists, but only the list has a Chats push button.
    back, chats = buttons(ns, "Back to Chats"), buttons(ns, "Chats")
    header = buttons(ns, LAB)
    loading = [n["box"] for n in ns if n["role"] == "panel" and n["name"] == "Loading" and visible(n)]
    page = sidebar = "unknown"
    if len(channel) == len(lab) == 1 and len(search) == 1 and not search[0]["focus"] and not search[0]["value"]:
        if len(chats) == 1 and not back and not header and not loading:
            sidebar = "list"
        elif len(back) == len(header) == 1 and not chats:
            x, _, width, _ = header[0]["box"]
            area = [box for box in loading if x <= box[0] and box[0] + box[2] <= x + width]
            if len(area) == len(loading):
                sidebar = "forum-loading" if area else "forum"
    if sidebar != "unknown" and not any(n["role"] in ("dialog", "menu", "alert") for n in ns):
        if frames == ["Telegram"] and len(fields) == 1 and not panels:
            page = sidebar
        elif frames == [LAB] and len(editor) == 1 and not editor[0]["value"] and panels:
            page = "lab"
    return dict(page=page, sidebar=sidebar, loading=loading, frames=frames, visible_code_messages=len(panels),
                inputs=[(n["name"], n["focus"], bool(n["value"])) for n in fields],
                list_rows=[n["name"][:26] for n in channel + lab], nodes=len(ns))


def write_tree(ns, label):
    public = [{k: v for k, v in n.items() if k != "_node"} for n in ns]
    (out / (label + ".json")).write_text(json.dumps(public, ensure_ascii=False), encoding="utf-8")


def stable(expected, timeout=42):
    start = time.monotonic()
    wanted = (expected,) if isinstance(expected, str) else expected
    hits = 0
    seen = []

    def read():
        nonlocal hits
        ns = snapshot(proc)
        state = status(ns)
        key = (state["page"], state["sidebar"], tuple(state["frames"]))
        if not seen or key != seen[-1][1]:
            hits = 0
            seen.append((round(time.monotonic() - start, 2), key))
        hits = hits + 1 if state["page"] in wanted else 0
        if hits >= 2:
            proc.check_active()
            return ns

    try:
        return wait(read, "Expected stable " + " or ".join(wanted), timeout=timeout, period=.55)
    finally:
        record("transition", expected=expected, elapsed=round(time.monotonic() - start, 2),
               ready=hits >= 2, seen=seen[-8:])


def validate(expected):
    proc.check_active()
    ns = wait(lambda: snapshot(proc), "Empty accessibility tree")
    if status(ns)["page"] != expected:
        raise RuntimeError(f"Expected {expected}, observed {status(ns)}")
    return ns


def press_lab():
    ns = validate("list")
    target, = rows(ns, LAB)
    ok = Atspi.Action.do_action(target["_node"].get_action_iface(), target["actions"].index("click"))
    record("press", target=LAB, action="click", accepted=ok)
    if not ok:
        raise RuntimeError("AT-SPI rejected the Stress Lab action")


def memory(root):
    values = {}
    for file in ("status", "smaps_rollup"):
        try:
            for line in (root / file).read_text().splitlines():
                name, _, raw = line.partition(":")
                if name in {"VmRSS", "VmHWM", "RssAnon", "VmSwap", "Pss", "Private_Clean", "Private_Dirty"}:
                    values[name] = int(raw.split()[0])
        except (FileNotFoundError, PermissionError):
            if file == "status":
                raise
    return values


def stat_snapshot(proc):
    threads = {}
    for task in (proc.proc / "task").iterdir():
        try:
            name, born, user, kernel = stats(task / "stat")
            threads[int(task.name), born] = (name, user, kernel)
        except (FileNotFoundError, ProcessLookupError):
            pass
    _, _, usr, kernel = proc.read()
    return time.monotonic(), time.time_ns() // 1000, usr + kernel, threads


class Window:
    """Observe only the verified client window on this Xvfb."""
    def __init__(self):
        from Xlib import X, display
        self.x = X
        self.d = display.Display()
        self.win = self.d.create_resource_object("window", int(proc.window))
        self.win.change_attributes(event_mask=X.VisibilityChangeMask | X.FocusChangeMask | X.StructureNotifyMask)
        self.d.sync()
        g = self.win.get_geometry()
        self.size = g.width, g.height
        visual = self.win.get_attributes().visual
        masks = [(v.red_mask, v.green_mask, v.blue_mask) for group in self.d.screen().allowed_depths
                 if group.depth == g.depth for v in group.visuals if v.visual_id == visual]
        root_depth = self.d.screen().root_depth
        if root_depth != 24 or g.depth not in (24, 32) or min(self.size) <= 0:
            raise RuntimeError(f"Unexpected Xvfb root {root_depth}, drawable depth {g.depth}, size {self.size}")
        if masks != [(0xff0000, 0xff00, 0xff)] or self.d.display.info.image_byte_order != X.LSBFirst:
            raise RuntimeError(f"Unexpected Xvfb color format {masks} for visual {visual}")
        record("visual", x_root=root_depth, x_depth=g.depth, size=self.size, masks=masks, channels="RGB")

    def read(self):
        from PIL import Image
        proc.check_active()
        if self.win.get_attributes().map_state != self.x.IsViewable:
            raise RuntimeError("The app window is hidden")
        g = self.win.get_geometry()
        if (g.width, g.height) != self.size:
            raise RuntimeError("Window size changed")
        raw = self.win.get_image(0, 0, *self.size, self.x.ZPixmap, 0xffffffff)
        if raw is None or len(raw.data) != g.width * g.height * 4:
            raise RuntimeError("Expected 32-bit Xvfb pixels")
        return Image.frombytes("RGB", self.size, raw.data, "raw", "BGRX")

    def close(self):
        self.d.close()

    @contextlib.contextmanager
    def track(self):
        from Xlib.ext import damage
        self.did = None
        self.valid = False
        self.d.sync()
        while self.d.pending_events():
            self.d.next_event()
        try:
            if self.d.has_extension("DAMAGE"):
                self.d.damage_query_version()
                self.kind = self.d.query_extension("DAMAGE").first_event + damage.DamageNotifyCode
                self.did = self.win.damage_create(damage.DamageReportRawRectangles)
                self.d.sync()
                # A mapped drawable generates initial damage. Without it zero counts are ambiguous.
                self.valid = self.drain() > 0
            yield
        finally:
            if self.did is not None:
                self.d.damage_destroy(self.did)
                self.d.sync()

    def drain(self):
        count = 0
        while self.d.pending_events():
            e = self.d.next_event()
            if e.type in (self.x.FocusOut, self.x.UnmapNotify, self.x.DestroyNotify):
                raise RuntimeError("Window lost focus or disappeared during the idle sample")
            if e.type == self.x.VisibilityNotify and e.state != self.x.VisibilityUnobscured:
                raise RuntimeError("Window was obscured during the idle sample")
            if self.did is not None and e.type == self.kind and e.damage == self.did:
                count += 1
        return count

    def idle_until(self, deadline):
        total = 0
        while True:
            total += self.drain()
            left = deadline - time.monotonic()
            if left <= 0:
                return total if self.valid else None
            select.select([self.d.fileno()], [], [], left)


def measure(phase):
    # No AT-SPI, screenshots or injected events between the first and last CPU snapshots.
    before = memory(proc.proc)
    by_thread = collections.Counter()
    bins, damage = [], []
    with window.track():
        a = prev = stat_snapshot(proc)
        for second in range(1, SECONDS + 1):
            damage.append(window.idle_until(a[0] + second))
            b = stat_snapshot(proc)
            elapsed = b[0] - prev[0]
            bins.append(round((b[2] - prev[2]) * 100 / HZ / elapsed, 2))
            for key, (name, usr, kernel) in b[3].items():
                _, old_usr, old_sys = prev[3].get(key, ("", 0, 0))
                by_thread[key[0], name] += usr + kernel - old_usr - old_sys
            prev = b
        window.drain()
    duration = b[0] - a[0]
    scale = 100 / HZ / duration
    return dict(phase=phase, start_us=a[1], end_us=b[1], seconds=round(duration, 3),
                cpu_one_core=round((b[2] - a[2]) * scale, 2), cpu_by_second=bins,
                damage_rectangles_by_second=damage, xdamage_valid=window.valid,
                hot_threads=[dict(tid=tid, name=name, main=tid == proc.pid,
                                  cpu_one_core=round(n * scale, 2))
                             for (tid, name), n in by_thread.most_common(10) if n],
                threads_before=len(a[3]), threads_after=len(b[3]), before_kib=before,
                after_kib=memory(proc.proc))


def save_image(label, image):
    # Reserve room for JSON. Two builds together stay below 30 MB, even on failure.
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    used = sum(p.stat().st_size for p in out.parents[1].rglob("*") if p.is_file())
    if used + buffer.tell() > 12_500_000:
        record("image-skipped", label=label, reason="per-build cap")
        return None
    dest = out / (label + ".png")
    dest.write_bytes(buffer.getvalue())
    return dest.name


def diff(a, b):
    from PIL import ImageChops
    delta = ImageChops.difference(a, b)
    box = delta.getbbox()
    if not box:
        return dict(box=[], pixels=0)
    r, g, blue = delta.crop(box).split()
    hist = ImageChops.lighter(ImageChops.lighter(r, g), blue).histogram()
    return dict(box=list(box), pixels=sum(hist[1:]))


def visual_sample(label, first, last):
    # Render activity is independent of CPU. XDamage reports regions, not presentation FPS.
    # Inspect pixels separately after timing; endpoints alone can miss a periodic spinner.
    observed = [first, last]
    times_ms = []
    start = time.monotonic()
    for _ in range(9):
        time.sleep(.123)
        observed.append(window.read())
        times_ms.append(round((time.monotonic() - start) * 1000))
    changes = [diff(last, im) for im in observed[2:]]
    peak = max(range(len(changes)), key=lambda i: changes[i]["pixels"])
    info = dict(size=first.size, start=save_image(label + "-main", first),
                end=save_image(label + "-end", last), endpoints=diff(first, last),
                burst_after_ms=times_ms, relative_to_end=changes,
                rgb_sha256=[hashlib.sha256(im.tobytes()).hexdigest() for im in observed])
    box = changes[peak]["box"]
    if box:
        info["peak_index"] = peak
        info["changed_crop"] = save_image(label + "-delta", observed[peak+2].crop(box))
    return info


def sample(label, expected, route):
    global reference
    time.sleep(SETTLE)
    left = validate(expected)
    first = window.read()
    write_tree(left, label)
    record("page", label=label, via=route, **status(left))
    time.sleep(.8)
    proc.check_active()
    raw = measure(label)
    last = window.read()
    proof = visual_sample(label, first, last)
    right = validate(expected)
    write_tree(right, label + "-end")
    if status(left)["sidebar"] != status(right)["sidebar"]:
        raise RuntimeError("Sidebar changed during sample " + label)
    boxes = [d["box"] for d in [proof["endpoints"], *proof["relative_to_end"]] if d["pixels"]]
    if status(left)["loading"]:
        def inside(box, panel):
            x, y, w, h = panel
            return x <= box[0] and y <= box[1] and box[2] <= x + w and box[3] <= y + h
        proof["all_changes_inside_loading"] = bool(boxes) and all(
            any(inside(box, panel) for panel in status(left)["loading"]) for box in boxes)
    if expected == "list":
        if reference is None:
            reference = first
        proof["vs_first_list"] = diff(reference, last)
    raw.update(via=route, start_page=status(left), end_page=status(right), visual=proof)
    (out / (label + "-measure.json")).write_text(json.dumps(raw, indent=2))
    peak = max(proof["relative_to_end"], key=lambda d: d["pixels"])
    record("sample", label=label, via=route, page=expected, sidebar=status(left)["sidebar"],
           loading_only=proof.get("all_changes_inside_loading"),
           cpu=raw["cpu_by_second"], one_core=raw["cpu_one_core"],
           damage=raw["damage_rectangles_by_second"], changed=proof["endpoints"],
           burst_peak=peak, list_diff=proof.get("vs_first_list"))


def from_list(index, preferred):
    if preferred == "atspi":
        press_lab()
        stable("lab")
        return preferred
    ns = validate("list")
    lab, = rows(ns, LAB)
    channel, = rows(ns, CHANNEL)
    if lab["box"][1] == channel["box"][1]:
        raise RuntimeError("Cannot identify the Stress Lab row order")
    key = "End" if lab["box"][1] > channel["box"][1] else "Home"
    proc.key(key)
    time.sleep(.75)
    ns = validate("list")
    write_tree(ns, f"highlight-{index}")
    proc.key("Return")
    try:
        stable("lab", timeout=35)
        return key + "+Return"
    except TimeoutError:
        # A separate, named action is permitted only after confirming we stayed on the list.
        ns = validate("list")
        write_tree(ns, f"key-no-open-{index}")
        save_image(f"key-no-open-{index}", window.read())
        record("no-open", via=key + "+Return", **status(ns))
    press_lab()
    stable("lab")
    return "atspi"


def leave_history(index):
    validate("lab")
    proc.key("Escape")
    stage = status(stable(("list", "forum-loading", "forum")))["page"]
    route = "Escape"
    if stage != "list":
        sample(f"forum-after-{index}", stage, route)
        ns = validate(stage)
        back, = buttons(ns, "Back to Chats")
        accepted = Atspi.Action.do_action(back["_node"].get_action_iface(), back["actions"].index("click"))
        record("press", target="Back to Chats", action="click", accepted=accepted)
        try:
            stable("list", timeout=10)
            route = "Escape + Back to Chats"
        except TimeoutError:
            # Escape is the client's forum Back command. Never send it to the root list.
            validate(stage)
            proc.key("Escape")
            stable("list", timeout=15)
            route = "Escape + Back to Chats (unconfirmed) + Escape"
    sample(f"list-after-{index}", "list", route)


def run_case(auto):
    global reference
    reference = None
    record("case", case=os.environ["CASE"], auto=auto, seed=os.environ["SEED_SHA256"],
           geometry=run("xdotool", "getwindowgeometry", proc.window),
           refresh=run("xrandr", "--current")[:300], idle_seconds=SECONDS, settle_seconds=SETTLE)
    if not auto:
        stable("list", timeout=55)
        sample("list-before", "list", "clean-start")
    preferred = "keyboard"
    for index in range(1, 4):
        if index == 1 and auto:
            stable("lab", timeout=55)
            route = "stress-chat open"
        else:
            route = from_list(index, preferred)
            if route == "atspi":
                preferred = route
        sample(f"lab-{index}", "lab", route)
        leave_history(index)
    record("complete", histories=3, returns=3, auto=auto)


if __name__ == "__main__":
    enable()
    if sys.argv[1:] == ["--enable"]:
        sys.exit(0)
    out = Path(os.environ["CASE_DIR"])
    proc = App()
    window = Window()
    try:
        run_case(os.environ["AUTO_OPEN"] == "1")
    except Exception as error:
        record("error", message=str(error)[:250])
        with contextlib.suppress(Exception):
            ns = snapshot(proc)
            write_tree(ns, "problem")
            record("problem", **status(ns))
        with contextlib.suppress(Exception):
            save_image("problem", window.read())
        raise
    finally:
        window.close()
