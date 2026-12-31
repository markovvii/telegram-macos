#!/usr/bin/python3
"""Open QR Studio of the off-line sample account and record the private Xvfb window."""
import argparse, contextlib, hashlib, json, os, sys, tempfile, time, signal
from pathlib import Path
import subprocess as sp
sys.dont_write_bytecode = True
import HeaderDriver as H
SCRIPT = Path(__file__).resolve()
SIZE = (1000, 860)
SIDEBAR = 300
H.SIZE = SIZE


def base(spec, cache):
    os.environ["STRESS_CHAT_CACHE"] = str(cache)
    launcher = H.load_tools(spec["source"])
    launcher.SEED = Path(spec["seed"])
    profile, home, peer, env = launcher.isolated(argparse.Namespace(channel=False, count=6, night=spec["night"], action="check"), 0)
    env.update(LD_LIBRARY_PATH=str(Path(spec["app"]).parent), LOOM_TIMING_ONLY="1", TG_RUST_ONLY=spec["strict"], TG_RUST_UI_FALLBACK=str(cache / "fallback.log"))
    cmd = launcher.desktop_command(spec["app"], home, profile, peer, spec["night"])
    at = cmd.index("chat.screen")
    cmd[at:at + 3] = ["settings.root"]
    return env, cmd


def tree(spec, cache, out, steps, name):
    env, cmd = base(spec, cache)
    shot, elements = out / (name + ".png"), cache / (name + ".json")
    done = sp.run(cmd + ["--size", f"{SIZE[0]}x{SIZE[1]}"] + steps + ["--shot", str(shot), "--tree", str(elements)], env=env, capture_output=True, text=True, timeout=120)
    items = json.loads(elements.read_text()) if elements.exists() else []
    print(name, "exit", done.returncode, "elements", len(items), flush=True)
    if not items:
        print("\n".join(l[:200] for l in done.stderr.splitlines()[-8:]))
    return items


def film(win, out, start, seconds, hz):
    from PIL import Image
    times, frames = [], []
    for i in range(int(seconds * hz)):
        due = start + i / hz
        if due > time.monotonic():
            time.sleep(due - time.monotonic())
        frames.append(win.pixels(SIZE[1]))
        times.append(round(time.monotonic() - start, 4))
    kept, last = [], None
    for at, data in zip(times, frames):
        digest = hashlib.sha256(data).hexdigest()
        if digest != last:
            kept.append((at, data))
        last = digest
    for at, data in kept[:120]:
        Image.frombytes("RGB", SIZE, data, "raw", "BGRX").crop((300, 60, 700, 660)).save(out / f"t{int(at * 1000):05}.png")
    return dict(frames=len(frames), different=len(kept), times=[at for at, _ in kept], last=times[-1])


def one(spec):
    import psutil
    cache = Path.home()
    out = Path(spec["out"])
    out.mkdir()
    items = tree(spec, cache, out, ["--wait", "9"], "settings")
    button = next((e for e in items if e.get("id") == "account-qr-code"), None)
    H.check(button, "No QR button; ids " + str(sorted({str(e.get("id")) for e in items})[:60]))
    x, y, w, h = map(float, button["frame"][:4])
    shown = tree(spec, cache, out, ["--wait", "9", "--tap", "account-qr-code", "--wait", "6"], "studio")
    env, cmd = base(spec, cache)
    env.update(TG_QR_LINK="https://t.me/telegram", TG_QR_DELAY="7")
    log = cache / "app.log"
    result = dict(night=spec["night"], strict=spec["strict"], elements=len(shown), page=any(str(e.get("id")).startswith("sheet-") for e in shown))
    with H.process(["openbox", "--sm-disable"]):
        H.wait_until(lambda: "window id #" in H.command("xprop", "-root", "_NET_SUPPORTING_WM_CHECK"), "WM start")
        with log.open("wb") as stream, H.process(cmd, env, stream) as child:
            win = H.Window(child.pid)
            proc = psutil.Process(child.pid)
            H.wait_until(lambda: b"OfflineAccountSeed: switched" in log.read_bytes(), "sample account", 60)
            time.sleep(4)
            win.snapshot(out / "live-settings.png")
            H.command("xdotool", "mousemove", "--window", win.wid, str(int(x + w / 2 + (SIDEBAR if x < SIDEBAR else 0))), str(int(y + h / 2)))
            time.sleep(0.2)
            H.command("xdotool", "click", "1")
            try:
                H.wait_until(lambda: b"QrFixture: shown" in log.read_bytes(), "the studio did not open", 25)
            except RuntimeError:
                win.snapshot(out / "failed.png")
                print("\n".join(l[:300] for l in log.read_text(errors="replace").splitlines()[-25:]))
                raise
            opened = time.monotonic()
            time.sleep(4.5)
            win.snapshot(out / "live-before.png")
            H.command("xdotool", "mousemove", "--window", win.wid, "5", "5")
            result["rest"] = H.control(win, proc, 2)
            H.wait_until(lambda: b"QrFixture: change" in log.read_bytes(), "the link did not change", 15)
            begin = time.monotonic()
            result["change"] = film(win, out, begin, 3.0, 40)
            result["after"] = H.control(win, proc, 3)
            win.snapshot(out / "live-after.png")
            H.command("xdotool", "mousemove", "--window", win.wid, "446", "764")
            time.sleep(0.2)
            H.command("xdotool", "click", "1")
            time.sleep(2.5)
            H.command("xdotool", "mousemove", "--window", win.wid, "5", "5")
            time.sleep(0.5)
            win.snapshot(out / "live-sheet.png")
            H.check(child.poll() is None, "the app closed")
            reasons = cache / "fallback.log"
            result["reasons"] = sorted(set(reasons.read_text(errors="replace").splitlines()))[:20] if reasons.exists() else None
    (cache / "sample.json").write_text(json.dumps(result))
    (out / "result.json").write_text(json.dumps(result, indent=1))


def main():
    source, binary, dest = (Path(p).resolve() for p in sys.argv[1:4])
    launcher = H.load_tools(source)
    dest.mkdir(parents=True)
    failed = []
    with tempfile.TemporaryDirectory(prefix="qr-sample-") as root:
        seed = Path(root) / "input"
        launcher.fixtures.prepare(seed, launcher.fixtures.history(6, only=("text",)))
        for i, name in enumerate(sys.argv[4:]):
            home = Path(root) / f"run-{i}"
            home.mkdir(mode=0o700)
            spec = dict(night="night" in name, strict="1" if "strict" in name else "0", source=str(source), app=str(binary), seed=str(seed), out=str(dest / name))
            H.SCRIPT = SCRIPT
            try:
                print(name, H.run_one(home, spec), flush=True)
            except Exception as error:
                print(name, "failed", error, flush=True)
                failed.append(name)
    H.check(not failed, f"Failed {failed}")


if __name__ == "__main__":
    os.umask(0o077)
    H.offline()
    if sys.argv[1] == "--one":
        one(json.loads(sys.argv[2]))
    else:
        main()
