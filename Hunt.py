#!/usr/bin/python3
"""Pictures of the finished Linux build with its own off-line sample account in a private Xvfb.

Use: Hunt.py <checkout> <Telegram> <folder> pages-day-0/3 | pages-night-1/3 | scenes | live-NAME ..."""
import contextlib, importlib.util, json, os, re, shutil, subprocess as sp, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
sys.dont_write_bytecode = True
import HeaderDriver as H
SCRIPT = Path(__file__).resolve()
FRIEND, SAVED, GROUP, CHANNEL, LAB = 7770002, 7770001, (1 << 32) + 7770100, (2 << 32) + 7770200, (1 << 32) + 7770300
STRESS = (2 << 32) + 7770400
RICH = dict(TG_OFFLINE_SEED_CHATS="40", TG_OFFLINE_SEED_PHONE="1", TG_OFFLINE_SEED_MESSAGES="1", TG_OFFLINE_SEED_MAP="1")


def environment(home, binary, seed, extra):
    profile = "hunt-" + home.name
    env = {k: v for k, v in os.environ.items() if not k.startswith(("TG_", "TGDEV_"))}
    for name in ("config", "cache", "data", "state"):
        (home / name).mkdir(exist_ok=True)
    runtime = home / "runtime"
    runtime.mkdir(mode=0o700, exist_ok=True)
    env.update(HOME=str(home), XDG_CONFIG_HOME=str(home / "config"), XDG_CACHE_HOME=str(home / "cache"), XDG_DATA_HOME=str(home / "data"),
               XDG_STATE_HOME=str(home / "state"), XDG_RUNTIME_DIR=str(runtime), TG_ISOLATED_PROFILE=profile, TG_OFFLINE_SEED=str(seed),
               TG_OFFLINE_SEED_ONLINE="1", LD_LIBRARY_PATH=str(Path(binary).parent), TG_RUST_UI_FALLBACK=str(home / "fallback.log"))
    env.update(extra)
    return env, profile


def command(binary, home, profile, seed, night, screen=None, peer=None):
    cmd = [str(binary), "--root", str(home / profile), "--sample", str(seed), "--night" if night else "--day"]
    if screen:
        cmd += ["--open", screen]
    if peer:
        cmd += ["--peer", str(peer)]
    return cmd


def still(job):
    """One start of the program: steps, then a picture and the list of elements."""
    out = Path(job["out"])
    with tempfile.TemporaryDirectory(prefix="h") as folder:
        home = Path(folder)
        extra = dict(RICH if job.get("rich", True) else {})
        extra.update(job.get("env", {}))
        env, profile = environment(home, job["app"], job["seed"], extra)
        cmd = command(job["app"], home, profile, job["seed"], job["night"], job.get("open"), job.get("peer"))
        cmd += ["--size", job.get("size", "1000x860"), "--scale", str(job.get("scale", 1)), "--glass", job.get("glass", "gpui")]
        if job.get("story"):
            cmd += ["--story", str(job["story"])]
        steps, last = [], None
        for item in job["steps"]:
            if isinstance(item, (int, float)) and isinstance(last, (int, float)):
                steps[-1] += f",{item}"
            else:
                steps.append(str(item))
            last = item
        cmd += steps + ["--shot", str(out / (job["name"] + ".png")), "--tree", str(out / (job["name"] + ".json"))]
        begin = time.monotonic()
        try:
            done = sp.run(cmd, env=env, capture_output=True, text=True, errors="replace", timeout=job.get("timeout", 120), cwd=home)
            code, text = done.returncode, done.stderr + done.stdout
        except sp.TimeoutExpired as late:
            code, text = "timeout", (late.stderr or b"").decode(errors="replace")
        fallback = home / "fallback.log"
        lines = [l[:400] for l in text.splitlines() if l.strip()]
        result = dict(name=job["name"], code=code, seconds=round(time.monotonic() - begin, 1), log=lines[-40:],
                      fallback=sorted(set(fallback.read_text(errors="replace").splitlines()))[:30] if fallback.exists() else [])
        print(job["name"], code, result["seconds"], flush=True)
        return result


def seeds(source, root):
    launcher = H.load_tools(source)
    seed = Path(root) / "seed"
    launcher.fixtures.prepare(seed, launcher.fixtures.history(80))
    from PIL import Image, ImageDraw
    page = Image.new("RGB", (800, 1000), "white")
    ImageDraw.Draw(page).rectangle((80, 80, 720, 200), fill=(60, 110, 190))
    page.save(seed / "document.pdf")
    return seed


def page_jobs(source, binary, night, shard, shards):
    spec = importlib.util.spec_from_file_location("pages", Path(source) / "packages/TelegramHost/pages.py")
    pages = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pages)
    known, _ = pages.registry(Path(binary).parent)
    documents = pages.documents()
    jobs = []
    for screen, header in known.items():
        source_file = documents.get(screen)
        request = pages.request(header, source_file.read_text(encoding="utf-8") if source_file else "")
        jobs.append(dict(name=screen, open=screen, peer=request["state"].get("peerId"), night=night, steps=["--wait", "9"]))
    print("registry", len(jobs), flush=True)
    return jobs[shard::shards]


def sheets(out, names, box, columns, rows, scale, prefix="sheet"):
    from PIL import Image, ImageDraw
    w, h = int((box[2] - box[0]) * scale), int((box[3] - box[1]) * scale)
    per = columns * rows
    for n in range(0, len(names), per):
        sheet = Image.new("RGB", (columns * (w + 6), rows * (h + 22)), "magenta")
        draw = ImageDraw.Draw(sheet)
        for i, name in enumerate(names[n:n + per]):
            at = ((i % columns) * (w + 6), (i // columns) * (h + 22))
            picture = Image.open(out / (name + ".png")).convert("RGB").crop(box).resize((w, h), Image.LANCZOS)
            sheet.paste(picture, (at[0], at[1] + 16))
            draw.text((at[0] + 2, at[1] + 2), name, fill="white")
        sheet.save(out.parent / f"{prefix}-{out.name}-{n // per:02}.jpg", quality=88)


def run_pages(source, binary, dest, seed, mode):
    _, theme, part = mode.split("-")
    shard, shards = map(int, part.split("/"))
    out = dest / f"{theme}-{shard}"
    out.mkdir(parents=True)
    jobs = page_jobs(source, binary, theme == "night", shard, shards)
    for job in jobs:
        job.update(app=str(binary), seed=str(seed), out=str(out))
    with ThreadPoolExecutor(3) as pool:
        results = list(pool.map(still, jobs))
    good = [r["name"] for r in results if r["code"] == 0 and (out / (r["name"] + ".png")).exists()]
    (dest / f"results-{theme}-{shard}.json").write_text(json.dumps(results, indent=0, ensure_ascii=False))
    sheets(out, good, (300, 0, 1000, 860), 4, 2, 0.62)


def run_scenes(source, binary, dest, seed, mode):
    import Scenes
    out = dest / mode
    out.mkdir(parents=True)
    jobs = [dict(job, app=str(binary), seed=str(seed), out=str(out)) for job in Scenes.STILLS[mode]]
    with ThreadPoolExecutor(3) as pool:
        results = list(pool.map(still, jobs))
    (dest / f"results-{mode}.json").write_text(json.dumps(results, indent=0, ensure_ascii=False))


def film(win, out, name, seconds, limit=24):
    from PIL import Image
    start, frames = time.monotonic(), []
    while time.monotonic() - start < seconds:
        frames.append((time.monotonic() - start, win.pixels(H.SIZE[1])))
        time.sleep(0.01)
    kept, last = [], None
    for at, data in frames:
        if data != last:
            kept.append(round(at, 3))
            if len(kept) <= limit:
                Image.frombytes("RGB", H.SIZE, data, "raw", "BGRX").save(out / f"{name}-{int(at * 1000):05}.png")
        last = data
    return dict(frames=len(frames), different=len(kept), times=kept)


def live(source, binary, dest, seed, mode):
    import psutil, Scenes
    plan = Scenes.LIVE[mode]
    out = dest / mode
    out.mkdir(parents=True)
    scale, size = plan.get("scale", 1), plan.get("size", (1000, 860))
    H.SIZE = (int(size[0] * scale), int(size[1] * scale))
    home = Path(tempfile.mkdtemp(prefix="h"))
    extra = dict(RICH)
    extra.update(plan.get("env", {}))
    env, profile = environment(home, binary, seed, extra)
    cmd = command(binary, home, profile, seed, plan.get("night", False), plan.get("open"), plan.get("peer"))
    cmd += ["--size", f"{size[0]}x{size[1]}", "--glass", plan.get("glass", "gpui"), "--verbose"]
    log, notes = home / "app.log", []
    with H.process(["openbox", "--sm-disable"]):
        H.wait_until(lambda: "window id #" in H.command("xprop", "-root", "_NET_SUPPORTING_WM_CHECK"), "WM start")
        sp.run(["xrdb", "-merge", "-"], input=f"Xft.dpi: {int(96 * scale)}\n", text=True, env=dict(os.environ), check=False)
        print(mode, "resources", sp.run(["xrdb", "-query"], capture_output=True, text=True, env=dict(os.environ)).stdout, flush=True)
        with log.open("wb") as stream, H.process(cmd, env, stream) as child:
            win, proc = H.Window(child.pid), psutil.Process(child.pid)
            H.wait_until(lambda: b"OfflineAccountSeed: switched" in log.read_bytes(), "sample account", 60)
            time.sleep(6)

            def at(x, y):
                H.command("xdotool", "mousemove", "--window", win.wid, str(int(x * scale)), str(int(y * scale)))

            for step in plan["steps"]:
                kind, rest = step[0], step[1:]
                try:
                    if child.poll() is not None:
                        notes.append(dict(step=step, closed=child.returncode))
                        break
                    if kind == "move": at(*rest); time.sleep(0.25)
                    elif kind in ("click", "menu", "double"):
                        at(*rest[:2]); time.sleep(0.25)
                        H.command("xdotool", "click", *(["--repeat", "2", "--delay", "90"] if kind == "double" else []), "3" if kind == "menu" else "1")
                        time.sleep(0.9)
                    elif kind == "press": at(*rest[:2]); time.sleep(0.25); H.command("xdotool", "click", "1")
                    elif kind == "drag":
                        at(*rest[:2]); time.sleep(0.2); H.command("xdotool", "mousedown", "1")
                        for i in range(1, 11):
                            at(rest[0] + (rest[2] - rest[0]) * i / 10, rest[1] + (rest[3] - rest[1]) * i / 10); time.sleep(0.03)
                        H.command("xdotool", "mouseup", "1"); time.sleep(0.5)
                    elif kind == "key": H.command("xdotool", "key", "--clearmodifiers", *rest); time.sleep(0.5)
                    elif kind == "type": H.command("xdotool", "type", "--delay", "25", rest[0]); time.sleep(0.5)
                    elif kind == "wheel":
                        at(*rest[:2]); H.command("xdotool", "click", "--repeat", str(abs(rest[2])), "--delay", "30", "4" if rest[2] > 0 else "5"); time.sleep(0.8)
                    elif kind == "wheelfilm":
                        at(*rest[:2])
                        sp.Popen(["xdotool", "click", "--repeat", str(abs(rest[2])), "--delay", "30", "4" if rest[2] > 0 else "5"])
                        notes.append(dict(step=step, film=film(win, out, rest[3], 2.0, 40)))
                    elif kind == "wait": time.sleep(rest[0])
                    elif kind == "shot": win.snapshot(out / (rest[0] + ".png"))
                    elif kind == "root":
                        sp.run(["import", "-window", "root", str(out / (rest[0] + ".png"))], env=dict(os.environ), timeout=40)
                        found = []
                        for wid in H.command("xdotool", "search", "--onlyvisible", "--pid", str(child.pid)).split():
                            found.append([wid, H.command("xdotool", "getwindowname", wid), " ".join(H.command("xdotool", "getwindowgeometry", "--shell", wid).split())])
                        notes.append(dict(step=step, windows=found, focus=H.command("xdotool", "getwindowfocus")))
                    elif kind == "film": notes.append(dict(step=step, film=film(win, out, rest[0], rest[1], rest[2] if len(rest) > 2 else 24)))
                    elif kind == "rest": notes.append(dict(step=step, rest=H.control(win, proc, rest[1] if len(rest) > 1 else 3)))
                    elif kind == "resize":
                        H.SIZE = (int(rest[0] * scale), int(rest[1] * scale))
                        H.command("xdotool", "windowsize", win.wid, *map(str, H.SIZE)); time.sleep(1.5)
                except Exception as error:
                    notes.append(dict(step=step, error=str(error)[:300]))
            notes.append(dict(closed=child.poll(), threads=proc.num_threads() if child.poll() is None else None))
    text = log.read_text(errors="replace").splitlines()
    (out / "app.log").write_text("\n".join(l[:500] for l in text[:200] + ["..."] + text[-1500:]))
    fallback = home / "fallback.log"
    (out / "fallback.log").write_text("\n".join(sorted(set(fallback.read_text(errors="replace").splitlines()))) if fallback.exists() else "")
    (out / "notes.json").write_text(json.dumps(notes, indent=0))
    for note in notes:
        print(mode, json.dumps(note)[:300], flush=True)
    shutil.rmtree(home, ignore_errors=True)


def inside():
    source, binary, dest = (Path(p).resolve() for p in sys.argv[2:5])
    failed = []
    with tempfile.TemporaryDirectory(prefix="hunt") as root:
        seed = seeds(source, root)
        for mode in sys.argv[5:]:
            try:
                (run_pages if mode.startswith("pages") else live if mode.startswith("live") else run_scenes)(source, binary, dest, seed, mode)
            except Exception as error:
                import traceback
                traceback.print_exc()
                failed.append(mode)
    sys.exit(f"Failed {failed}" if failed else 0)


if __name__ == "__main__":
    os.umask(0o077)
    H.offline()
    if sys.argv[1] == "--inside":
        inside()
    else:
        env = dict(os.environ, PATH="/usr/bin:/bin", LC_ALL="C.UTF-8", XDG_SESSION_TYPE="x11", DBUS_SYSTEM_BUS_ADDRESS="unix:path=/nonexistent")
        sys.exit(sp.run(["xvfb-run", "-a", "-s", "-screen 0 2700x1900x24 -nolisten tcp -noreset", "dbus-run-session", "--",
                         sys.executable, "-Bu", str(SCRIPT), "--inside"] + sys.argv[1:], env=env).returncode)
