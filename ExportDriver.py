#!/usr/bin/python3
"""Open QR Studio of the off-line sample account; the sample input exports four cards and keeps the pictures.

Use: ExportDriver.py <checkout> <Telegram> <folder> day night. Needs HeaderDriver.py, QrDriver.py and PillDriver.py beside it."""
import json, os, shutil, sys, time
from pathlib import Path
sys.dont_write_bytecode = True
import HeaderDriver as H
import QrDriver as Q
import PillDriver as P
Q.SCRIPT = Path(__file__).resolve()
from ExportFixture import LINKS


def one(spec):
    cache = Path.home()
    out = Path(spec["out"])
    out.mkdir()
    kept = cache / "exports"
    kept.mkdir()
    env, cmd = Q.base(spec, cache)
    env.update(TG_QR_EXPORT=str(kept))
    log = cache / "app.log"
    with H.process(["openbox", "--sm-disable"]):
        H.wait_until(lambda: "window id #" in H.command("xprop", "-root", "_NET_SUPPORTING_WM_CHECK"), "WM start")
        with log.open("wb") as stream, H.process(cmd, env, stream) as child:
            win = H.Window(child.pid)
            H.wait_until(lambda: b"OfflineAccountSeed: switched" in log.read_bytes(), "sample account", 60)
            time.sleep(4)
            P.click(win, 325, 65)
            H.wait_until(lambda: b"ExportFixture: shown" in log.read_bytes(), "the studio did not open", 25)
            opened = time.monotonic()
            H.command("xdotool", "mousemove", "--window", win.wid, "5", "5")
            for number in range(len(LINKS)):
                # The sample changes at 6+6n and exports at 9+6n. The share picker covers the last card.
                time.sleep(max(0, opened + 8.0 + 6.0 * number - time.monotonic()))
                win.snapshot(out / f"live-{number}.png")
                H.wait_until(lambda: b"ExportFixture: failed" in log.read_bytes() or log.read_bytes().count(b"ExportFixture: kept") > number, f"picture {number}", 40)
                H.check(b"ExportFixture: failed" not in log.read_bytes(), "invalid profile, JPEG or file output")
            H.check(child.poll() is None, "the app closed")
    for path in kept.iterdir():
        shutil.copy(path, out / path.name)
    (out / "links.txt").write_text("\n".join(LINKS))
    result = dict(night=spec["night"], pictures=sorted(p.name for p in kept.iterdir()), log=[l[-120:] for l in log.read_text(errors="replace").splitlines() if "ExportFixture" in l])
    (cache / "sample.json").write_text(json.dumps(result))
    (out / "result.json").write_text(json.dumps(result, indent=1))


if __name__ == "__main__":
    os.umask(0o077)
    H.offline()
    if sys.argv[1] == "--one":
        one(json.loads(sys.argv[2]))
    else:
        Q.main()
