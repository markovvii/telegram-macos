#!/usr/bin/python3
"""Open QR Studio of the off-line sample account and keep a picture of each message. Use: ToastDriver.py <checkout> <Telegram> <folder> day night."""
import json, os, sys, time
from pathlib import Path
sys.dont_write_bytecode = True
import HeaderDriver as H
import QrDriver as Q
import PillDriver as P
Q.SCRIPT = Path(__file__).resolve()
BOX = (300, 640, 700, 810)


def one(spec):
    from PIL import Image
    cache = Path.home()
    out = Path(spec["out"])
    out.mkdir()
    env, cmd = Q.base(spec, cache)
    log = cache / "app.log"
    kept, last = [], None
    with H.process(["openbox", "--sm-disable"]):
        H.wait_until(lambda: "window id #" in H.command("xprop", "-root", "_NET_SUPPORTING_WM_CHECK"), "WM start")
        with log.open("wb") as stream, H.process(cmd, env, stream) as child:
            win = H.Window(child.pid)
            H.wait_until(lambda: b"OfflineAccountSeed: switched" in log.read_bytes(), "sample account", 60)
            time.sleep(4)
            P.click(win, 325, 65)
            time.sleep(6)
            P.click(win, 344, 764)
            H.command("xdotool", "mousemove", "--window", win.wid, "5", "5")
            start = time.monotonic()
            while time.monotonic() - start < 20:
                at = time.monotonic() - start
                picture = Image.frombytes("RGB", Q.SIZE, win.pixels(Q.SIZE[1]), "raw", "BGRX").crop(BOX)
                picture.save(out / f"toast-{int(at * 1000):05}.png")
                kept.append(round(at, 2))
                time.sleep(0.45)
            win.snapshot(out / "live-last.png")
            H.check(child.poll() is None, "the app closed")
    lines = log.read_text(errors="replace").splitlines()
    result = dict(night=spec["night"], kept=kept, bad=[l[:200] for l in lines if "qr.studio" in l or "atal" in l][:20])
    (cache / "sample.json").write_text(json.dumps(result))
    (out / "result.json").write_text(json.dumps(result, indent=1))


if __name__ == "__main__":
    os.umask(0o077)
    H.offline()
    if sys.argv[1] == "--one":
        one(json.loads(sys.argv[2]))
    else:
        Q.main()
