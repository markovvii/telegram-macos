#!/usr/bin/python3
"""Exercise the Telegram player in a private Linux Xvfb/dbus session.

Run under unshare --net as a non-root runner, beside Capture.py at a27693284:
  /usr/bin/python3 -Bu PlayerReturn.py APP_SOURCE /path/to/Telegram NEW_OUTPUT
  [--normal] [--only voice|volume|speaker|gallery|video|fullscreen]

Use Ubuntu pulseaudio and pulseaudio-utils, python3-gi, gir1.2-atspi-2.0,
at-spi2-core, python3-xlib and python3-pil in addition to the capture tools.
Independent cases check the voice seek, vertical and linear volume, PiP
and fullscreen return. Each process has its own sample account and display.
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
            for i in range(1, 5)] + [dict(kind="gifs", text=VIDEO, author=1, reactions=1)]


def validate(seed, kind):
    plan = json.loads((seed/"stress.json").read_text())
    check(plan["rows"] == messages(kind), "Unexpected synthetic history")
    name = "voice.ogg" if kind == "voice" else "animation.mp4"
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
    for key in ("GIFs","GIF","Animation","Video","Media","Shared Media"):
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
        key = category(name) or (name[:38] if role in ("push button","radio button","page tab","page tab list","list item") else None)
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
    check(node[0] == "push button" or (node[0] in ("page tab", "radio button") and node[1] in ("Media","GIFs")),
          "Expected a named command or Media tab")
    iface = node[4].get_action_iface()
    names = [Atspi.Action.get_action_name(iface, i) for i in range(Atspi.Action.get_n_actions(iface))] if iface else []
    allowed = ("click", "select") if node[1] in ("Media","GIFs") else ("click",)
    chosen = next((name for name in allowed if names.count(name) == 1), None)
    check(chosen and Atspi.Action.do_action(iface, names.index(chosen)),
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
        self.wid = win.wid
        self.gallery = False
        self.bands = {}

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
        if label in ("gallery-paused", "gallery-returned", "gallery-resumed"):
            self.bands[label] = image.crop((b.width//4, b.height//4, 3*b.width//4, b.height//2)).tobytes()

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
        reveal_at = time.monotonic()+.53
        while time.monotonic() < end:
            if self.gallery and time.monotonic() >= reveal_at:
                self.reveal()
                reveal_at = time.monotonic()+.65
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

    def hover(self, xy):
        # XTEST motion, relative to the identified speaker in the owned window.
        from Xlib.ext import xtest
        view = self.surface()
        b = view.get_geometry()
        x, y = xy
        check(0 <= x < b.width and 0 <= y < b.height, "Invalid speaker region")
        old = view.query_pointer()
        d = self.win.d
        xtest.fake_input(d, self.win.x.MotionNotify, x=old.root_x-old.win_x+x, y=old.root_y-old.win_y+y)
        d.sync()
        at = view.query_pointer()
        check(abs(at.win_x-x) <= 2 and abs(at.win_y-y) <= 2, "XTEST hover missed speaker")

    def key(self, key):
        check(self.gallery and self.wid != self.win.wid and key in ("space", "f", "Escape", "Tab", "Return"),
              "Keyboard commands require the separate video viewer")
        self.surface()
        check(cap.command("xdotool", "getactivewindow") == self.wid, "Unfocused video viewer")
        sp.run(["xdotool", "key", "--delay", "35", key], timeout=3, check=True)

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
        time.sleep(.09 if self.gallery and key == 'Volume' else .32)
        n = self.slider(key, axis)
        if abs(n[3]-to) <= .035:
            return n
        self.drag(n, to, vertical)
        def moved(nodes):
            after = single(nodes, key, "slider", axis)
            if after and after[3] is not None and abs(after[3]-to) <= .115:
                if (after[3]-n[3])*(to-n[3]) > 0 and abs(after[3]-n[3]) > .012:
                    return after
        return self.find(key+" moved "+axis, moved, 2.0)

    def paused(self, label):
        play = self.button("Play")
        if self.gallery:
            self.move(middle(play[2]))
        a = self.slider(POSITION)
        time.sleep(.75)
        b = self.slider(POSITION)
        self.button("Play")
        check(abs(a[3]-b[3]) <= .022, "Position advanced on pause")
        self.track(label, b)
        self.picture(label)
        return b[3]


def advanced(q, start, delta, timeout=2.6):
    def moved(nodes):
        n = single(nodes, POSITION, "slider", "horizontal")
        return n[3] if n and n[3] is not None and n[3] > start+delta else None
    return q.find("progress after Play", moved, timeout)


def play_state(nodes, name, require_video=False):
    button = single(nodes, name, "push button")
    timeline = single(nodes, POSITION, "slider", "horizontal")
    if not button or not timeline or timeline[3] is None:
        return None
    if require_video and not single(nodes, "Volume", "slider", "horizontal"):
        return None
    return button, timeline


def started(q, require_video=False):
    # On a cold start the voice panel animates into place while reporting
    # Pause and a near-zero timestamp. Wait both for motion and a settled bar.
    initial = None
    def ready(nodes):
        nonlocal initial
        pair = play_state(nodes, "Pause", require_video)
        if not pair:
            initial = None
            return
        play, position = pair
        signature = (play[2], position[2])
        if initial is None or initial[0] != signature:
            initial = signature, position[3], time.monotonic()
            return
        threshold = .015 if require_video else .025
        if time.monotonic()-initial[2] >= .14 and position[3] >= initial[1]+threshold:
            return pair
    button, timeline = q.find("steady advancing playback", ready, 6)
    q.info["started"] = [initial[1], timeline[3]]
    return button, timeline


def change_transport(q, command):
    # The gallery listens for Space on its active video window. The chat
    # editor also accepts Space, so never send it to the main chat window.
    want = "Play" if command == "Pause" else "Pause"
    for attempt in range(2):
        def read(nodes):
            return play_state(nodes, command, q.gallery) or play_state(nodes, want, q.gallery)
        control, position = q.find("before "+command, read, 2)
        if control[1] == want:
            check(attempt != 0 or (command == "Play" and q.gallery and "initial_position" not in q.info),
                  "Transport changed before "+command)
            return
        action = "space" if q.gallery and not attempt else "click"
        q.info.setdefault("transport", []).append([command, action, position[3]])
        if action == "space":
            q.key("space")
        else:
            press(control)
        try:
            q.find("after "+command, lambda nodes: play_state(nodes, want, q.gallery), 1.10)
            return
        except RuntimeError:
            if attempt:
                raise
            # A second action is allowed only after observing the same button
            # on the same track and confirming the first had no effect.
            now, current = q.find("recheck "+command, read, 1)
            if now[1] == want:
                return
            check(now[2] == control[2] and current[2] == position[2], "Transport moved during command")
            diff = current[3]-position[3]
            check(diff >= .035 if command == "Pause" else abs(diff) <= .016, "Playback state uncertain")


def voice(q, samples):
    started(q)
    q.picture("voice-playing")
    change_transport(q, "Pause")
    q.slider(POSITION)
    high = q.change(POSITION, .72)
    time.sleep(.26)
    earlyHigh = high[3]
    high = q.slider(POSITION)
    check(abs(high[3]-.72) <= .075, "Unexpected paused forward position")
    q.track("voice-forward", high)
    q.picture("voice-forward")
    low = q.change(POSITION, .19)
    check(high[3]-low[3] > .32, "No backward seek")
    time.sleep(.20)
    settled = q.paused("voice-back")
    q.info["voice_seek_early"] = [earlyHigh, low[3]]
    q.info["voice_seek"] = [high[3], settled]
    check(abs(settled-.19) <= .075 and high[3]-settled > .32, "Unexpected paused voice position")
    change_transport(q, "Play")
    start = q.slider(POSITION)[3]
    q.info["resumed"] = [start, advanced(q, start, .008)]
    q.info["live_audio"] = listen(samples, 440)
    check(q.info["live_audio"]["tone_ms"] >= 200, "No voice tone after Play")
    q.picture("voice-resumed")


def listen(samples, tone):
    changed = time.monotonic()
    time.sleep(.90)
    return level(samples, changed+.42, tone)


def gain(q, samples, vertical):
    tag = "vertical" if vertical else "gallery"
    values = q.info[tag+"_volume"] = []
    for label, amount in (("loud", .90), ("soft", .50), ("restored", .90)):
        n = q.change("Volume", amount, vertical=vertical)
        axis = "vertical" if vertical else "horizontal"
        audio = listen(samples, 440 if vertical else 360)
        final = q.slider("Volume", axis)
        time.sleep(.10)
        again = q.slider("Volume", axis)
        entry = dict(value=again[3], early=n[3], stable=final[3], audio=audio)
        check(final[2] == again[2] and abs(again[3]-final[3]) < .003, "Gain still moving after a second")
        check(abs(again[3]-amount) <= (.07 if vertical else .045), "Gain outside requested band")
        n = again
        values.append(entry)
        q.track(tag+"-"+label, n)
        q.button("Pause", timeout=1.5)
    check(min(values[0]["value"], values[2]["value"]) > values[1]["value"]+.35, "Volume not restored")
    if not vertical:
        check(abs(values[1]["value"]-.50) <= .045, "Middle volume did not reach 50 percent")
    loud = min(values[i]["audio"]["median_rms"] for i in (0, 2))
    q.info["gain_confirmed"] = loud > 1 and loud > 1.35*values[1]["audio"]["median_rms"] and all(
        v["audio"]["chunks"] >= 3 and v["audio"]["tone_ms"] >= 200 for v in values)
    check(q.info["gain_confirmed"], "Virtual sink did not confirm the expected gain change")
    q.picture(tag+"-restored")


def volume(q, samples):
    # A click on the speaker mutes audio. Measure it separately from hover.
    started(q)
    q.picture("speaker")
    results = q.info["speaker_diagnostic"] = []
    for stage in ("playing", "muted", "again"):
        if stage != "playing":
            press(q.button("Volume"))
        results.append(dict(stage=stage, audio=listen(samples, 440)))
    high, silent, again = [r["audio"] for r in results]
    q.info["speaker_confirmed"] = min(high["tone_ms"], again["tone_ms"]) >= 200 and (
        silent["chunks"] >= 3 and silent["peak_rms"] <= 1 and silent["tone_ms"] == 0)
    if q.info["kind"] == "speaker":
        check(q.info["speaker_confirmed"], "Mute/unmute did not reach the audio sink")
        return
    for attempt in range(2):
        if attempt:
            # Distinguish a continuously updating anchor from a paused one.
            change_transport(q, "Pause")
            q.move(middle(q.button("Play")[2]))
        else:
            q.move(middle(q.button("Pause")[2]))
        time.sleep(.25)
        target = q.button("Volume")
        x, y, w, h = target[2]
        q.hover(middle(target[2]))
        entered = time.monotonic()
        history = q.info.setdefault("hover_checks", [])
        for ms in (50, 200, 500):
            time.sleep(max(0, entered + ms / 1000 - time.monotonic()))
            stamp = round(1000 * (time.monotonic() - entered))
            try:
                current = tree(q.child.pid)
                q.trace("speaker hover " + str(stamp), current)
                item = single(current, "Volume", "slider", "vertical")
            except GLib.Error:
                item = None
            history.append({"attempt": attempt, "target_ms": ms, "read_ms": stamp,
                            "speaker": target[2], "slider": item[:4] if item else None})
            q.picture("speaker-hover-%d-%d" % (attempt, ms))
        try:
            q.slider("Volume", "vertical", timeout=.85)
        except RuntimeError:
            q.picture("hover-"+str(attempt))
            visible = []
            for wid in sorted(q.windows()):
                view = q.win.d.create_resource_object("window", int(wid))
                geom = view.get_geometry()
                visible.append([wid == q.wid, geom.width, geom.height])
            q.info.setdefault("hover_windows", []).append(visible)
            continue
        q.info["volume_hover"] = "paused" if attempt else "playing"
        q.picture("vertical-volume")
        if attempt:
            change_transport(q, "Play")
            q.slider("Volume", "vertical", timeout=1.5)
        return gain(q, samples, True)
    raise RuntimeError("No accessible vertical Volume slider on two fresh hovers")


def activate_current(q, excluding=()):
    def active():
        wid = cap.command("xdotool", "getactivewindow")
        return wid if wid not in excluding and wid in q.windows() else None
    q.wid = cap.wait_until(active, "No active Telegram surface", 5)
    q.reveal()


def open_gallery(q):
    # GlassSegments reports Media as a radio button on the observed Linux
    # desktop. The tab list is Shared Media. Only one video was seeded.
    def tile_or_tab(nodes):
        tile = single(nodes, "Video", "push button")
        if tile:
            return tile
        if single(nodes, "Shared Media", "page tab list"):
            return single(nodes, "Media", "radio button") or single(nodes, "Media", "page tab")
    target = q.find("Video tile or Media tab", tile_or_tab, 12)
    if target[1] == "Media":
        q.info["tab_role"] = target[0]
        q.picture("before-media")
        press(target)
    target = q.button("Video", timeout=8)
    q.picture("video-source")
    press(target)
    time.sleep(.35)
    activate_current(q, (q.win.wid,))
    q.gallery = True
    play = q.find("Play or Pause in gallery", lambda nodes:
                  single(nodes, "Pause", "push button") or single(nodes, "Play", "push button"), 6)
    if play[1] == "Play":
        # The gallery can first publish a stopped placeholder during loading.
        try:
            q.button("Pause", timeout=.8)
        except RuntimeError:
            change_transport(q, "Play")
    _, timeline = started(q, require_video=True)
    q.info["initial_position"] = timeline[3]
    q.picture("gallery-playing")


def gallery(q, samples):
    open_gallery(q)
    # First measure real sound on the linear track while the clip is playing.
    # Preserve the gain readings even if the later pause test fails.
    gain(q, samples, False)
    change_transport(q, "Pause")
    # Reuse the same paused position for each comparison. The signal measurement
    # spans up to one loop of the six-second sample on a software renderer.
    q.change(POSITION, .38)
    time.sleep(.20)
    q.reveal()
    where = q.paused("gallery-before-gain")
    q.info["position_before_gain"] = where
    check(abs(where - .38) < .045, "Did not reach the fixed paused position")
    values = q.info["paused_volume"] = []
    for x in (.45, .80):
        q.change("Volume", x)
        time.sleep(.20)
        volume = q.slider("Volume")[3]
        check(abs(volume-x) < .045, "Unexpected paused volume")
        values.append(volume)
    q.info["paused_position"] = q.paused("gallery-volume-paused")
    check(.1 < q.info["paused_position"] < .99, "Clip ended before pause")
    check(abs(q.info["paused_position"] - where) <= .012, "Volume change moved the video")


def pip_state(q, expected):
    view = q.surface().get_geometry()
    def ready(nodes):
        frame = single(nodes, PIP, "frame")
        expand = single(nodes, "Expand", "push button")
        paused = play_state(nodes, "Play", True)
        if not (frame and expand and paused) or single(nodes, PIP, "push button"):
            return
        if tuple(frame[2]) != (0, 0, view.width, view.height):
            return
        position = paused[1][3]
        check(abs(position-expected) <= .022, "Position changed in the floating window")
        x, y, w, h = expand[2]
        check(0 <= x < x+w <= view.width and 0 <= y < y+h <= view.height, "Expand is outside PiP")
        return expand, position
    return q.find("paused PiP with Expand", ready, 2)


def was_hidden(q, floating, timeout):
    end = time.monotonic()+timeout
    while time.monotonic() < end:
        visible = q.windows()
        if visible and floating not in visible:
            time.sleep(.10)
            visible = q.windows()
            if visible and floating not in visible:
                return True
        time.sleep(.10)
    return False


def expand_pip(q, original, expected):
    # PortableWindow.makeWay hides the floating panel before showing the viewer.
    # An AT-SPI acknowledgement alone does not establish that the panel closed.
    floating = q.wid
    check(original != floating and q.win.wid != floating, "PiP must own a separate surface")
    first, _ = pip_state(q, expected)
    steps = q.info["expand_attempts"] = []
    for mode in ("hover-then-click", "click", "keyboard"):
        if steps and was_hidden(q, floating, .12):
            return
        check(original not in q.windows(), "Original and floating viewers simultaneously visible")
        current, _ = pip_state(q, expected)
        check(current[2] == first[2], "Expand moved before activation")
        if mode == "hover-then-click":
            q.hover(middle(current[2]))
        if mode == "keyboard":
            # Never key a guessed control. Tab only while the same paused
            # PiP frame is active, then require focus on the named button.
            reached = False
            for _ in range(7):
                candidate, _ = pip_state(q, expected)
                if candidate[4].get_state_set().contains(Atspi.StateType.FOCUSED):
                    reached = True
                    break
                q.key("Tab")
                time.sleep(.15)
            if not reached:
                steps.append(dict(method=mode, focused=False))
                break
        time.sleep(.32)
        # Re-read after the frame settles. Do not send a move or a second
        # input between acquiring this accessible object and invoking it.
        button, position = pip_state(q, expected)
        check(button[2] == first[2], "Expand moved during activation")
        steps.append(dict(method=mode, position=position, window=int(floating)))
        if mode == "keyboard":
            check(button[4].get_state_set().contains(Atspi.StateType.FOCUSED), "Expand lost focus")
            q.key("Return")
        else:
            press(button)
        if was_hidden(q, floating, 1.65):
            return
    check(was_hidden(q, floating, .65), "Floating window did not close after verified Expand")


def compare_frames(q):
    # Appearance only. The sample clip is centered. Skip the playback chrome,
    # avatar and wall clock. Do not use any image to select an input target.
    before, returned, resumed = (q.bands[label] for label in
                                 ("gallery-paused", "gallery-returned", "gallery-resumed"))
    check(len(before) == len(returned) == len(resumed) and before, "Gallery size changed on return")
    def delta(a, b):
        return round(sum(abs(x-y) > 20 for x, y in zip(a, b))/len(a), 6)
    result = q.info["visible_video"] = dict(while_paused=delta(before, returned),
                                             after_play=delta(returned, resumed))
    check(result["while_paused"] < .01, "Returned video does not show the same paused frame")
    check(result["after_play"] > .01, "No visible advance after resuming playback")


def video(q, samples):
    open_gallery(q)
    fullscreen = q.info["kind"] == "fullscreen"
    enter, leave = ("Fullscreen", "Exit Fullscreen") if fullscreen else (PIP, "Expand")
    q.button(enter)
    change_transport(q, "Pause")
    q.change(POSITION, .38)
    time.sleep(.20)
    q.reveal()
    before = q.paused("gallery-paused")
    q.info["before_return"] = before
    paused_since = time.monotonic()
    check(.12 < before < .78, "Video was not paused midstream")
    group = q.windows()
    original = q.wid
    opener = q.button(enter)
    if fullscreen:
        q.key("f")
        time.sleep(.55)
        activate_current(q)
    else:
        press(opener)
        def floating():
            fresh = q.windows()-group
            titled = [i for i in fresh if PIP.casefold() in
                      cap.command("xdotool", "getwindowname", i).casefold()]
            if len(titled) == 1:
                return titled[0]
            return next(iter(fresh)) if len(fresh) == 1 else None
        q.wid = cap.wait_until(floating, "No distinct picture-in-picture window", 5)
        time.sleep(.45)
        q.reveal()
    temporary = q.wid
    q.info["distinct_window"] = original != temporary
    q.button(leave)
    q.info["away"] = q.paused("fullscreen-paused" if fullscreen else "floating-paused")
    check(abs(before-q.info["away"]) <= .055, "Video moved before return")
    if fullscreen:
        q.reveal()
        q.button(leave)
        q.key("Escape")
    else:
        expand_pip(q, original, q.info["away"])
    time.sleep(.45)
    activate_current(q, (q.win.wid,) if fullscreen else (q.win.wid, temporary))
    q.button(enter)
    q.info["windows"] = [int(original), int(temporary), int(q.wid)]
    # Capture the state as observed, before sending any further command.
    def state(nodes):
        return single(nodes, "Play", "push button") or single(nodes, "Pause", "push button")
    observed = q.find("returned Play or Pause", state)
    q.info["returned_control"] = observed[1]
    q.picture("gallery-returned-initial")
    if observed[1] == "Pause":
        q.info["unexpected_playback"] = [q.slider(POSITION)[3]]
        q.move(middle(observed[2]))
        time.sleep(.80)
        q.info["unexpected_playback"].append(q.slider(POSITION)[3])
        q.picture("gallery-returned-playing")
        raise RuntimeError("Video playing on return before any command")
    restored = q.paused("gallery-returned")
    q.info["after_return"] = restored
    paused_audio = q.info["while_paused"] = level(samples, paused_since, 360)
    check(paused_audio["chunks"] >= 3 and paused_audio["tone_ms"] == 0, "Audio resumed while paused")
    check(max(abs(before-f) for f in (restored, q.info["away"])) <= .055, "Paused video position changed")
    change_transport(q, "Play")
    q.info["resumed"] = advanced(q, restored, .05)
    q.picture("gallery-resumed")
    compare_frames(q)


CASES = {"voice": voice, "volume": volume, "gallery": gallery, "video": video, "fullscreen": video}


def one(spec):
    cache, seed = Path.home(), Path(spec["seed"])
    kind, app, out = spec["kind"], Path(spec["app"]), Path(spec["out"])
    media = "gif"
    check(Path.cwd() == cache and cache.name == "run-"+kind and kind in (*CASES, "speaker")
          and seed == cache/"input" and os.environ.get("DISPLAY"), "Expected the private test session")
    os.environ["STRESS_CHAT_CACHE"] = str(cache)
    launcher = cap.load_tools(spec["source"])
    launcher.SEED = seed
    info = dict(kind=kind, rust_only=spec["strict"], media=validate(seed, media), errors=[])
    count = len(messages(media))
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
        if media == "gif":
            cmd[cmd.index("chat.screen")] = "peerinfo.media"
        info["screen"] = cmd[cmd.index("--open")+1]
        with log.open("wb") as stream, cap.process(cmd, env, stream) as child:
            cap.verify(child, cmd)
            win = cap.Window(child.pid)
            # StartApp writes stress-peer for chat.screen only. For the media
            # screen require both seed markers followed by the named video tile.
            cap.wait_ready(child, log, lambda: media == "gif" or launcher.opened(home/profile, peer), count, 0)
            cap.verify(child, cmd)
            libs = {Path(s.split(maxsplit=5)[5]) for s in Path(f"/proc/{child.pid}/maps").read_text().splitlines()
                    if s.endswith("/libloom_gpui.so")}
            check(len(libs) == 1 and next(iter(libs)).samefile(app.parent/"libloom_gpui.so"), "Unexpected Loom library")
            q = Probe(win, child, out, info)
            try:
                (volume if kind == "speaker" else CASES[kind])(q, samples)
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
                info["virtual_sink"] = level(samples, 0, 440 if media == "voice" else 360)
                info["fallback_lines"] = None
                if fallback.exists():
                    known = {s: 0 for s in ("audio.playerbar", "media.volume", "peerinfo.media", "peermedia.photos", "gallery.video")}
                    count = 0
                    with fallback.open("rb") as stream:
                        for count, line in enumerate(stream, 1):
                            for key in known:
                                known[key] += key.encode() in line
                    info.update(fallback_lines=count, mentions=known)
                (out/"result.json").write_text(json.dumps(info, indent=2)+"\n")
                (cache/"sample.json").write_text(json.dumps(info))


def run():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("source", "app", "out"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--normal", action="store_true", help="set TG_RUST_ONLY=0 instead of the launcher's 1")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--only", choices=(*CASES, "speaker"))
    group.add_argument("--playback", action="store_true", help="Voice, video gain, PiP and fullscreen without the separate popover test")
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
        previous = None
        selection = ("voice", "gallery", "video", "fullscreen") if args.playback else CASES
        for kind in ([args.only] if args.only else selection):
            media = "gif"
            cache, out = root/("run-"+kind), dest/kind
            cache.mkdir(mode=0o700)
            out.mkdir()
            seed = cache/"input"
            if previous is not None:
                previous.rename(seed)
            launcher.fixtures.prepare(seed, messages(media))
            previous = seed
            try:
                row = cap.run_one(cache, dict(source=str(src), app=str(app), out=str(out), seed=str(seed),
                                               strict="0" if args.normal else "1", kind=kind))
            except (RuntimeError, sp.TimeoutExpired) as err:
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
