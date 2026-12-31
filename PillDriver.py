#!/usr/bin/python3
"""Open QR Studio of the off-line sample account, start and stop the paid code timer in the private Xvfb window."""
import json, os, sys, time
from pathlib import Path
sys.dont_write_bytecode = True
import HeaderDriver as H
import QrDriver as Q
Q.SCRIPT = Path(__file__).resolve()


def film(win, out, name, box, seconds, hz):
    from PIL import Image
    start, frames = time.monotonic(), []
    for i in range(int(seconds * hz)):
        due = start + i / hz
        if due > time.monotonic():
            time.sleep(due - time.monotonic())
        frames.append((time.monotonic() - start, win.pixels(Q.SIZE[1])))
    kept, last = 0, None
    for at, data in frames:
        picture = Image.frombytes("RGB", Q.SIZE, data, "raw", "BGRX").crop(box)
        if picture.tobytes() != last:
            kept += 1
            if kept <= 40:
                picture.save(out / f"{name}{int(at * 1000):05}.png")
        last = picture.tobytes()
    return dict(frames=len(frames), different=kept)


def click(win, x, y):
    H.command("xdotool", "mousemove", "--window", win.wid, str(int(x)), str(int(y)))
    time.sleep(0.2)
    H.command("xdotool", "click", "1")


def one(spec):
    import psutil
    cache = Path.home()
    out = Path(spec["out"])
    out.mkdir()
    items = Q.tree(spec, cache, out, ["--wait", "9"], "settings")
    button = next((e for e in items if e.get("id") == "account-qr-code"), None)
    H.check(button, "No QR button")
    shown = Q.tree(spec, cache, out, ["--wait", "9", "--tap", "account-qr-code", "--wait", "6"], "studio")
    pill = next((e for e in shown if e.get("id") == "code-pill"), None)
    H.check(pill, "No pill; ids " + str(sorted({str(e.get("id")) for e in shown})[:80]))
    burning = Q.tree(spec, cache, out, ["--wait", "9", "--tap", "account-qr-code", "--wait", "6", "--tap", "code-pill", "--wait", "3"], "burning")
    lit = next((e for e in burning if e.get("id") == "code-pill"), pill)
    x, y, w, h = map(float, button["frame"][:4])
    px, py, pw, ph = map(float, lit["frame"][:4])
    box = tuple(int(v) for v in (px - 40, py - 40, px + pw + 40, py + ph + 40))
    env, cmd = Q.base(spec, cache)
    log = cache / "app.log"
    result = dict(night=spec["night"], strict=spec["strict"], pill=pill["frame"], lit=lit["frame"])
    with H.process(["openbox", "--sm-disable"]):
        H.wait_until(lambda: "window id #" in H.command("xprop", "-root", "_NET_SUPPORTING_WM_CHECK"), "WM start")
        with log.open("wb") as stream, H.process(cmd, env, stream) as child:
            win = H.Window(child.pid)
            proc = psutil.Process(child.pid)
            H.wait_until(lambda: b"OfflineAccountSeed: switched" in log.read_bytes(), "sample account", 60)
            time.sleep(4)
            click(win, x + w / 2, y + h / 2)
            time.sleep(5)
            win.snapshot(out / "live-paid.png")
            result["rest"] = H.control(win, proc, 3)
            click(win, px + pw / 2, py + ph / 2)
            result["pour"] = film(win, out, "pour", box, 1.0, 30)
            H.command("xdotool", "mousemove", "--window", win.wid, "5", "5")
            time.sleep(3)
            win.snapshot(out / "live-burning.png")
            result["burning"] = H.control(win, proc, 4)
            result["burn"] = film(win, out, "burn", box, 1.0, 30)
            click(win, px + pw / 2, py + ph / 2)
            time.sleep(1.2)
            win.snapshot(out / "live-menu.png")
            for key in ("Down", "Down", "Return"):
                H.command("xdotool", "key", key)
                time.sleep(0.08)
            result["leave"] = film(win, out, "leave", box, 1.5, 30)
            time.sleep(1)
            win.snapshot(out / "live-left.png")
            click(win, px + pw / 2, py + ph / 2)
            time.sleep(1.2)
            win.snapshot(out / "live-menu-permanent.png")
            for key in ("Down", "Down", "Down", "Return"):
                H.command("xdotool", "key", key)
                time.sleep(0.08)
            time.sleep(4)
            win.snapshot(out / "live-restored.png")
            result["after"] = H.control(win, proc, 3)
            H.check(child.poll() is None, "the app closed")
            reasons = cache / "fallback.log"
            result["reasons"] = sorted(set(reasons.read_text(errors="replace").splitlines()))[:20] if reasons.exists() else None
    (cache / "sample.json").write_text(json.dumps(result))
    (out / "result.json").write_text(json.dumps(result, indent=1))


if __name__ == "__main__":
    os.umask(0o077)
    H.offline()
    if sys.argv[1] == "--one":
        one(json.loads(sys.argv[2]))
    else:
        Q.main()
