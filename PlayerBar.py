#!/usr/bin/python3
"""Exercise the Telegram player in a private Linux Xvfb/dbus session.

Run under unshare --net as a non-root runner, beside Capture.py at a27693284:
  /usr/bin/python3 -Bu PlayerBar.py APP_SOURCE /path/to/Telegram NEW_OUTPUT
  [--normal] [--only voice|video]

Use Ubuntu pulseaudio and pulseaudio-utils, python3-gi, gir1.2-atspi-2.0,
at-spi2-core, python3-xlib and python3-pil in addition to the capture tools.
PulseAudio has just one virtual sink. Monitor only its own synthetic audio.
No media, user input, raw accessibility tree or app logs are exported.
"""
import argparse
import array
import contextlib
import json
import math
import os
from pathlib import Path
import re
import statistics
import subprocess as sp
import sys
import tempfile
import threading
import time

sys.dont_write_bytecode = True
import Capture as cap
from Capture import check

VIDEO = "Orbit window probe"
POSITION = "Playback Position"
PIP = "Picture-in-Picture"
KEYS = (POSITION, PIP, "Volume", "Pause", "Play", "Expand", "Fullscreen", "Exit Fullscreen",
        "Mute", "Unmute", "Close", "Rewind 15 Seconds", "Forward 15 Seconds")
SINK = "loom_qa"
cap.SCRIPT = Path(__file__).resolve()


def messages(kind):
    if kind == "voice":
        return [dict(kind="voice", author=1, reactions=1)]
    # At tick 0 the transfer phase is n*37 % 100. Message 5 is incoming,
    # already local (85), and not a reply, upload or inline keyboard.
    return [dict(kind="plain", text="Orbit sample "+str(i), author=1, reactions=1)
            for i in range(1, 5)] + [dict(kind="videos", text=VIDEO, author=1, reactions=1)]


def validate(seed, kind):
    plan = json.loads((seed/"stress.json").read_text())
    check(plan["rows"] == messages(kind), "Unexpected synthetic history")
    name = "voice.ogg" if kind == "voice" else "video.mp4"
    check((seed/name).stat().st_size == plan["sizes"][name] > 0, "Missing local media")
    raw = sp.check_output(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name,codec_type,width,height:format=duration",
                           "-of", "json", str(seed/name)], timeout=8)
    media = json.loads(raw)
    tracks = {s["codec_type"]: s["codec_name"] for s in media["streams"]}
    duration = float(media["format"]["duration"])
    check(tracks == ({"audio": "opus"} if kind == "voice" else {"audio": "aac", "video": "h264"})
          and abs(duration-(12 if kind == "voice" else 6)) < .1, "Unexpected test media")
    return dict(name=name, tracks=tracks, duration=duration, row=len(plan["rows"]), rate=0)


@contextlib.contextmanager
def audio(home):
    # The native Linux output looks up the UNIX socket in PULSE_SERVER.
    runtime = home/"pulse"
    runtime.mkdir(mode=0o700, exist_ok=True)
    sock = runtime/"native"
    check(not sock.exists(), "Unexpected existing sound service")
    server = "unix:"+str(sock)
    os.environ.update(PULSE_SERVER=server, PULSE_RUNTIME_PATH=str(runtime), PULSE_SINK=SINK)
    cmd = ["pulseaudio", "-n", "--daemonize=no", "--use-pid-file=no", "--exit-idle-time=-1",
           "--disable-shm=yes", "--log-target=stderr",
           "-L", "module-null-sink sink_name="+SINK+" rate=48000 channels=2",
           "-L", "module-native-protocol-unix socket="+str(sock)]
    with cap.process(cmd) as daemon:
        cap.wait_until(lambda: daemon.poll() is None and sock.is_socket(), "No private PulseAudio socket", 5)
        names = cap.command("pactl", "-s", server, "list", "short", "sinks").splitlines()
        check(len(names) == 1 and names[0].split()[1] == SINK, "Expected only the virtual sink")
        samples = []
        rec = ["parec", "--server="+server, "--device="+SINK+".monitor", "--format=s16le",
               "--rate=8000", "--channels=1", "--raw", "--latency-msec=40"]
        with sp.Popen(rec, stdout=sp.PIPE, stderr=sp.DEVNULL, stdin=sp.DEVNULL) as reader:
            def observe():
                while True:
                    data = reader.stdout.read(1600)
                    if len(data) != 1600:
                        return
                    pcm = array.array("h", data)
                    rms = math.sqrt(sum(x*x for x in pcm)/len(pcm))
                    hz = 10*sum(a < 0 <= b for a, b in zip(pcm, pcm[1:]))
                    samples.append((time.monotonic(), round(rms, 2), hz))
            worker = threading.Thread(target=observe, daemon=True)
            worker.start()
            try:
                cap.wait_until(lambda: samples, "Virtual monitor unavailable", 6)
                yield samples
            finally:
                reader.terminate()
                worker.join(timeout=3)


def level(samples, after, tone):
    block = [s for s in samples if s[0] >= after]
    return dict(chunks=len(block), median_rms=statistics.median(s[1] for s in block) if block else 0,
                peak_rms=max((s[1] for s in block), default=0),
                tone_ms=100*sum(s[1] >= 1 and abs(s[2]-tone) <= 35 for s in block))


def enable():
    global Atspi, GLib
    import gi
    gi.require_version("Atspi", "2.0")
    from gi.repository import Atspi, Gio, GLib
    bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    def call(method, args):
        return bus.call_sync("org.a11y.Bus", "/org/a11y/bus", "org.freedesktop.DBus.Properties",
                             method, args, None, 0, 5000, None)
    for prop, value in (("ScreenReaderEnabled", False), ("IsEnabled", True)):
        call("Set", GLib.Variant("(ssv)", ("org.a11y.Status", prop, GLib.Variant("b", value))))
    check(call("Get", GLib.Variant("(ss)", ("org.a11y.Status", "IsEnabled"))).unpack()[0],
          "No private accessibility bus")
    Atspi.init()


def value(node, name):
    try:
        v = node.get_value_iface()
        if v:
            lo, hi = v.get_minimum_value(), v.get_maximum_value()
            if 0 < hi-lo <= 100:
                n = (v.get_current_value()-lo)/(hi-lo)
                if 0 <= n <= 1:
                    return round(n, 4)
    except (AttributeError, GLib.Error):
        pass
    percent = re.search(r"(\d+(?:\.\d+)?)\s*%", name)
    if percent:
        return float(percent[1])/100
    clocks = [int(a)*60+int(b) for a, b in re.findall(r"(\d+):(\d{2})", name)]
    if len(clocks) == 2 and clocks[1]:
        return round(clocks[0]/clocks[1], 4)
    return None


def category(name):
    for key in KEYS:
        if name == key or name.startswith((key+",", key+":", key+" ")):
            return key
    for key in ("Video", "Media", "Shared Media"):
        if name == key or name.startswith((key+",", key+":")):
            return key
    return None


def tree(pid):
    for _ in range(64):
        if not GLib.MainContext.default().iteration(False):
            break
    nodes = []
    def visit(a):
        role = a.get_role_name()
        name = a.get_name() or ""
        key = category(name)
        if key or role == "slider":
            iface = a.get_component_iface()
            if iface:
                b = iface.get_extents(Atspi.CoordType.WINDOW)
                if 0 < b.width < 3000 and 0 < b.height < 2000 and b.x >= 0 and b.y >= 0:
                    nodes.append((role, key or "other-slider", (b.x, b.y, b.width, b.height),
                                  value(a, name) if role == "slider" else None, a))
        for i in range(a.get_child_count()):
            child = a.get_child_at_index(i)
            if child:
                visit(child)
    root = Atspi.get_desktop(0)
    for i in range(root.get_child_count()):
        app = root.get_child_at_index(i)
        if app and app.get_process_id() == pid:
            app.clear_cache()
            visit(app)
    return nodes


def single(nodes, key, role, direction=None):
    hits = []
    for node in nodes:
        r, label, (_, _, w, h), _, _ = node
        if r == role and label == key:
            if direction == "vertical" and not h > w:
                continue
            if direction == "horizontal" and not w > h:
                continue
            hits.append(node)
    return hits[0] if len(hits) == 1 else None


def press(node):
    iface = node[4].get_action_iface()
    names = [Atspi.Action.get_action_name(iface, i) for i in range(Atspi.Action.get_n_actions(iface))] if iface else []
    check(names.count("click") == 1 and Atspi.Action.do_action(iface, names.index("click")),
          "No accepted accessible action "+node[1])


def middle(box):
    x, y, w, h = box
    return x+w//2, y+h//2


def line(box, fraction, vertical):
    x, y, w, h = box
    check(0 <= fraction <= 1, "Invalid slider fraction")
    if vertical:
        return x+w//2, y+round((h-1)*(.11+.78*(1-fraction)))
    return x+round((w-1)*(.02+.96*fraction)), y+h//2


class Probe:
    def __init__(self, win, child, out, info):
        self.win, self.child, self.out, self.info = win, child, out, info
        self.events = info["events"] = []
        self.initial = self.wid = win.wid

    def trace(self, step, nodes):
        self.events.append(dict(step=step, window=int(self.wid), targets=[n[:4] for n in nodes][:40]))

    def windows(self):
        return set(cap.command("xdotool", "search", "--onlyvisible", "--pid", self.win.pid).split())

    def surface(self):
        check(self.child.poll() is None and cap.command("xdotool", "getwindowpid", self.wid) == self.win.pid,
              "Window no longer belongs to the sample")
        view = self.win.d.create_resource_object("window", int(self.wid))
        check(view.get_attributes().map_state == self.win.x.IsViewable, "Window not visible")
        return view

    def picture(self, label):
        from PIL import Image
        view = self.surface()
        b = view.get_geometry()
        check(10 < b.width <= 2048 and 10 < b.height <= 1440, "Unexpected client size")
        raw = view.get_image(0, 0, b.width, b.height, self.win.x.ZPixmap, 0xffffffff).data
        image = Image.frombytes("RGB", (b.width, b.height), raw, "raw", "BGRX")
        image.save(self.out/(label+".png"))

    def track(self, label, node):
        # Keep the actual painted bar at native resolution. Recheck the
        # window instead of assuming that PiP and the gallery share a surface.
        from PIL import Image
        view = self.surface()
        g = view.get_geometry()
        x, y, w, h = node[2]
        top, bottom = max(0, y-5), min(g.height, y+h+5)
        if x+w > g.width or bottom <= top:
            return
        raw = view.get_image(x, top, w, bottom-top, self.win.x.ZPixmap, 0xffffffff).data
        Image.frombytes("RGB", (w, bottom-top), raw, "raw", "BGRX").save(self.out/(label+"-track.png"))

    def find(self, step, pick, timeout=4):
        end = time.monotonic()+timeout
        current = []
        while time.monotonic() < end:
            check(self.child.poll() is None, "Sample client exited")
            try:
                current = tree(self.child.pid)
                found = pick(current)
                if found:
                    self.trace(step, current)
                    return found
            except GLib.Error:
                pass
            time.sleep(.075)
        self.trace(step+" missing", current)
        raise RuntimeError("Missing or ambiguous "+step)

    def button(self, name, timeout=4):
        return self.find(name, lambda nodes: single(nodes, name, "push button"), timeout)

    def slider(self, key, orientation="horizontal", target=None, tolerance=.10, timeout=4):
        def match(nodes):
            node = single(nodes, key, "slider", orientation)
            if node and node[3] is not None and (target is None or abs(node[3]-target) <= tolerance):
                return node
        return self.find(key+" "+orientation, match, timeout)

    def move(self, xy):
        x, y = xy
        view = self.surface()
        b = view.get_geometry()
        check(0 <= x < b.width and 0 <= y < b.height, "Target outside the owned window")
        sp.run(["xdotool", "mousemove", "--window", self.wid, str(x), str(y)], check=True, timeout=3)
        p = view.query_pointer()
        check(abs(p.win_x-x) <= 2 and abs(p.win_y-y) <= 2, "Pointer did not reach target")

    def reveal(self):
        b = self.surface().get_geometry()
        # Continuous hover on the PID-identified video surface, never a click.
        self.move((b.width*9//20, b.height//2))
        self.move((b.width//2, b.height//2))

    def drag(self, node, b, vertical=False):
        role, key, box, a, _ = node
        check(role == "slider" and key in (POSITION, "Volume") and abs(a-b) > .035,
              "Need an identified slider and nonzero motion")
        check(cap.command("xdotool", "getactivewindow") == self.wid, "Unfocused drag target")
        self.move(line(box, a, vertical))
        d = self.win.d
        from Xlib.ext import xtest
        xtest.fake_input(d, self.win.x.ButtonPress, 1)
        d.sync()
        try:
            for i in range(1, 9):
                self.move(line(box, a+(b-a)*i/8, vertical))
                time.sleep(.025)
        finally:
            xtest.fake_input(d, self.win.x.ButtonRelease, 1)
            d.sync()

    def change(self, key, to, vertical=False):
        axis = "vertical" if vertical else "horizontal"
        n = self.slider(key, axis)
        self.move(middle(n[2]))
        time.sleep(.32)
        n = self.slider(key, axis)
        if abs(n[3]-to) <= .035:
            return n
        self.drag(n, to, vertical)
        return self.slider(key, axis, to, tolerance=.115)

    def paused(self, label):
        self.button("Play")
        a = self.slider(POSITION)
        time.sleep(.75)
        b = self.slider(POSITION)
        self.button("Play")
        check(abs(a[3]-b[3]) <= .022, "Position advanced on pause")
        self.track(label, b)
        self.picture(label)
        return b[3]


def voice(q, samples):
    info = q.info
    q.button("Pause", timeout=7)
    q.picture("voice-playing")
    press(q.button("Pause"))
    q.button("Play")
    q.slider(POSITION)
    high = q.change(POSITION, .72)
    time.sleep(.26)
    q.track("voice-forward", high)
    q.picture("voice-forward")
    low = q.change(POSITION, .19)
    check(high[3]-low[3] > .32, "No backward seek")
    info["voice_seek"] = [high[3], low[3], q.paused("voice-back")]
    press(q.button("Play"))
    q.button("Pause")
    start = q.slider(POSITION)[3]
    def advanced(nodes):
        n = single(nodes, POSITION, "slider", "horizontal")
        return n[3] if n and n[3] is not None and n[3] > start+.008 else None
    end = q.find("voice playback after seeking", advanced, 2.4)
    info["resumed"] = [start, end]
    check(end > start+.008, "Position did not advance after resume")
    q.move(middle(q.button("Volume")[2]))
    values = []
    info["vertical_volume"] = values
    for label, amount in (("loud", .86), ("soft", .25), ("restored", .86)):
        n = q.change("Volume", amount, vertical=True)
        changed = time.monotonic()
        q.picture("voice-"+label)
        time.sleep(1.05)
        values.append(dict(value=n[3], audio=level(samples, changed+.42, 440)))
    check(min(values[0]["value"], values[2]["value"]) > values[1]["value"]+.35, "Volume not restored")
    loud = min(values[i]["audio"]["median_rms"] for i in (0, 2))
    info["gain_confirmed"] = loud > 1 and loud > 1.35*values[1]["audio"]["median_rms"] and all(
        values[i]["audio"]["tone_ms"] >= 200 for i in (0, 2))
    check(info["gain_confirmed"], "Virtual sink did not confirm the expected gain change")


def activate_current(q, excluding=()):
    def active():
        wid = cap.command("xdotool", "getactivewindow")
        return wid if wid not in excluding and wid in q.windows() else None
    q.wid = cap.wait_until(active, "No active Telegram surface", 5)
    q.reveal()


def video(q, samples):
    info = q.info
    # peerinfo.media loads a real grid with one Video button. Its press
    # publishes "open" to PeerMediaPhotosHistory, which presents the gallery.
    def tile_or_tab(nodes):
        tile = single(nodes, "Video", "push button")
        return tile or single(nodes, "Media", "page tab")
    target = q.find("Video tile or Media tab", tile_or_tab, 12)
    if target[1] == "Media":
        press(target)
    target = q.button("Video", timeout=8)
    q.picture("video-source")
    press(target)
    time.sleep(.65)
    activate_current(q)
    q.button(PIP, timeout=5)
    press(q.button("Pause", timeout=3))
    q.button("Play")
    q.change(POSITION, .38)
    q.reveal()
    info["gallery_volume"] = [q.change("Volume", x)[3] for x in (.25, .80)]
    q.reveal()
    before = q.paused("gallery-paused")
    info["before_return"] = before
    group = q.windows()
    press(q.button(PIP))
    def floating():
        found = [i for i in q.windows()-group if PIP.casefold() in
                 cap.command("xdotool", "getwindowname", i).casefold()]
        if len(found) == 1:
            return found[0]
        fresh = q.windows()-group
        return next(iter(fresh)) if len(fresh) == 1 else None
    q.wid = floating_id = cap.wait_until(floating, "No distinct picture-in-picture window", 5)
    time.sleep(.45)
    q.reveal()
    q.button("Expand")
    info["floating"] = q.paused("floating-paused")
    q.reveal()
    press(q.button("Expand"))
    cap.wait_until(lambda: floating_id not in q.windows(), "Floating window did not close", 5)
    time.sleep(.6)
    activate_current(q, (floating_id,))
    q.button(PIP)
    restored = q.paused("gallery-returned")
    info["after_return"] = restored
    check(max(abs(before-f) for f in (restored, info["floating"])) <= .055, "Paused video position changed")
    check(.12 < before < .78, "Video was not paused midstream")
    press(q.button("Play"))
    q.button("Pause")
    time.sleep(.85)
    resume = q.slider(POSITION)
    info["resumed"] = resume[3]
    check(resume[3] > restored+.035, "Restored video did not progress")
    q.picture("gallery-resumed")


def one(spec):
    cache, seed = Path.home(), Path(spec["seed"])
    kind, app, out = spec["kind"], Path(spec["app"]), Path(spec["out"])
    check(Path.cwd() == cache and cache.name == "run-"+kind and kind in ("voice", "video")
          and seed == cache/"input" and os.environ.get("DISPLAY"), "Expected the private test session")
    os.environ["STRESS_CHAT_CACHE"] = str(cache)
    launcher = cap.load_tools(spec["source"])
    launcher.SEED = seed
    info = dict(kind=kind, rust_only=spec["strict"], media=validate(seed, kind), errors=[])
    count = len(messages(kind))
    log, fallback = cache/"app.log", cache/"fallback.log"
    with cap.process(["openbox", "--sm-disable"]), audio(cache) as samples:
        cap.wait_until(lambda: "window id #" in cap.command("xprop", "-root", "_NET_SUPPORTING_WM_CHECK"), "WM start")
        enable()
        profile, home, peer, env = launcher.isolated(argparse.Namespace(channel=False, count=count, night=False, action="check"), 0)
        check(profile.startswith("stress-") and home.is_relative_to(cache) and peer == cap.PEER
              and not any(k.startswith(("TG_SAMPLE_", "TG_HEADER_")) for k in env), "Not a stock isolated profile")
        env.update(TG_RUST_ONLY=spec["strict"], TG_RUST_UI_FALLBACK=str(fallback), LD_LIBRARY_PATH=str(app.parent))
        cmd = launcher.desktop_command(app, home, profile, peer, False)
        check(cmd[1:] == ["--root", str(home/profile), "--sample", str(seed), "--open",
                          "chat.screen", "--peer", str(cap.PEER), "--day"], "Unexpected Telegram command")
        if kind == "video":
            cmd[cmd.index("chat.screen")] = "peerinfo.media"
        info["screen"] = cmd[cmd.index("--open")+1]
        with log.open("wb") as stream, cap.process(cmd, env, stream) as child:
            cap.verify(child, cmd)
            win = cap.Window(child.pid)
            # StartApp writes stress-peer for chat.screen only. For the media
            # screen require both seed markers followed by the named video tile.
            cap.wait_ready(child, log, lambda: kind == "video" or launcher.opened(home/profile, peer), count, 0)
            cap.verify(child, cmd)
            libs = {Path(s.split(maxsplit=5)[5]) for s in Path(f"/proc/{child.pid}/maps").read_text().splitlines()
                    if s.endswith("/libloom_gpui.so")}
            check(len(libs) == 1 and next(iter(libs)).samefile(app.parent/"libloom_gpui.so"), "Unexpected Loom library")
            q = Probe(win, child, out, info)
            try:
                (voice if kind == "voice" else video)(q, samples)
                cap.verify(child, cmd)
            except Exception as exc:
                info["errors"].append(type(exc).__name__+": "+(str(exc)[:155] if isinstance(exc, RuntimeError) else "input or window failure"))
                if child.poll() is None:
                    cap.verify(child, cmd)
                    with contextlib.suppress(Exception):
                        q.trace("at failure", tree(child.pid))
                    for i, wid in enumerate(sorted(q.windows())[:4]):
                        with contextlib.suppress(Exception):
                            q.wid = wid
                            q.picture("failed-"+str(i))
            finally:
                info["virtual_sink"] = level(samples, 0, 440 if kind == "voice" else 360)
                info["fallback_lines"] = len(fallback.read_bytes().splitlines()) if fallback.exists() else None
                (out/"result.json").write_text(json.dumps(info, indent=2)+"\n")
                (cache/"sample.json").write_text(json.dumps(info))


def run():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("source", "app", "out"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--normal", action="store_true", help="set TG_RUST_ONLY=0 instead of the launcher's 1")
    parser.add_argument("--only", choices=("voice", "video"))
    args = parser.parse_args()
    src, app, dest = (p.resolve() for p in (args.source, args.app, args.out))
    check(app.name == "Telegram" and os.access(app, os.X_OK) and (app.parent/"libloom_gpui.so").is_file(),
          "Expected a full Linux Telegram release with libloom_gpui.so")
    dest.mkdir(parents=True, exist_ok=False)
    failed = []
    with tempfile.TemporaryDirectory(prefix="bar-") as directory:
        root = Path(directory).resolve()
        os.environ["STRESS_CHAT_CACHE"] = str(root)
        launcher = cap.load_tools(src)
        for kind in ([args.only] if args.only else ("voice", "video")):
            cache, out = root/("run-"+kind), dest/kind
            cache.mkdir(mode=0o700)
            out.mkdir()
            seed = cache/"input"
            if kind == "video" and not args.only:
                (root/"run-voice"/"input").rename(seed)
            launcher.fixtures.prepare(seed, messages(kind))
            try:
                row = cap.run_one(cache, dict(source=str(src), app=str(app), out=str(out), seed=str(seed),
                                               strict="0" if args.normal else "1", kind=kind))
            except RuntimeError as err:
                failed.append(kind)
                print(kind, err)
                continue
            print(kind, {k: v for k, v in row.items() if k != "events"})
            if row["errors"]:
                failed.append(kind)
    check(not failed, "Incomplete measurements for "+str(failed))


if __name__ == "__main__":
    os.umask(0o077)
    check(sys.platform == "linux" and os.getuid() != 0, "Unprivileged Linux only")
    cap.offline()
    if sys.argv[1:2] == ["--one"]:
        one(json.loads(sys.argv[2]))
    else:
        run()
