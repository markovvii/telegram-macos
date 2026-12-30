#!/usr/bin/python3
"""Two independent voice checks in disposable X11, AT-SPI and PulseAudio sessions.

Run under the same unprivileged unshare --net wrapper as StableAudio.py.
    python3 -Bu VoiceVolume.py SOURCE /path/to/Telegram NEW_OUTPUT [--normal]
    Add --only volume or --only speaker to run just one case.

Keep Capture.py and StableAudio.py alongside. Use the standard light theme at
1x. Output contains only synthetic screenshots, selected controls and aggregates.
"""
import json
import os
from pathlib import Path
import re
import statistics
import sys
import time

sys.dont_write_bytecode = True
import StableAudio as bar
from Capture import check


def thumb(box, fraction):
    # families/media.loom VolumeControl, runtime/src/controls/seek.rs VerticalTrack.
    x, y, w, h = box
    check((w, h) == (30, 100) and 0 <= fraction <= 1, "Unexpected Volume bounds or value")
    diameter = w - 2*6
    travel = h - 2*11 - diameter
    return x + w//2, y + 11 + diameter//2 + round((1-fraction)*travel)


def ring(raw):
    # Confirm the drawn thumb independently of the reported value. Only read
    # the two sides of the blue ring, excluding the fill in the middle.
    check(len(raw) == 30*100*4, "Unexpected X11 Volume image")
    centers = []
    for left in (6, 18):
        ys = []
        for y in range(10, 90):
            for x in range(left, left+6):
                offset = 4*(30*y+x)
                b, g, r = raw[offset:offset+3]
                if b-r > 55 and b-g > 20 and r < 155:
                    ys.append(y+.5)
        if len(ys) < 14:
            return None
        centers.append(statistics.mean(ys))
    if abs(centers[0]-centers[1]) <= 1.5:
        return round(statistics.mean(centers), 2)


def controls(nodes):
    pair = bar.play_state(nodes, "Pause")
    button = bar.single(nodes, "Volume", "push button")
    sliders = [n for n in nodes if n[0] == "slider" and n[1] == "Volume"]
    if not pair or not button or len(sliders) > 1:
        return None
    return button, pair[1], sliders[0] if sliders else None


def inspect(q, stage):
    button, position, slider = q.find(stage, controls, 1)
    name = button[4].get_name() or ""
    data = dict(speaker=button[2], muted_label=bool(re.search(r"\bmuted\b", name, re.I)),
                progress=position[3], panel=slider is not None, level=slider[3] if slider else None)
    q.info.setdefault("states", {})[stage] = data
    return data


def park(q):
    # Moving to the identified Pause control closes a popover without any click.
    q.hover(bar.middle(q.button("Pause")[2]))
    def clear(nodes):
        state = controls(nodes)
        return state if state and state[2] is None else None
    q.find("no popover", clear, 1.5)
    time.sleep(.14)
    q.find("still no popover", clear, .45)


def open_panel(q, stage):
    speaker = q.button("Volume")
    q.hover(bar.middle(speaker[2]))
    x, y = bar.middle(speaker[2])
    def ready(nodes):
        state = controls(nodes)
        slider = state and state[2]
        if not slider or slider[3] is None:
            return None
        sx, sy, w, h = slider[2]
        if (w, h) == (30, 100) and sx < x < sx+w and sy > y:
            return slider
    first = q.find(stage+" full size", ready, 2)
    time.sleep(.13)
    second = q.find(stage+" settled", ready, .6)
    check(first[2:4] == second[2:4], "Unstable vertical Volume panel")
    q.info[stage] = dict(bounds=second[2], value=second[3])
    q.picture(stage)
    return second


def drag(q, node, target, entry):
    from Xlib.ext import xtest
    _, _, box, before, _ = node
    start, end = thumb(box, before), thumb(box, target)
    check(start != end, "Expected a real change of gain")
    entry.update(start=start, end=end, initial=before)
    q.hover(start)
    time.sleep(.065)
    current = q.slider("Volume", "vertical", timeout=.6)
    check(current[2:4] == node[2:4] and bar.cap.command("xdotool", "getactivewindow") == q.wid,
          "Slider moved or lost focus before drag")
    # Tracking::Slide nudges by delta-y / travel for a thumb grab. A press
    # outside the thumb would only set a value on release.
    steps = max(1, round(abs(target-before)*10))
    d = q.win.d
    xtest.fake_input(d, q.win.x.ButtonPress, 1)
    d.sync()
    try:
        for i in range(1, steps+1):
            q.hover(thumb(box, before+(target-before)*i/steps))
            time.sleep(.065)
            if steps >= 3 and i == steps//2:
                try:
                    mid = q.slider("Volume", "vertical", target=(before+target)/2, tolerance=.115, timeout=.5)
                except RuntimeError:
                    entry["held"] = None
                else:
                    entry["held"] = mid[3]
                    check(mid[2] == box, "Volume bounds changed during drag")
    finally:
        xtest.fake_input(d, q.win.x.ButtonRelease, 1)
        d.sync()


def volume(q, samples):
    _, timeline = bar.started(q)
    park(q)
    node = open_panel(q, "vertical-volume")
    check(abs(node[3]-.8) <= .02, "Fresh sample did not start at the expected 80 percent")
    values = q.info["vertical_volume"] = []
    q.info["gain_confirmed"] = False
    for label, amount in (("loud", .9), ("soft", .5), ("restored", .9)):
        entry = dict(label=label, target=amount)
        values.append(entry)
        drag(q, node, amount, entry)
        entry["audio"] = bar.listen(samples, 440)
        after = q.slider("Volume", "vertical", timeout=.75)
        time.sleep(.10)
        again = q.slider("Volume", "vertical", timeout=.75)
        entry.update(value=again[3], stable=after[3])
        check(node[2] == after[2] == again[2] and abs(again[3]-after[3]) < .003,
              "Gain or slider geometry still changing")
        x, y, w, h = node[2]
        raw = q.surface().get_image(x, y, w, h, q.win.x.ZPixmap, 0xffffffff).data
        actual = entry["painted_center_y"] = ring(raw)
        q.track("vertical-"+label, again)
        check(abs(again[3]-amount) <= .02, "Gain outside requested band at "+label)
        check(actual is not None and abs(actual-(entry["end"][1]-y)) <= 1.5,
              "Painted thumb missed requested center at "+label)
        check(inspect(q, label)["panel"], "Volume disappeared during measurement")
        node = again
    park(q)
    closed = inspect(q, "after exit")
    q.info["after_exit_audio"] = bar.listen(samples, 440)
    final = inspect(q, "after exit settled")
    q.picture("closed-without-press")
    check(not closed["panel"] and not final["panel"] and final["progress"] > timeline[3]+.15,
          "Panel stayed open or the track stopped")
    audio = [v["audio"] for v in values] + [q.info["after_exit_audio"]]
    high = min(audio[i]["median_rms"] for i in (0, 2, 3))
    q.info["gain_confirmed"] = high > 1 and high > 1.35*audio[1]["median_rms"] and all(
        a["chunks"] >= 3 and a["tone_ms"] >= 200 for a in audio)
    check(q.info["gain_confirmed"], "Missing 440 Hz tone or wrong relative gain")
    reopened = open_panel(q, "reopened-volume")
    check(abs(reopened[3]-values[-1]["value"]) <= .02, "Stored gain changed when the panel closed")
    q.info["live_drag_confirmed"] = all(v["held"] is not None and .52 < v["held"] < .88 for v in values[1:])
    check(q.info["live_drag_confirmed"], "No intermediate change during a thumb drag")


def speaker(q, samples):
    # No hover over Volume during either activation. Opening the panel only
    # AFTER both observations lets us read back the actual persisted gain.
    bar.started(q)
    park(q)
    q.info["speaker_confirmed"] = False
    rows = q.info["speaker_diagnostic"] = []
    for stage in ("playing", "muted", "again"):
        before = inspect(q, stage+" before")
        check(not before["panel"], "Unexpected popover before "+stage)
        if stage != "playing":
            button = q.button("Volume")
            check(button[2] == before["speaker"], "Speaker moved before activation")
            bar.press(button)
        at = time.monotonic()
        row = dict(stage=stage)
        rows.append(row)
        for ms in (120, 500, 1150):
            time.sleep(max(0, at+ms/1000-time.monotonic()))
            seen = inspect(q, stage+" "+str(ms))
            check(not seen["panel"], "Unrequested popover during "+stage)
        row["audio"] = bar.level(samples, at+.42, 440)
        row["speaker"] = seen["speaker"]
        row["progress"] = seen["progress"]
        q.picture("speaker-"+stage)
        if stage == "muted":
            check(row["speaker"][2] == 31 and row["audio"]["chunks"] >= 3
                  and not row["audio"]["tone_ms"] and row["audio"]["peak_rms"] <= 1,
                  "First Volume activation did not mute")
    high, again = rows[0]["audio"], rows[-1]["audio"]
    check(rows[-1]["progress"] > rows[0]["progress"]+.08, "Voice playback stopped during mute check")
    check(high["tone_ms"] >= 200 and rows[0]["speaker"][2] == 30, "Missing initial voice tone")
    q.info["speaker_confirmed"] = (again["tone_ms"] >= 200 and again["chunks"] >= 3
                                    and rows[-1]["speaker"][2] == 30)
    readback = open_panel(q, "after-two-presses")
    check(q.info["speaker_confirmed"], "Second Volume activation did not restore audio with popover absent")
    check(abs(readback[3]-.8) <= .02, "Speaker did not restore the original 80 percent")


if __name__ == "__main__":
    os.umask(0o077)
    check(sys.platform == "linux" and os.getuid() != 0, "Unprivileged Linux only")
    bar.cap.offline()
    bar.cap.SCRIPT = Path(__file__).resolve()
    # Reuse the guarded stock seed, Xvfb, private sink, PID and library checks.
    # StableAudio.one dispatches the special 'speaker' case via its volume hook.
    bar.CASES = {"volume": volume, "speaker": speaker}
    bar.volume = speaker
    if sys.argv[1:2] == ["--one"]:
        spec = json.loads(sys.argv[2])
        check(spec["kind"] in bar.CASES, "Unknown voice case")
        bar.one(spec)
    else:
        check("--playback" not in sys.argv, "Only voice gain and speaker checks are supported")
        bar.run()
