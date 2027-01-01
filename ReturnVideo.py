#!/usr/bin/python3
"""Check paused video on real PiP/fullscreen transitions, separate from a cold seek.

python3 -Bu ReturnVideo.py APP_SOURCE /path/to/Telegram NEW_OUTPUT [--normal]
  [--returns | --playback | --only video|fullscreen|early|voice|gallery|volume|speaker]

Run under unshare --net as for FixedSeek.py, keeping it and Capture.py beside
this file. --returns runs two return cases and the original early-seek check
in three independent profiles. --playback also runs voice and gallery gain.
"""
import os
from pathlib import Path
import subprocess as sp
import sys
import time

sys.dont_write_bytecode = True
import FixedSeek as f
from Capture import check


def signature(image):
    # RGB 160 x 90. Ignore the centre Play button, controls, captions, rounded
    # corners, and outer borders. Normalize the dim overlay over a PiP picture.
    area = b"".join(image[(y*160+a)*3:(y*160+b)*3] for y in range(13,57)
                    for a,b in ((3,67), (93,157)))
    peak = max(area)
    check(peak > 60, "Video area is blank")
    code = bytes((1 << (min(255, round(v*255/peak))//32))-1 for v in range(256))
    return int.from_bytes(area.translate(code), "little")


def reference(raw):
    stride = 160*90*3
    check(len(raw) == stride*144, "Expected 144 frames of 24 Hz sample video")
    models = [signature(raw[i:i+stride]) for i in range(0, len(raw), stride)]
    dynamic = 0
    for model in models:
        dynamic |= model ^ models[0]
    return models, dynamic


def identify(frame, models, dynamic):
    distances = [((frame ^ m) & dynamic).bit_count() for m in models]
    best = min(range(len(distances)), key=distances.__getitem__)
    other = min(d for i, d in enumerate(distances) if abs(i-best) > 2)
    return dict(source=best, error=distances[best], ratio=round(distances[best]/max(1, other), 4))


def source_frame(file, models, mode):
    from PIL import Image
    with Image.open(file) as im:
        w, h = im.size
        if mode == "floating":
            rect = (0, 0, w, h)
        elif mode == "fullscreen":
            top = (h - round(w * 9/16)) // 2
            rect = (0, top, w, h-top)
        else:
            # At 1x the viewer keeps the 640x360 source at its native size.
            # Locate its first saturated scanline above the transport panel.
            x = (w-640)//2
            pixels = im.load()
            def colored(y):
                samples = [pixels[x+i, y] for i in range(53, 640, 107)]
                return sum(max(rgb)-min(rgb) > 160 for rgb in samples) >= 5
            top = next((y for y in range(h-359) if colored(y)), None)
            check(top is not None, "No source colour bars in gallery")
            rect = (x, top, x+640, top+360)
        screen = im.crop(rect).convert("RGB").resize((160, 90), Image.Resampling.BOX)
        result = identify(signature(screen.tobytes()), *models)
        result["box"] = rect
        return result


def compare(q, away):
    # Decode the actual seed only after interaction. Never derive targets for
    # input from the video, and never rely on the control label alone.
    raw = sp.check_output(["ffmpeg", "-v", "error", "-nostdin", "-threads", "1",
                           "-i", str(Path.home()/"input/video.mp4"), "-an",
                           "-vf", "scale=160:90:flags=area", "-pix_fmt", "rgb24",
                           "-f", "rawvideo", "pipe:1"], timeout=15)
    models = reference(raw)
    labels = ["gallery-paused", away, "gallery-returned"]
    names = [name+suffix for name in labels for suffix in ("-initial", "")]
    frames = q.info["source_frames"] = {}
    for name in names + ["gallery-resumed"]:
        frames[name] = source_frame(q.out/(name+".png"), models, name.split("-")[0])
    check(all(frame["ratio"] < .8 for frame in frames.values()), "Ambiguous sample frame")
    index = frames["gallery-paused"]["source"]
    check(all(frames[name]["source"] == index for name in names), "Paused source frame changed")
    check(abs(index - q.info["before_return"] * 144) <= 3, "Frame disagrees with timeline")
    check(frames["gallery-resumed"]["source"] >= index+4, "No source-frame advance after Play")
    f.compare_frames(q)


def require_state(q, step, expected):
    def read(nodes):
        return f.play_state(nodes, "Play", True) or f.play_state(nodes, "Pause", True)
    button, slider = q.find(step, read, 2)
    check(button[1] == expected, step+" had unexpected transport state "+button[1])
    return button, slider


def hold(q, label, reference_position=None):
    control, slider = require_state(q, label+" initial state", "Play")
    if label == "gallery-returned":
        q.info["returned_control"] = control[1]
    # No pause command or seek is permitted between the three holds.
    q.hover(f.middle(control[2]))
    time.sleep(.28)
    q.picture(label+"-initial")
    positions = q.info.setdefault("holds", {})[label] = [slider[3]]
    expected = reference_position if reference_position is not None else slider[3]
    for i in range(4):
        time.sleep(.22)
        control, slider = require_state(q, label+" paused sample "+str(i), "Play")
        positions.append(slider[3])
    q.track(label, slider)
    q.picture(label)
    check(max(abs(p-expected) for p in positions) <= .002, label+" moved on pause")
    return slider[3]


def confirm_key(q, step, expected):
    start = time.monotonic()
    q.key("space")
    reads = q.info.setdefault("key_replies_ms", {})[step] = []
    def query(nodes):
        response = f.play_state(nodes, "Play", True) or f.play_state(nodes, "Pause", True)
        reads.append([round(1000 * (time.monotonic()-start), 1), response[0][1] if response else None, response[1][3] if response else None])
        if response and response[0][1] == expected:
            return response
    return q.find(step, query, 1.10)

def natural_pause(q, samples):
    # A seek is not a prerequisite for returning a paused video. Acquire the
    # actual Pause control and stay over it while the picture reaches mid-clip.
    begin = time.monotonic()
    positions = q.info["natural_progress"] = []
    while time.monotonic() - begin < 4:
        pause, slider = require_state(q, "playing to midpoint", "Pause")
        positions.append(slider[3])
        if slider[3] >= .325:
            break
        x, y = f.middle(pause[2])
        q.hover((x + (2 if len(positions) % 2 else -2), y))
        time.sleep(.14)
    check(.325 <= positions[-1] < .60 and positions[-1] > positions[0] + .12,
          "Did not reach mid-clip through normal playback")
    sound = q.info["before_pause_audio"] = f.level(samples, begin, 360)
    check(sound["tone_ms"] >= 300 and sound["peak_rms"] > 1, "No initial video tone")
    q.info.setdefault("transport", []).append(["Pause", "space", positions[-1]])
    _, slider = confirm_key(q, "after Pause", "Play")
    check(.30 <= slider[3] < .65, "Video did not pause near its midpoint")
    return time.monotonic(), slider[3]


def resume(q, samples, paused_since, restored):
    # Allow for only the first three 100 ms blocks of audio already queued
    # when Pause was pressed. Include both transitions in the monitored span.
    sound = q.info["while_paused"] = f.level(samples, paused_since+.30, 360)
    check(sound["chunks"] >= 25 and sound["tone_ms"] == 0 and sound["peak_rms"] <= 1,
          "Sound detected on pause or insufficient monitor coverage")
    _, slider = require_state(q, "before explicit Play", "Play")
    check(abs(slider[3]-restored) <= .002, "Timeline moved before Play")
    q.info["transport"].append(["Play", "space", slider[3]])
    start = time.monotonic()
    confirm_key(q, "after explicit Play", "Pause")
    q.info["resumed"] = f.advanced(q, restored, .05)
    q.picture("gallery-resumed")
    until = time.monotonic()+1.6
    while time.monotonic() < until and f.level(samples, start, 360)["tone_ms"] < 300:
        time.sleep(.055)
    sound = q.info["resumed_audio"] = f.level(samples, start, 360)
    check(sound["tone_ms"] >= 300 and sound["peak_rms"] > 1, "No video tone after Play")


def video(q, samples):
    f.open_gallery(q)
    fullscreen = q.info["kind"] == "fullscreen"
    enter, leave = ("Fullscreen", "Exit Fullscreen") if fullscreen else (f.PIP, "Expand")
    q.button(enter)
    paused_since, frozen = natural_pause(q, samples)
    before = q.info["before_return"] = hold(q, "gallery-paused", frozen)
    original, group = q.wid, q.windows()
    opener = q.button(enter)
    if fullscreen:
        q.key("f")
        time.sleep(.55)
        f.activate_current(q, (q.win.wid,))
    else:
        f.press(opener)
        def floating():
            fresh = q.windows()-group
            titled = [wid for wid in fresh if f.PIP.casefold() in
                      f.cap.command("xdotool", "getwindowname", wid).casefold()]
            if len(titled) == 1:
                return titled[0]
            return next(iter(fresh)) if len(fresh) == 1 else None
        q.wid = f.cap.wait_until(floating, "No distinct picture-in-picture window", 5)
        time.sleep(.45)
        q.reveal()
    temporary = q.wid
    q.info["distinct_window"] = original != temporary
    q.button(leave)
    away = "fullscreen-paused" if fullscreen else "floating-paused"
    q.info["away"] = hold(q, away, before)
    if fullscreen:
        q.button(leave)
        q.key("Escape")
    else:
        f.expand_pip(q, original, before)
    time.sleep(.45)
    f.activate_current(q, (q.win.wid,) if fullscreen else (q.win.wid, temporary))
    q.info["windows"] = [int(original), int(temporary), int(q.wid)]
    q.button(enter)
    observed = q.find("returned Play or Pause", lambda ns:
                      f.single(ns, "Play", "push button") or f.single(ns, "Pause", "push button"))
    q.info["returned_control"] = observed[1]
    q.picture("gallery-first-return")
    check(observed[1] == "Play", "Returned video started without a user command")
    restored = q.info["after_return"] = hold(q, "gallery-returned", before)
    resume(q, samples, paused_since, restored)
    compare(q, away)


def early(q, samples):
    # Reproduce FixedSeek.video up to the original failure, in a fresh process.
    # A later reveal is diagnostic only. A failed initial seek still fails CI.
    f.open_gallery(q)
    q.button(f.PIP)
    f.change_transport(q, "Pause")
    try:
        q.change(f.POSITION, .38)
    except RuntimeError:
        q.picture("early-failure")
        last = next((t for e in reversed(q.events) for t in e["targets"]
                     if t[0:2] == ("push button", "Play")), None)
        diagnostic = q.info["early_reveal"] = []
        if last:
            x, y = f.middle(last[2])
            for dx in (-3, 3, 0):
                q.hover((x+dx, y))
                time.sleep(.16)
                nodes = f.tree(q.child.pid)
                q.trace("XTEST hover over previous Play", nodes)
                current = f.single(nodes, f.POSITION, "slider", "horizontal")
                diagnostic.append(current[3] if current else None)
        q.picture("early-after-hover")
        raise
    time.sleep(.20)
    q.reveal()
    where = q.info["early_position"] = q.paused("early-paused")
    check(abs(where-.38) <= .045, "Early seek did not reach requested position")


def gif_probe(q, samples):
    from PIL import Image, ImageChops
    def pick(nodes):
        for label in ('GIFs', 'GIF', 'Animation'):
            for role in ('radio button', 'page tab', 'push button'):
                target = f.single(nodes, label, role)
                if target:
                    return target
    node = q.find("GIF tab or button", pick, 5)
    q.picture("tabs")
    if node[0] != "push button":
        f.press(node)
        node = q.find("Open GIF", lambda ns:f.single(ns,"GIF","push button") or f.single(ns,"Animation","push button") or f.single(ns,"Video","push button"), 5)
    q.picture("grid")
    q.info['target']=node[:4]
    f.press(node)
    time.sleep(.5)
    f.activate_current(q, (q.win.wid,))
    check(q.wid != q.win.wid and q.wid in q.windows(), "Animation did not open a separate window")
    q.gallery = True
    q.picture("first")
    q.info["windows"]=[int(q.win.wid),int(q.wid)]
    def sample():
        view=q.surface()
        g=view.get_geometry()
        w=min(192,g.width,g.height)
        raw=view.get_image((g.width-w)//2,(g.height-w)//2,w,w,q.win.x.ZPixmap,0xffffffff).data
        return Image.frombytes("RGB",(w,w),raw,"raw","BGRX")
    begin=time.monotonic()
    before=sample()
    changes=[]
    for i in range(41):
        time.sleep(.23)
        frame=sample()
        diff=sum(ImageChops.difference(frame,before).convert('L').histogram()[12:])
        changes.append([round(time.monotonic()-begin,3),diff])
        before=frame
        if i in (6,20,32,40):q.picture("sample-"+str(i))
    q.info['changes']=changes
    q.info["gif_audio"]=f.level(samples,begin,360)
    check(sum(n>128 for t,n in changes if 1<t<5)>=8 and sum(n>128 for t,n in changes if 7<t<10)>=4,"Animation lost motion around end of file")
    check(q.info["gif_audio"]["chunks"]>=60 and q.info["gif_audio"]["peak_rms"]<=1,"Animated media should be silent")
    q.key("Escape")
    f.cap.wait_until(lambda: q.wid not in q.windows(), "Animation viewer close")
    check(q.win.wid in q.windows() and q.child.poll() is None, "Did not return to gallery")
    q.info['dismissed']=True

if __name__ == "__main__":
    os.umask(0o077)
    check(sys.platform == "linux" and os.getuid() != 0, "Unprivileged Linux only")
    f.cap.offline()
    f.cap.SCRIPT = Path(__file__).resolve()
    f.CASES = {"gif":gif_probe}
    if sys.argv[1:2] == ["--one"]:
        f.one(f.json.loads(sys.argv[2]))
    else:
        modes = [s for s in ("--returns", "--playback", "--only") if s in sys.argv]
        check(len(modes) <= 1, "Choose one case selection")
        if "--returns" in modes or "--playback" in modes:
            selection = ("gif",)
            if "--playback" in modes:
                selection = ("gif",)
            sys.argv.remove(modes[0])
            f.CASES = {key: f.CASES[key] for key in selection}
        f.run()
