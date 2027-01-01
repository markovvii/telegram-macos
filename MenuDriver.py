#!/usr/bin/python3
"""Open the menus of the off-line sample account in the private Xvfb window and take pictures of them."""
import json, os, sys, time
from pathlib import Path
sys.dont_write_bytecode = True
import HeaderDriver as H
import QrDriver as Q
Q.SCRIPT = Path(__file__).resolve()
SHOWS = [("row", 3, 150, 130), ("message", 3, 520, 700), ("corner", 3, 985, 690), ("attach", 1, 325, 835), ("dots", 1, 975, 25)]


def move(win, x, y):
    H.command("xdotool", "mousemove", "--window", win.wid, str(int(x)), str(int(y)))


def film(win, out, name, seconds):
    from PIL import Image
    start, frames = time.monotonic(), []
    while time.monotonic() - start < seconds:
        frames.append((time.monotonic() - start, win.pixels(Q.SIZE[1])))
        time.sleep(0.008)
    kept, last = [], None
    for at, data in frames:
        if data != last:
            kept.append(round(at, 3))
            if len(kept) <= 30:
                Image.frombytes("RGB", Q.SIZE, data, "raw", "BGRX").save(out / f"{name}-{int(at * 1000):05}.png")
        last = data
    return dict(frames=len(frames), times=kept)


def one(spec):
    import psutil
    cache = Path.home()
    out = Path(spec["out"])
    out.mkdir()
    env, cmd = Q.base(spec, cache)
    at = cmd.index("settings.root")
    cmd[at:at + 1] = ["chat.screen", "--peer", str(H.PEER)]
    log = cache / "app.log"
    result = dict(night=spec["night"], strict=spec["strict"])
    with H.process(["openbox", "--sm-disable"]):
        H.wait_until(lambda: "window id #" in H.command("xprop", "-root", "_NET_SUPPORTING_WM_CHECK"), "WM start")
        with log.open("wb") as stream, H.process(cmd, env, stream) as child:
            win = H.Window(child.pid)
            proc = psutil.Process(child.pid)
            H.wait_until(lambda: b"OfflineAccountSeed: switched" in log.read_bytes(), "sample account", 60)
            time.sleep(5)
            win.snapshot(out / "start.png")
            result["rest"] = H.control(win, proc, 2)
            for name, button, x, y in SHOWS:
                move(win, x, y)
                time.sleep(0.4)
                H.command("xdotool", "click", str(button))
                result[name] = film(win, out, name, 0.5)
                time.sleep(0.8)
                win.snapshot(out / f"{name}.png")
                result[name]["open"] = H.control(win, proc, 1)
                if name == "row":
                    for step in range(1, 9):
                        H.command("xdotool", "key", "Down")
                        time.sleep(0.1)
                        H.command("xdotool", "key", "Right")
                        time.sleep(0.5)
                        win.snapshot(out / f"row-level-{step}.png")
                        H.command("xdotool", "key", "Left")
                        time.sleep(0.3)
                H.command("xdotool", "key", "Escape")
                result[name]["close"] = film(win, out, name + "-close", 0.4)
                time.sleep(0.6)
                win.snapshot(out / f"{name}-closed.png")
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
