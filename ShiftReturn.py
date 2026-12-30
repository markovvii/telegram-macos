#!/usr/bin/python3
"""Measure a paused return despite the independently tested panel-hover fault.

  python3 -Bu ShiftReturn.py SOURCE TELEGRAM NEW_OUTPUT [--normal] [--only video|fullscreen]

Run under unshare --net as for ReturnVideo.py. Keep ReturnVideo.py, FixedSeek.py,
PointerPanel.py and Capture.py beside this script. Only the two return scenarios
run. A pass here makes no claim that ordinary motion reveals the panel.
"""
import os
from pathlib import Path
import subprocess as sp
import sys
import time

sys.dont_write_bytecode = True
import FixedSeek as f
import PointerPanel as pointer
import ReturnVideo as r
from Capture import check


def panel(view, q, nodes):
    # The same 1x sample surfaces as in the paired reference run. Only use
    # these track pixels for visibility, never as an action target.
    g = view.get_geometry()
    w, h = g.width, g.height
    pip = q.mode == "floating"
    if pip:
        frame = f.single(nodes, f.PIP, "frame")
        anchored = frame is not None and tuple(frame[2]) == (0, 0, w, h)
        check((w, h) == (445, 250), "Unexpected PiP surface")
        box = (15, h-10, w-30, 5)
    else:
        anchored = bool(f.single(nodes, "Close", "push button"))
        check((w, h) == (1280, 900), "Unexpected viewer surface")
        x, y, width, height = q.gallery_track
        box = (x+10, h-53 if q.mode == "fullscreen" else y, width-20, height)
    bar = pointer.bar_pixels(pointer.pixels(view, box, q))
    if pip:
        # The floating track is translucent. Its white filled segment sits
        # on dimmed video, unlike the opaque grey track in the larger views.
        bar["visible"] = bar["white"] >= 40 and bar["saturated"] < .05
    present = any(n[1] in (f.POSITION, "Play", "Pause", "Volume", "Expand", "Fullscreen",
                           "Exit Fullscreen", "Mute", "Unmute") or
                  (n[1] == f.PIP and n[0] == "push button") for n in nodes)
    return dict(box=box, pixels=bar, hidden=anchored and not present and bar["hidden"],
                painted=anchored and present and bar["visible"])


class ShiftProbe(f.Probe):
    frozen = None
    mode = "gallery"

    def unmodified(self, action):
        mask = self.surface().query_pointer().mask
        self.info.setdefault("action_masks", []).append([action, int(self.wid), mask])
        check(mask == 0, "Held modifier or mouse button before "+action)

    def key(self, key):
        self.unmodified("key "+key)
        if key == "space" and self.frozen is not None:
            check(self.info["transport"][-1][:2] == ["Play", "space"] and self.mode == "returned",
                  "Unexpected command while paused")
            # Include any extra time spent revealing before explicit Play.
            sound = self.info["until_play_audio"] = f.level(self.samples, self.silent_from, 360)
            check(sound["chunks"] >= 25 and sound["tone_ms"] == 0 and sound["peak_rms"] <= 1,
                  "Audio changed while waiting for Play")
            self.frozen = None
        super().key(key)

    def button(self, name, timeout=4):
        if self.frozen is not None:
            if name in ("Expand", "Exit Fullscreen"):
                self.mode = "floating" if name == "Expand" else "fullscreen"
            elif name in (f.PIP, "Fullscreen") and self.mode in ("floating", "fullscreen"):
                self.mode = "returned"
        return super().button(name, timeout)

    def reveal_hidden(self, step, evidence, nodes):
        items = self.info["shift_motion"]
        check(len(items) < 10, "Panel kept disappearing during the same return")
        label = self.mode+"-hidden-"+str(len(items)+1)
        self.trace(label, nodes)
        self.picture(label)
        entry = dict(step=step, window=int(self.wid), mode=self.mode, image=label,
                     before=evidence, moves=[], recovered=False)
        items.append(entry)
        view = pointer.active(self)
        g = view.get_geometry()
        check(view.query_pointer().mask == 0, "Unexpected input before motion")
        # A short pass across the image. No wait for controls, lookup, click,
        # transport command, or accessibility action while Shift is down.
        points = [(g.width*i//100, g.height*42//100) for i in (43, 48, 52, 57)]
        with pointer.modifier(self, True):
            for point in points:
                self.hover(point)
                entry["moves"].append(pointer.check_pointer(view, point, True))
        entry["released"] = pointer.check_pointer(view, points[-1], False)
        return entry

    def find(self, step, pick, timeout=4):
        if self.frozen is None:
            result = super().find(step, pick, timeout)
            if step == "after Pause":
                self.frozen = result[1][3]
                self.gallery_track = result[1][2]
                self.silent_from = time.monotonic()+.30
                self.info["frozen_position"] = self.frozen
            return result
        # While paused never use Probe.find's periodic blind motion. Check
        # every observed transport state, including intermediate reveals.
        deadline = time.monotonic()+timeout
        current, previous_hidden, motion = [], False, None
        while time.monotonic() < deadline:
            view = self.surface()
            try:
                current = f.tree(self.child.pid)
            except f.GLib.Error:
                previous_hidden = False
                time.sleep(.045)
                continue
            check(not any(n[1] == "Pause" for n in current),
                  "Playback started before explicit Play during "+step)
            for node in current:
                if node[1] == f.POSITION:
                    check(node[3] is not None and abs(node[3]-self.frozen) <= .002,
                          "Position changed before explicit Play during "+step)
            state = panel(view, self, current)
            found = pick(current)
            if found and state["painted"] and f.play_state(current, "Play", True):
                self.trace(step, current)
                if motion:
                    motion.update(recovered=True, after=state,
                                  position=f.single(current, f.POSITION, "slider", "horizontal")[3])
                return found
            if state["hidden"] and previous_hidden and motion is None:
                motion = self.reveal_hidden(step, state, current)
            previous_hidden = state["hidden"]
            time.sleep(.050)
        self.trace(step+" missing", current)
        raise RuntimeError("Missing or unpainted paused control during "+step)


def inspect_frames(q):
    # ReturnVideo.compare already checks six settled pictures and resumed
    # playback. Also measure the first return and every pre-motion picture.
    # On a failed transition still preserve the partial frame evidence.
    files = sorted(q.out.glob("*-hidden-*.png"))
    for name in ("gallery-first-return", "gallery-paused", "floating-paused",
                 "fullscreen-paused", "gallery-returned", "gallery-resumed"):
        file = q.out/(name+".png")
        if file.is_file():
            files.append(file)
    if not files:
        return
    raw = sp.check_output(["ffmpeg", "-v", "error", "-nostdin", "-threads", "1",
                           "-i", str(Path.home()/"input/video.mp4"), "-an",
                           "-vf", "scale=160:90:flags=area", "-pix_fmt", "rgb24",
                           "-f", "rawvideo", "pipe:1"], timeout=15)
    models = r.reference(raw)
    frames = q.info.setdefault("source_frames", {})
    for file in files:
        if file.stem not in frames:
            frames[file.stem] = r.source_frame(file, models, file.stem.split("-")[0])
    check("gallery-paused" in frames, "No reference frame before transition")
    index = frames["gallery-paused"]["source"]
    for name, result in frames.items():
        check(result["ratio"] < .8, "Ambiguous sample frame "+name)
        if name != "gallery-resumed":
            check(result["source"] == index, "Paused picture changed at "+name)


def video(q, samples):
    q.samples = samples
    q.info.update(shift_motion=[], diagnostic="conditional Shift motion only on a hidden panel")
    original_press = f.press
    def press(node):
        q.unmodified("action "+node[1])
        return original_press(node)
    f.press = press
    try:
        # Keep the original pause, hold, return, playback and audio tests.
        r.video(q, samples)
    except Exception:
        if q.frozen is not None:
            q.info["audio_until_failure"] = f.level(samples, q.silent_from, 360)
        try:
            inspect_frames(q)
        except Exception as exc:
            q.info["frame_error"] = str(exc)[:155]
        raise
    finally:
        f.press = original_press
    check("until_play_audio" in q.info and q.mode == "returned", "Paused return was not observed")
    check(all(item["recovered"] for item in q.info["shift_motion"]), "Incomplete panel recovery")
    inspect_frames(q)


if __name__ == "__main__":
    os.umask(0o077)
    check(sys.platform == "linux" and os.getuid() != 0, "Unprivileged Linux only")
    f.cap.offline()
    f.cap.SCRIPT = Path(__file__).resolve()
    f.Probe = ShiftProbe
    f.CASES = {"video": video, "fullscreen": video}
    if sys.argv[1:2] == ["--one"]:
        spec = f.json.loads(sys.argv[2])
        check(spec["kind"] in f.CASES, "Unknown return test")
        f.one(spec)
    else:
        check(not any(a.startswith("--p") or a.split("=")[-1] == "speaker" for a in sys.argv[4:]),
              "Expected an optional --normal and --only video|fullscreen")
        f.run()
