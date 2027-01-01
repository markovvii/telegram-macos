#!/usr/bin/python3
"""Open QR Studio of the off-line sample account and film four backdrop changes in the private Xvfb window."""
import json, os, sys, time
from pathlib import Path
sys.dont_write_bytecode = True
import HeaderDriver as H
import QrDriver as Q
import PillDriver as P
Q.SCRIPT = Path(__file__).resolve()
BOX = (290, 40, 710, 800)


def cpu(proc):
    t = proc.cpu_times()
    return t.user + t.system


def film(win, out, name, seconds, proc):
    from PIL import Image
    start, first, frames = time.monotonic(), cpu(proc), []
    while time.monotonic() - start < seconds:
        frames.append((time.monotonic() - start, win.pixels(Q.SIZE[1])))
        time.sleep(0.012)
    used = (cpu(proc) - first) / (time.monotonic() - start) * 100
    kept, last = [], None
    for at, data in frames:
        picture = Image.frombytes("RGB", Q.SIZE, data, "raw", "BGRX").crop(BOX)
        if picture.tobytes() != last:
            kept.append(round(at, 3))
            if len(kept) <= 60:
                picture.save(out / f"{name}-{int(at * 1000):05}.png")
        last = picture.tobytes()
    return dict(frames=len(frames), different=len(kept), times=kept, cpu=round(used, 1))


def one(spec):
    import psutil
    cache = Path.home()
    out = Path(spec["out"])
    out.mkdir()
    env, cmd = Q.base(spec, cache)
    env.update(TG_QR_BACKDROP="1")
    log = cache / "app.log"
    result = dict(night=spec["night"], strict=spec["strict"])
    with H.process(["openbox", "--sm-disable"]):
        H.wait_until(lambda: "window id #" in H.command("xprop", "-root", "_NET_SUPPORTING_WM_CHECK"), "WM start")
        with log.open("wb") as stream, H.process(cmd, env, stream) as child:
            win = H.Window(child.pid)
            proc = psutil.Process(child.pid)
            H.wait_until(lambda: b"OfflineAccountSeed: switched" in log.read_bytes(), "sample account", 60)
            time.sleep(4)
            P.click(win, 325, 65)
            H.wait_until(lambda: b"StageFixture: shown" in log.read_bytes(), "the studio did not open", 25)
            H.command("xdotool", "mousemove", "--window", win.wid, "5", "5")
            time.sleep(3)
            result["rest"] = H.control(win, proc, 2)
            win.snapshot(out / "live-first.png")
            for step, seconds in ((1, 1.6), (2, 2.0), (4, 0.6)):
                H.wait_until(lambda: f"StageFixture: step {step}".encode() in log.read_bytes(), f"step {step}", 15)
                result[f"step-{step}"] = film(win, out, f"step-{step}", seconds, proc)
                time.sleep(0.3)
                win.snapshot(out / f"live-{step}.png")
                if step == 1:
                    result["blue"] = H.control(win, proc, 1.5)
            time.sleep(1)
            result["end"] = H.control(win, proc, 3)
            H.check(child.poll() is None, "the app closed")
            result["log"] = [l[-120:] for l in log.read_text(errors="replace").splitlines() if "StageFixture" in l]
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
