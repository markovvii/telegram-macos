#!/usr/bin/env python3
"""Read-only check of ReturnVideo or ShiftReturn evidence. Requires Pillow.

    python3 -B VerifyPaused.py PATH  # PATH contains video/ and fullscreen/
"""
import json
from pathlib import Path
import sys

from PIL import Image, ImageChops


def check(ok, message):
    if not ok:
        raise ValueError(message)


def crop(image, box):
    left, top, right, bottom = box
    check(0 <= left < right <= image.width and 0 <= top < bottom <= image.height,
          f"Invalid rectangle {box} for {image.size}")
    return image.crop(box)


def measure(image, targets, playing):
    # The AT-SPI slider supplies its own window-relative rectangle.
    _, _, (x, y, w, h), position = next(t for t in targets if t[:2] == ["slider", "Playback Position"])
    names = [t[1] for t in targets if t[0] == "push button" and t[1] in ("Play", "Pause")]
    check(names == (["Pause"] if playing else ["Play"]), "Unexpected transport control")
    bar = crop(image, (x, y, x+w, y+h))
    white = [i for i in range(w) if min(bar.getpixel((i, h//2))) > 185]
    check(white and white[0] <= h//2 and white == list(range(white[0], white[-1]+1)),
          "Missing, displaced or fragmented white progress mask")
    return position, len(white), bar


def masks(folder, data, frozen):
    if "shift_motion" not in data:
        check("action_masks" not in data and "diagnostic" not in data, "Missing motion evidence")
        return None
    actions = data["action_masks"]
    check(actions and all(a[2] == 0 for a in actions), "Action with a held button or modifier")
    for motion in data["shift_motion"]:
        name = motion["image"]
        moves = motion["moves"]
        check(moves and all(m[2] == 1 for m in moves) and motion["released"] == moves[-1][:2]+[0],
              f"{name} has an unexpected Shift mask")
        check(motion["before"]["hidden"] and motion["recovered"] and motion["after"]["painted"]
              and abs(motion["position"]-frozen) <= .002, f"{name} did not recover at the same position")
        check(name == Path(name).name and name in data["source_frames"], "Invalid hidden frame name")
        with Image.open(folder/(name+".png")) as im:
            x, y, w, h = motion["before"]["box"]
            region = crop(im, (x, y, x+w, y+h)).convert("RGB")
            colors = region.getcolors(w*h)
            check(sum(n for n, rgb in colors if max(rgb)-min(rgb) > 110) > .65*w*h
                  and sum(n for n, rgb in colors if min(rgb) > 185) < 12, f"{name} still shows a track")
    return len(data["shift_motion"])


def verify(folder):
    data = json.loads((folder/"result.json").read_bytes())
    check(data["kind"] == folder.name and data["errors"] == [], "Failed or mismatched run")
    away = "floating-paused" if folder.name == "video" else "fullscreen-paused"
    frozen = data["before_return"]
    hidden = masks(folder, data, frozen)
    frames = data["source_frames"]
    still = frames["gallery-paused"]["source"]
    active = frames["gallery-resumed"]["source"]
    check(active >= still+4 and all(e["ratio"] < .8 and (k == "gallery-resumed" or e["source"] == still)
                                   for k, e in frames.items()), "Ambiguous, changed or stalled source frame")
    for key in ("before_pause_audio", "resumed_audio"):
        check(data[key]["tone_ms"] >= 300 and data[key]["peak_rms"] > 1, f"No tone in {key}")
    quiet = data["until_play_audio"] if hidden is not None else data["while_paused"]
    check(quiet["chunks"] >= 25 and quiet["tone_ms"] == 0 and quiet["peak_rms"] <= 1, "Pause audio failed")

    shots = {}
    for label in ("gallery-paused", away, "gallery-returned"):
        positions = data["holds"][label]
        check(len(positions) == 5 and all(abs(p-frozen) <= .002 for p in positions), f"{label} drifted")
        shots[label+"-initial"] = label+" initial state"
        shots[label] = label+" paused sample "+str(len(positions)-2)
    shots["gallery-first-return"] = "returned Play or Pause"
    shots["gallery-resumed"] = "progress after Play"
    references, errors, widths = {}, [], {}
    for name, step in shots.items():
        playing = name == "gallery-resumed"
        event, = [e for e in data["events"] if e["step"] == step]
        with Image.open(folder/(name+".png")) as im:
            image = im.convert("RGB")
        position, fill, bar = measure(image, event["targets"], playing)
        widths[name] = fill
        # ReturnVideo records the first return PNG before assigning a source index.
        entry = frames["gallery-returned"] if name == "gallery-first-return" and name not in frames else frames[name]
        video = crop(image, entry["box"])
        w, h = video.size
        # Inside the picture, above the central PiP button and below the top controls.
        band = crop(video, (w//32, h*3//20, w-w//32, h*2//5))
        key = away if name.startswith(away) else "gallery"
        ref_bar, ref_band = references.setdefault(key, (bar, band))
        check(bar.size == ref_bar.size and band.size == ref_band.size, f"{name} geometry changed")
        if not playing:
            error = abs(fill-bar.width*position)
            check(abs(position-frozen) <= .002 and error <= 1, f"{name} wrong fill ({error:.3f}px)")
            check(bar.tobytes() == ref_bar.tobytes(), f"{name} changed track RGB while paused")
            check(band.tobytes() == ref_band.tobytes(), f"{name} changed picture while paused")
            errors.append(error)
        else:
            advance = fill-widths["gallery-returned"]
            diff = ImageChops.difference(band, ref_band).histogram()
            changed = sum(n for i, n in enumerate(diff) if i % 256 > 20)/(3*band.width*band.height)
            check(position > frozen+.05 and advance > .03*bar.width and changed > .01,
                  "Track or picture did not advance after Play")
    return dict(paused=len(errors), max_error_px=round(max(errors), 4), position=frozen, fills_px=widths,
                source_frames=[still, active], advance_px=advance, changed_rgb=round(changed, 6),
                silent_ms=quiet["chunks"]*100, shift_reveals=hidden)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    results = {}
    for kind in ("video", "fullscreen"):
        try:
            results[kind] = verify(Path(sys.argv[1])/kind)
        except (ValueError, KeyError, TypeError, IndexError, OSError, StopIteration) as error:
            sys.exit(f"{kind} failed: {error or type(error).__name__}")
    print(json.dumps(results, sort_keys=True))
