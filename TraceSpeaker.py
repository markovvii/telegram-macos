#!/usr/bin/python3
"""Compare two accessible activations with two button clicks in fresh isolated voice samples."""
import json
import os
from pathlib import Path
import re
import sys
import time

sys.dont_write_bytecode = True
import StableAudio as bar
from Capture import check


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


def mouse(q, button):
    from Xlib.ext import xtest
    check(button[0] == "push button" and button[1] == "Volume", "Wrong speaker")
    check(bar.cap.command("xdotool", "getactivewindow") == q.wid, "Unfocused player")
    q.hover(bar.middle(button[2]))
    time.sleep(.09)
    check(q.button("Volume")[2] == button[2], "Moved before click")
    d = q.win.d
    xtest.fake_input(d, q.win.x.ButtonPress, 1)
    d.sync()
    try:
        time.sleep(.085)
    finally:
        xtest.fake_input(d, q.win.x.ButtonRelease, 1)
        d.sync()
    time.sleep(.1)
    q.hover(bar.middle(q.button("Pause")[2]))


def speaker(q, samples):
    bar.started(q)
    park(q)
    accessible = q.info["kind"] == "speaker"
    q.info["action"] = "AT-SPI click" if accessible else "X11 click"
    rows = q.info["speaker_diagnostic"] = []
    for stage in ("playing", "muted", "again"):
        before = inspect(q, stage+" before")
        cursor = Path("app.log").stat().st_size
        if stage != "playing":
            button = q.button("Volume")
            check(button[2] == before["speaker"], "Speaker moved")
            if accessible:
                bar.press(button)
            else:
                mouse(q, button)
        at = time.monotonic()
        row = dict(stage=stage)
        rows.append(row)
        for ms in (120, 500, 1400):
            time.sleep(max(0, at+ms/1000-time.monotonic()))
            seen = inspect(q, stage+" "+str(ms))
        row.update(audio=bar.level(samples, at+.52, 440), speaker=seen["speaker"], progress=seen["progress"], panel=seen["panel"])
        with open("app.log","rb") as trace:
            trace.seek(cursor)
            row["bridge"] = [s.decode("ascii") for s in re.findall(rb"QA_BUTTON [A-Z_]+(?: [0-9]+)*",trace.read())]
        print(stage, row["audio"]["tone_ms"], row["bridge"], flush=True)
        q.picture("speaker-"+stage)

    loud, mute, back = [r["audio"] for r in rows]
    check(rows[-1]["progress"] > rows[0]["progress"]+.12, "Playback stopped")
    check(all(r["audio"]["chunks"] >= 4 for r in rows), "Too few audio samples")
    check(loud["tone_ms"] >= 300 and back["tone_ms"] >= 300, "Voice missing before or after")
    check(mute["peak_rms"] <= 1 and not mute["tone_ms"], "Voice still playing on mute")
    q.info["speaker_confirmed"] = True


if __name__ == "__main__":
    os.umask(0o077)
    check(sys.platform == "linux" and os.getuid() != 0, "Unprivileged Linux only")
    bar.cap.offline()
    bar.cap.SCRIPT = Path(__file__).resolve()
    # Reuse the guarded stock seed, Xvfb, private sink, PID and library checks.
    # StableAudio.one dispatches the special 'speaker' case via its volume hook.
    bar.CASES = {"volume": speaker, "speaker": speaker}
    bar.volume = speaker
    if sys.argv[1:2] == ["--one"]:
        spec = json.loads(sys.argv[2])
        check(spec["kind"] in bar.CASES, "Unknown voice case")
        bar.one(spec)
    else:
        check("--playback" not in sys.argv, "Only voice gain and speaker checks are supported")
        bar.run()
