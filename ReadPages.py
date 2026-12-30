#!/usr/bin/python3
"""Exercise the two routes to the picture editor in isolated, offline Telegram windows."""
from pathlib import Path
import argparse, sys, os, time, json, tempfile, subprocess
sys.dont_write_bytecode = True
from ListEnd import cap, check, panel, tools, tree, in_window
cap.SCRIPT = Path(__file__).resolve()

def experiment(child, cmd, win, out, info):
    via_settings = info["case"].startswith("profile")
    cap.verify(child, cmd)
    def inspect():
        cap.verify(child, cmd)
        for attempt in range(5):
            try:
                return [q for q in tree(child.pid) if in_window(q) and q["name"] and q["role"] != "application"]
            except Exception as exc:
                if attempt==4 or "atspi_error: Unknown object " not in str(exc):
                    raise
                # A page transition retired a node. Read a fresh tree without repeating the click.
                info["stale_reads"]=info.get("stale_reads", 0)+1
                time.sleep(.15)
                cap.verify(child,cmd)

    def snapshot(label):
        time.sleep(0.7)
        data = inspect()
        win.snapshot(out/(label+".png"))
        panel.save(out/(label+".json"), data)
        info.setdefault("stages",{})[label] = dict(count=len(data), tabs=[q["name"] for q in data if q["name"] in ("Sticker","Emoji","Monogram","Background")], children=sum(1 for q in data if q["role"] == "push button" and q["box"][0]>panel.W//2))
        return data

    def require(label, choices, timeout=14):
        until=time.monotonic()+timeout
        while time.monotonic() < until:
            seen=inspect()
            if all(any(q["name"]==name for q in seen) for name in choices):break
            time.sleep(.28)
        nodes=snapshot(label)
        check(all(any(q["name"]==name for q in nodes) for name in choices), "Missing "+"/".join(choices)+" in "+label)
        return nodes

    def click(nodes, target, roles):
        hit=[q for q in nodes if q["role"] in roles and q["name"]==target]
        check(len(hit)==1, "Ambiguous sample control "+target)
        x,y,w,h=hit[0]["box"]
        x,y=x+w//2,y+h//2
        check(0<=x<panel.W and 0<=y<panel.H and w>6 and h>6, "Outside sample client")
        cap.verify(child,cmd)
        panel.active(win)
        cap.command("xdotool", "mousemove", "--window", win.wid, str(x), str(y))
        time.sleep(.08)
        panel.active(win)
        cap.command("xdotool", "click", "1")
        info["keys"].append(target)

    expected=["Sticker","Emoji","Monogram"]
    def sidebar(nodes):
        anchors=[q for q in nodes if q["name"]=="Monogram" and q["role"]=="radio button"]
        check(len(anchors)==1, "Expected one sidebar")
        x,_,w,_=anchors[0]["box"]
        return [q for q in nodes if q["box"][0]==x and q["box"][2]==w and q["role"]=="radio button"]

    def profile(prefix):
        nodes=require(prefix+"account",["Profile Photo"])
        click(nodes,"Profile Photo",["push button"])
        nodes=require(prefix+"choices",["Sticker or Emoji","Photo or Video"],5)
        click(nodes,"Sticker or Emoji",["menu item","push button","list item"])

    if via_settings:
        profile("")
    nodes=require("editor",expected)
    for i, label in enumerate(["Monogram","Emoji","Sticker","Emoji"]):
        click(sidebar(nodes),label,["radio button"])
        kind="Lab "+label+("s" if label=="Sticker" else "")
        checks=expected+([kind] if via_settings and i else [])
        nodes=require(str(i+1)+"-"+label,checks,7)
        tabs=[q for q in sidebar(nodes) if "checked" in q["states"]]
        check([q["name"] for q in tabs]==[label], "Wrong selected tab")
        info.setdefault("selected",[]).append([label,kind in [q["name"] for q in nodes]])
    time.sleep(2.4)
    nodes=snapshot("settled")
    if via_settings:
        click(nodes,"👍",["push button"])
        nodes=snapshot("choice")
        check(any(q["name"]=="Monogram" for q in nodes), "After pick")
        click(sidebar(nodes),"Sticker",["radio button"])
        nodes=require("switch-away",["Lab Stickers"])
        click(sidebar(nodes),"Emoji",["radio button"])
        nodes=require("switch-back",["Lab Emoji"])
    panel.active(win)
    cap.verify(child,cmd)
    cap.command("xdotool","key","--clearmodifiers","Escape")
    info["keys"].append("Escape")
    nodes=snapshot("escape")
    if via_settings:
        if any(q["name"]=="Discard" for q in nodes):
            click(nodes,"Discard",["push button"])
            time.sleep(.6)
        profile("again-")
        nodes=require("again",expected+["Lab Stickers"])
        check(any(q["name"]=="Sticker" and "checked" in q["states"] for q in sidebar(nodes)), "Expected a new picker session")

def one(spec):
    cache = Path.home()
    check(cache == Path.cwd() and cache.name.startswith("run-") and os.environ.get("DISPLAY"), "Private Xvfb required")
    os.environ["STRESS_CHAT_CACHE"] = str(cache)
    launcher = tools(spec["source"])
    launcher.SEED = Path(spec["seed"])
    app, out = Path(spec["app"]), Path(spec["out"])
    profile, home, _, env = launcher.isolated(argparse.Namespace(channel=False, count=1, night=False, action="check"), 0)
    check(home.is_relative_to(cache) and profile.startswith("stress-") and not (home/profile).exists(),
          "Fresh synthetic profile required")
    env = {k: v for k, v in env.items() if not k.startswith("TG_OFFLINE_SEED_STRESS")}
    env.update(TG_OFFLINE_SEED_CHATS=str(spec["chats"]), TG_RUST_ONLY=spec["strict"], LD_LIBRARY_PATH=str(app.parent))
    cmd = [str(app), "--root", str(home/profile), "--sample", str(launcher.SEED), "--open", "settings.editAccountInfo" if spec["case"].startswith("profile") else "avatar.constructor", "--night" if spec["case"].endswith("night") else "--day", "--size", f"{panel.W},{panel.H}"]
    log = cache/"app.log"
    out.mkdir()
    info = dict(case=spec["case"], keys=[], errors=[])
    try:
        with cap.process(["openbox", "--sm-disable"]):
            cap.wait_until(lambda: "window id #" in cap.command("xprop", "-root", "_NET_SUPPORTING_WM_CHECK"),
                           "Window manager unavailable")
            panel.enable()
            with log.open("wb") as stream, cap.process(cmd, env, stream) as child:
                cap.verify(child, cmd)
                win = cap.Window(child.pid)
                panel.mapped(child.pid, app)
                cap.wait_until(lambda: b"OfflineAccountSeed: switched to the offline account" in log.read_bytes(),
                               "No ordinary sample account", 75)
                check(b"StressChat: seeded" not in log.read_bytes(), "Unexpected stress history")
                experiment(child, cmd, win, out, info)
                panel.mapped(child.pid, app)
    except Exception as exc:
        info["errors"].append(type(exc).__name__+" "+str(exc)[:155])
    panel.save(out/"result.json", info)
    panel.save(cache/"sample.json", info)


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("source", "app", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--chats", type=int, default=100)
    parser.add_argument("--strict", choices=["0", "1"], default="0")
    args = parser.parse_args()
    check(30 <= args.chats <= 500, "Use 30 to 500 numbered peers")
    source, app, out = args.source.resolve(), args.app.resolve(), args.output.resolve()
    check(app.name == "Telegram" and os.access(app, os.X_OK), "Expected executable Telegram")
    fixtures = tools(source).fixtures
    out.mkdir(parents=True, exist_ok=False)
    summary = dict(app=panel.sha(app), loom=panel.sha(app.parent/"libloom_gpui.so"), chats=args.chats,
                   strict=args.strict, cases={}, verdict="inconclusive")
    with tempfile.TemporaryDirectory(prefix="avatar-pages-") as root:
        seed = Path(root)/"input"
        fixtures.media(seed)
        check(not (seed/"stress.json").exists(), "Expected plain media only")
        for name in ("profile-day","direct-day","profile-night","direct-night"):
            home = Path(root)/("run-"+name)
            home.mkdir(mode=0o700)
            try:
                data = cap.run_one(home, dict(case=name, app=str(app), source=str(source), seed=str(seed),
                                              out=str(out/name), chats=args.chats, strict=args.strict))
            except Exception as exc:
                data = dict(errors=[str(exc)[:140]])
            summary["cases"][name] = data
            panel.save(out/"summary.json", summary)
            print(name, data.get("keys"), data.get("selected"), data["errors"], flush=True)
    summary["verdict"]="all routes exercised" if all(not item["errors"] for item in summary["cases"].values()) else "inspect"
    panel.save(out/"summary.json",summary)
    check(summary["verdict"]!="inspect","Inspect the route that stopped in summary.json")

if __name__ == "__main__":
    os.umask(0o077)
    check(sys.platform == "linux" and os.getuid() != 0, "Unprivileged Linux only")
    cap.offline()
    if sys.argv[1:2] == ["--one"]:
        one(json.loads(sys.argv[2]))
    else:
        run()
