#!/usr/bin/python3
"""Use ShiftReturn's two offline cases. Observe the response to ONE Space.

Run as ShiftReturn.py with the same dependencies, then run VerifyPaused.py.
The original pause, frame, slider and PulseAudio assertions run unchanged.
"""
import os
from pathlib import Path
import sys
import time

sys.dont_write_bytecode = True
import FixedSeek as f
import PointerPanel as pointer
import ShiftReturn as shift
from Capture import check


class Probe(shift.ShiftProbe):
    sent = None
    last_motion = None

    def reveal_hidden(self, step, evidence, nodes):
        entry = super().reveal_hidden(step, evidence, nodes)
        if self.mode == "returned":
            self.last_motion = time.monotonic()
        return entry

    def key(self, key):
        if key != "space" or self.frozen is None:
            return super().key(key)
        check(self.sent is None and self.wid == str(self.info["windows"][-1]), "Unexpected resume target")
        self.obs = self.info["resume_probe"] = dict(window=int(self.wid), readings=[], motions=[])
        self.obs["focus_before"] = self.focus()
        begin = time.monotonic()
        if self.last_motion is not None:
            self.obs["last_reveal_ms_before_command"] = round(1000*(begin-self.last_motion), 1)
        super().key(key)
        self.sent = time.monotonic()
        self.obs["command_ms"] = round(1000*(self.sent-begin), 1)

    def focus(self):
        target = self.win.d.get_input_focus().focus
        return int(getattr(target, "id", target))

    def show_controls(self, view):
        # A moving image can outlive the panel. Keep these observations
        # separate from the paused Shift motions checked by VerifyPaused.
        records = self.obs["motions"]
        check(len(records) < 3, "Playback controls kept disappearing")
        moves = []
        records.append(moves)
        g = view.get_geometry()
        with pointer.modifier(self, True):
            for i in (43, 48, 52, 57):
                xy = (g.width*i//100, g.height*42//100)
                self.hover(xy)
                moves.append(pointer.check_pointer(view, xy, True))
        moves.append(pointer.check_pointer(view, xy, False))

    def find(self, step, pick, timeout=4):
        if step == "after Pause":
            start = time.monotonic()
            attempts = self.info["pause_transition"] = []
            def paused(nodes):
                pair = pick(nodes)
                if pair:
                    attempts.append([round(1000*(time.monotonic()-start),1),pair[0][1],pair[1][3]])
                    if pair[0][1] == "Play" and not f.play_state(nodes,"Pause",True):
                        return pair
            return super().find(step, paused, timeout)
        if step not in ("after explicit Play", "progress after Play"):
            return super().find(step, pick, timeout)
        check(self.sent is not None and self.mode == "returned", "Missing explicit Play")
        end = time.monotonic()+timeout
        hidden = False
        while time.monotonic() < end:
            try:
                nodes = f.tree(self.child.pid)
            except f.GLib.Error:
                hidden = False
                time.sleep(.045)
                continue
            ms = round(1000*(time.monotonic()-self.sent), 1)
            view = pointer.active(self)
            check(view.query_pointer().mask == 0, "Held key or button after Play")
            panel = shift.panel(view, self, nodes)
            play = f.play_state(nodes, "Play", True)
            pause = f.play_state(nodes, "Pause", True)
            check(not (play and pause), "Conflicting transport controls")
            pair = pause or play
            self.obs["readings"].append(dict(ms=ms, focus=self.focus(), painted=panel["painted"],
                hidden=panel["hidden"], control=pair[0][1] if pair else None, position=pair[1][3] if pair else None))
            if play and "pause_ms" in self.obs:
                raise RuntimeError("Playback stopped again before timeline advance")
            if pause and panel["painted"]:
                self.obs.setdefault("pause_ms", ms)
                found = pick(nodes)
                if found:
                    self.trace(step, nodes)
                    return found
            if hidden and panel["hidden"]:
                self.show_controls(view)
                hidden = False
            else:
                hidden = panel["hidden"]
            time.sleep(.045)
        raise RuntimeError("No visible playing transport at "+step)


def video(q, samples):
    try:
        shift.video(q, samples)
    finally:
        if q.sent is not None:
            # Discard even the block straddling key-up. Keep diagnostics on failure.
            after = q.sent+.10
            while time.monotonic() < after+1.5 and f.level(samples, after, 360)["tone_ms"] < 300:
                time.sleep(.05)
            span = [s for s in samples if s[0] <= after+1.5]
            q.obs["post_key_audio"] = f.level(span, after, 360)
    check(q.sent is not None, "No resume command")
    sound = q.obs["post_key_audio"]
    check(sound["tone_ms"] >= 300 and sound["peak_rms"] > 1, "No 360 Hz tone after key-up")


if __name__ == "__main__":
    os.umask(0o077)
    check(sys.platform == "linux" and os.getuid() != 0, "Unprivileged Linux only")
    f.cap.offline()
    f.cap.SCRIPT = Path(__file__).resolve()
    f.Probe = Probe
    f.CASES = {"video": video, "fullscreen": video}
    if sys.argv[1:2] == ["--one"]:
        spec = f.json.loads(sys.argv[2])
        check(spec["kind"] in f.CASES, "Unknown return test")
        f.one(spec)
    else:
        check(not any(a.startswith("--p") or a.split("=")[-1] == "speaker" for a in sys.argv[4:]),
              "Use [--normal] [--only video|fullscreen]")
        f.run()
