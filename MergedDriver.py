#!/usr/bin/python3
"""Open QR Studio of the off-line sample account in the finished build and film the change of the backdrop.

Use: MergedDriver.py <checkout> <Telegram> <folder> day-plain night-plain | day-wave night-wave."""
import json, os, sys, time
from pathlib import Path
sys.dont_write_bytecode = True
import HeaderDriver as H
import QrDriver as Q
import PillDriver as P
Q.SCRIPT = Path(__file__).resolve()
BOX = (290, 40, 710, 820)


def film(win, out, name, seconds):
    from PIL import Image
    start, frames = time.monotonic(), []
    while time.monotonic() - start < seconds:
        frames.append((time.monotonic() - start, win.pixels(Q.SIZE[1])))
        time.sleep(0.012)
    kept, last = [], None
    for at, data in frames:
        picture = Image.frombytes("RGB", Q.SIZE, data, "raw", "BGRX").crop(BOX)
        if picture.tobytes() != last:
            kept.append(round(at, 3))
            if len(kept) <= 70:
                picture.save(out / f"{name}-{int(at * 1000):05}.png")
        last = picture.tobytes()
    return dict(frames=len(frames), different=len(kept), times=kept)


def one(spec):
    cache = Path.home()
    out = Path(spec["out"])
    out.mkdir()
    waves = out.name.endswith("wave")
    result = dict(night=spec["night"], waves=waves)
    if not waves:
        shown = Q.tree(spec, cache, out, ["--wait", "9", "--tap", "account-qr-code", "--wait", "5", "--tap", "tab-color", "--wait", "3"], "colors")
        result["palettes"] = [e.get("id") for e in shown if str(e.get("id")).startswith("palette")]
        result["ids"] = sorted({str(e.get("id")) for e in shown if e.get("id")})[:80]
    env, cmd = Q.base(spec, cache)
    if waves:
        (cache / "exports").mkdir()
        env.update(TG_QR_EXPORT=str(cache / "exports"))
    log = cache / "app.log"
    with H.process(["openbox", "--sm-disable"]):
        H.wait_until(lambda: "window id #" in H.command("xprop", "-root", "_NET_SUPPORTING_WM_CHECK"), "WM start")
        with log.open("wb") as stream, H.process(cmd, env, stream) as child:
            import psutil
            win, proc = H.Window(child.pid), psutil.Process(child.pid)
            H.wait_until(lambda: b"OfflineAccountSeed: switched" in log.read_bytes(), "sample account", 60)
            time.sleep(4)
            win.snapshot(out / "live-settings.png")
            P.click(win, 325, 65)
            H.command("xdotool", "mousemove", "--window", win.wid, "5", "5")
            if waves:
                H.wait_until(lambda: b"ExportFixture: shown" in log.read_bytes(), "the studio did not open", 25)
                time.sleep(4)
                win.snapshot(out / "live-first.png")
                for number in range(1, 4):
                    H.wait_until(lambda: log.read_bytes().count(b"ExportFixture: kept") >= number, f"picture {number}", 40)
                    time.sleep(1.6)
                    result[f"wave-{number}"] = film(win, out, f"wave-{number}", 2.6)
                    win.snapshot(out / f"live-after-{number}.png")
            else:
                time.sleep(5)
                win.snapshot(out / "live-first.png")
                result["rest"] = H.control(win, proc, 3)
                P.click(win, 446, 764)
                H.command("xdotool", "mousemove", "--window", win.wid, "5", "5")
                time.sleep(2.5)
                win.snapshot(out / "live-colors.png")
            H.check(child.poll() is None, "the app closed")
    lines = log.read_text(errors="replace").splitlines()
    result["log"] = [l[-160:] for l in lines if "ExportFixture" in l]
    result["bad"] = [l[:200] for l in lines if "qr.studio" in l or "atal" in l][:20]
    (cache / "sample.json").write_text(json.dumps(result))
    (out / "result.json").write_text(json.dumps(result, indent=1))


if __name__ == "__main__":
    os.umask(0o077)
    H.offline()
    if sys.argv[1] == "--one":
        one(json.loads(sys.argv[2]))
    else:
        Q.main()
