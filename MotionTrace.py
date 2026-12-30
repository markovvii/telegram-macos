#!/usr/bin/python3
"""Compare unmodified and Shift motion over a still video after controls hide.

  python3 -Bu MotionTrace.py SOURCE TELEGRAM NEW_OUTPUT [--normal] [--only plain|shift]

Use the same unprivileged Linux network namespace as FixedSeek.py. Keep it
and Capture.py beside this file. By default run two fresh profiles, reversing
trial order. A Shift reveal never turns a failed ordinary reveal into a pass.
"""
import contextlib
import hashlib
import os
from pathlib import Path
import sys
import time

sys.dont_write_bytecode = True
import FixedSeek as f
from Capture import check


def pixels(view, box, q):
    x, y, w, h = box
    response = view.get_image(x, y, w, h, q.win.x.ZPixmap, 0xffffffff)
    check(response and len(response.data) == 4*w*h, "Invalid sample pixels")
    return response.data


def bar_pixels(data):
    # The progress track is neutral grey and white. Without the panel its
    # rectangle contains the bright underlying testsrc2 colour bars.
    neutral = saturated = white = 0
    for b, g, r in zip(data[::4], data[1::4], data[2::4]):
        lo, hi = min(r, g, b), max(r, g, b)
        neutral += hi-lo < 12 and lo > 10
        saturated += hi-lo > 110
        white += lo > 185
    n = len(data)//4
    return dict(neutral=round(neutral/n, 4), saturated=round(saturated/n, 4), white=white,
                visible=neutral > .75*n and white >= 20, hidden=saturated > .65*n and white < 12)


def check_pointer(view, xy, shifted):
    p = view.query_pointer()
    check(p.same_screen and (p.win_x, p.win_y) == xy and p.mask == int(shifted),
          "Unexpected pointer position, button or modifier mask")
    return [p.win_x, p.win_y, p.mask]


def active(q):
    check(q.gallery and q.wid != q.win.wid and f.cap.command("xdotool", "getactivewindow") == q.wid,
          "The separate video window lost focus")
    return q.surface()


@contextlib.contextmanager
def modifier(q, shifted):
    from Xlib import XK
    from Xlib.ext import xtest
    if not shifted:
        yield
        return
    active(q)
    d, x = q.win.d, q.win.x
    code = d.keysym_to_keycode(XK.string_to_keysym("Shift_L"))
    check(code > 0, "No left Shift in virtual display")
    try:
        xtest.fake_input(d, x.KeyPress, code)
        d.sync()
        yield
    finally:
        xtest.fake_input(d, x.KeyRelease, code)
        d.sync()


class Trial:
    def __init__(self, q, control, slider):
        self.q = q
        self.position = slider[3]
        self.start = time.monotonic()
        self.frame = None
        self.trace = q.info["panel_samples"] = []
        view = active(q)
        g = view.get_geometry()
        check((g.width, g.height) == (1280, 900), "Expected the standard Xvfb viewer at 1x")
        x, y, width, height = slider[2]
        check(width >= 250 and 8 <= height <= 18, "Unexpected timeline geometry")
        self.bar = (x+10, y, width-20, height)
        self.band = (g.width//4, g.height//4, g.width//2, g.height//4)
        # Standard video is 640x360. Use the identified Pause/Play control as
        # the anchor, always above the chrome and far from gallery buttons.
        cx, cy = f.middle(control[2])
        row = cy - 4*control[2][3]
        self.outside = (g.width//8, row)
        self.path = [(cx+dx, row) for dx in (-84, -28, 28, 84)]
        check(all(g.width//4 < x < 3*g.width//4 and g.height//4 < y < g.height//2
                  for x, y in self.path), "Probe path is outside the visible video")
        check(self.outside[0] < g.width//4 and self.band[1]+self.band[3] < control[2][1],
              "Image or pointer overlaps unintended controls")
        off = pixels(view, (self.outside[0]-4, row-4, 9, 9), q)
        check(max(max(off[k::4]) for k in range(3)) < 12, "Outside point is not on the black margin")
        for x, y in self.path:
            patch = pixels(view, (x-4, y-4, 9, 9), q)
            check(max(max(patch[k::4]) for k in range(3)) > 110, "Pointer path missed video")
        q.info.update(probe_box=self.bar, frame_box=self.band, outside=self.outside, path=self.path,
                      paused_position=self.position)
        q.info["initial_bar"] = bar_pixels(pixels(view, self.bar, q))
        check(q.info["initial_bar"]["visible"], "Paused control panel was not painted")

    def read(self, step, xy, shifted=False):
        # Do not call Probe.find here. Its hover retries would invalidate the trial.
        q = self.q
        view = active(q)
        cursor = check_pointer(view, xy, shifted)
        nodes = f.tree(q.child.pid)
        check(any(n[1] in ("Video", "Shared Media", "Close") for n in nodes), "AT-SPI tree unavailable")
        play = f.single(nodes, "Play", "push button")
        seek = f.single(nodes, f.POSITION, "slider", "horizontal")
        check(not any(n[1] == "Pause" for n in nodes), "Transport resumed without a command")
        if seek:
            check(seek[3] is not None and abs(seek[3]-self.position) <= .002, "Paused position changed")
        controls = [n[1] for n in nodes if n[1] in ("Play", "Pause", f.POSITION, f.PIP, "Volume", "Fullscreen")]
        painted = bar_pixels(pixels(view, self.bar, q))
        frame = bytearray(pixels(view, self.band, q))
        del frame[3::4]
        digest = hashlib.sha256(frame).hexdigest()
        if not self.frame:
            self.frame = digest
            q.info["paused_frame_sha256"] = digest
        row = dict(step=step, t=round(time.monotonic()-self.start, 4), pointer=cursor, controls=controls,
                   bar=painted, position=seek[3] if seek else None, frame_sha256=digest, frame_unchanged=digest == self.frame,
                   visible=bool(play and seek and painted["visible"]), hidden=not controls and painted["hidden"])
        self.trace.append(row)
        check(row["frame_unchanged"], "Actual video changed on pause")
        return row

    def run(self, shifted):
        q = self.q
        name = "shift" if shifted else "plain"
        q.hover(self.outside)
        check_pointer(active(q), self.outside, False)
        # Wait beyond the document's 1s controlsIdle deadline. A missing
        # accessible slider alone is not evidence that the scene is hidden.
        time.sleep(.30)
        self.read(name+" settled", self.outside)
        time.sleep(1.10)
        first = self.read(name+" parked", self.outside)
        time.sleep(.20)
        second = self.read(name+" hidden", self.outside)
        q.picture(name+"-hidden")
        check(first["hidden"] and second["hidden"], "Panel did not hide outside the video")
        outcome = q.info.setdefault("trials", {})[name] = dict(hidden=True, revealed=False)
        with modifier(q, shifted):
            # Shift alone must not reveal the panel. Wait equally in both runs.
            time.sleep(.25)
            still = self.read(name+" before motion", self.outside, shifted)
            outcome["hidden_before_motion"] = still["hidden"]
            check(still["hidden"], "Panel appeared without motion")
            begin = time.monotonic()
            for i, point in enumerate(self.path):
                q.hover(point)
                check_pointer(active(q), point, shifted)
                time.sleep(.12)
                sample = self.read(name+" move "+str(i), point, shifted)
                if sample["visible"]:
                    outcome.setdefault("first_visible_ms", round((time.monotonic()-begin)*1000, 2))
            time.sleep(.17)
            end = self.read(name+" end", self.path[-1], shifted)
            if end["visible"]:
                outcome.setdefault("first_visible_ms", round((time.monotonic()-begin)*1000, 2))
            outcome.update(revealed=end["visible"], position=end["position"],
                           hidden_after_motion=end["hidden"])
            q.picture(name+"-after-motion")
        check_pointer(active(q), self.path[-1], False)



def panel(q, samples):
    f.open_gallery(q)
    _, moving = q.find("advancing before Space", lambda ns: f.play_state(ns, "Pause", True), 1.5)
    q.info["transport"] = [["Pause", "space", moving[3]]]
    q.key("space")
    control, slider = q.find("paused after Space", lambda ns: f.play_state(ns, "Play", True), 1.5)
    paused_since = time.monotonic()
    check(.01 < slider[3] < .85 and slider[3] >= moving[3]-.002, "Unexpected pause progress")
    probe = Trial(q, control, slider)
    q.picture("paused-visible")
    first = q.info["kind"]
    order = q.info["trial_order"] = [first, "shift" if first == "plain" else "plain"]
    for name in order:
        cursor = Path("app.log").stat().st_size
        probe.run(name == "shift")
        with open("app.log", "rb") as trace:
            trace.seek(cursor)
            payload = trace.read()
        route = os.environ["QA_DELIVER_MOTION"]
        check(route in ("force","default"), "Unexpected diagnostic mode")
        counts = {kind: payload.count(b"QA_TRAVEL_"+kind.encode()) for kind in ("FORCED","SKIPPED","HOST")}
        q.info["trials"][name].update(delivery=route, counts=counts)
        print(name, route, counts, flush=True)
    trials = q.info["trials"]
    shown = [name for name in ("plain", "shift") if trials[name]["revealed"]]
    q.info["comparison"] = {0: "neither", 1: "only_"+"".join(shown), 2: "both"}[len(shown)]
    quiet_start = paused_since+.30
    audio = q.info["playing_audio"] = f.level([s for s in samples if s[0] < quiet_start], 0, 360)
    quiet = q.info["paused_audio"] = f.level(samples, quiet_start, 360)
    check(audio["tone_ms"] >= 200 and audio["peak_rms"] > 1, "Missing sample audio before pause")
    check(quiet["chunks"] >= 25 and quiet["tone_ms"] == 0 and quiet["peak_rms"] <= 1,
          "Missing monitor samples or audible playback on pause")
    check(trials["plain"]["revealed"], "Ordinary motion did not restore the paused controls")
    check(trials["shift"]["revealed"], "Shift motion did not restore the paused controls")


if __name__ == "__main__":
    os.umask(0o077)
    check(sys.platform == "linux" and os.getuid() != 0, "Unprivileged Linux only")
    f.cap.offline()
    f.cap.SCRIPT = Path(__file__).resolve()
    f.CASES = {"plain": panel, "shift": panel}
    if sys.argv[1:2] == ["--one"]:
        spec = f.json.loads(sys.argv[2])
        check(spec["kind"] in f.CASES, "Unknown trial order")
        f.one(spec)
    else:
        check(not any(a.startswith("--p") or a.split("=")[-1] == "speaker" for a in sys.argv[4:]),
              "Expected an optional --normal and --only plain|shift")
        f.run()
