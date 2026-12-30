#!/usr/bin/python3
"""Offline Linux sample, Capture.py and PanelFocus.py beside this file.

Wallpaper.py SOURCE BUNDLE/Telegram NEW_OUTPUT [--theme day|night|both]
             [--stage discover|cancel|full] [--strict 0|1]
"""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

sys.dont_write_bytecode = True
import PanelFocus as panel
from Capture import check

cap = panel.cap
cap.SCRIPT = Path(__file__).resolve()
cap.TOOLS = {
    "fixtures.py": "8f9340d579ec535b5b672289c4cbd2c4f8ea849d",
    "launcher.py": "4a4aeaf396ba7bb4a3e525897a84e7f212c63c35",
    "history.json": "0a32411d3550b8ed1404716de863f10a34fc5677",
    "content.json": "53892536222f1131a8bea318ab6ccdbad08a4086",
}
def one(spec):
    cache = Path.home()
    check(cache == Path.cwd() and cache.name.startswith("run-") and os.environ.get("DISPLAY"),
          "Private Xvfb session required")
    os.environ["STRESS_CHAT_CACHE"] = str(cache)
    launcher = cap.load_tools(spec["source"])
    launcher.SEED = Path(spec["seed"])
    app, out = Path(spec["app"]), Path(spec["out"])
    theme, stage = spec["theme"], spec["stage"]
    profile, home, _, env = launcher.isolated(
        argparse.Namespace(channel=False, count=1, night=theme == "night", action="check"), 0)
    check(home.is_relative_to(cache) and profile.startswith("stress-") and not (home/profile).exists(),
          "Fresh synthetic profile required")
    env = {k: v for k, v in env.items() if not k.startswith("TG_OFFLINE_SEED_STRESS")}
    env.update(TG_RUST_ONLY=spec["strict"], LD_LIBRARY_PATH=str(app.parent))
    cmd = [str(app), "--root", str(home/profile), "--sample", str(launcher.SEED),
           "--open", "settings.appearance", "--" + theme, "--size", f"{panel.W},{panel.H}"]
    log = cache / "app.log"
    out.mkdir()
    info = dict(theme=theme, stage=stage, actions=[], stages=[], errors=[], retiredNodes=0, scrolled=None)
    def capture(name, chain=(), where="settings.appearance"):
        shot=out/(name+".png")
        tree=out/(name+".json")
        args=cmd[:]
        args[args.index("--open")+1]=where
        args+=["--wait","2.4"]+["--wait",".35"]*3
        for key in chain:
            if key.startswith("key:"):args+=["--key",key[4:]]
            else: args+=["--tap",key]
            args+=["--wait",".8"]+["--wait",".35"]*3
        args+=["--tree",str(tree),"--shot",str(shot)]
        with log.open("wb") as stream:
            p=subprocess.run(args,env=env,stdout=stream,stderr=subprocess.STDOUT,timeout=46)
        data = log.read_text(errors="replace")
        check("StressChat: seeded" not in data, "Unexpected stress history")
        screen=json.loads(tree.read_text()) if tree.exists() else {}
        rows=[]
        def visit(item):
            if isinstance(item,dict):
                if "id" in item:rows.append(item)
                for k,v in item.items():
                    if isinstance(v,(list,dict)):visit(v)
            elif isinstance(item,list):
                for v in item:visit(v)
        visit(screen)
        names=[str(v["id"]) for v in rows if v.get("visible",True) and v.get("id")]
        logged="OfflineAccountSeed: switched to the offline account" in data
        info["stages"].append(dict(name=name,rc=p.returncode,keys=chain,visible=names[:115],seed=logged,pixels=shot.stat().st_size if shot.exists() else 0))
        print(name,p.returncode,logged,len(names),names[:20],flush=True)
        if p.returncode!=0 or not names:print("sample log excerpt",data[-620:].replace(str(Path.home()),"home"))
        return names
    try:
        root=capture("00-first")
        capture("01-page",["key:pagedown"])
        capture("02-tab-page",["key:tab","key:pagedown"])
        capture("03-end",["key:end"])
        k=["theme_wallpaper"]
        if "theme_wallpaper" not in root:root=capture("04-enable",["theme_chat_mode"])
        if "theme_wallpaper" in root:
            capture("05-reopen-close",k+["modal.left"])
            capture("06-escape",k+["key:escape"])
            capture("07-preview-color",k+["accent","toggle-color"])
            capture("08-preview-pattern",k+["accent","toggle-pattern"])
            capture("09-default",k+["default"])
            capture("10-share",k+["accent","share"])
        sc="settings.shortcuts"
        capture("20-first",where=sc)
        capture("21-change",["quick_search"],sc)
        capture("22-escape",["quick_search","key:escape"],sc)
        capture("23-bind",["quick_search","key:ctrl+shift+j"],sc)
        names=capture("24-reopen",where=sc)
        if "reset:quick_search" in names:
            capture("25-revert",["reset:quick_search"],sc)
            capture("26-recheck",where=sc)
        capture("27-switch",["quick_search","key:delete"],sc)
        capture("30-privacy",where="settings.privacy")
        capture("31-presence",["presence"],"settings.privacy")
        capture("32-back",["presence","key:escape"],"settings.privacy")
        capture("33-bio",["bio"],"settings.privacy")
        capture("40-root",where="settings.root")
        capture("41-night-auto",["system"],"settings.autonight")
        capture("42-night-confirm",["theme_night_mode"])
        capture("43-disable",["disabled"],"settings.autonight")
    except Exception as error:
        info["errors"].append(type(error).__name__+" "+str(error)[:200])
    panel.save(out / "result.json", info)
    panel.save(cache / "sample.json", info)



def run():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("source", "app", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--strict", choices=["0", "1"], default="0")
    parser.add_argument("--theme", choices=["day", "night", "both"], default="both")
    parser.add_argument("--stage", choices=["discover", "cancel", "full"], default="full")
    args = parser.parse_args()
    source, app, out = args.source.resolve(), args.app.resolve(), args.output.resolve()
    check(app.name == "Telegram" and os.access(app, os.X_OK), "Expected executable Telegram")
    fixtures = cap.load_tools(source).fixtures
    out.mkdir(parents=True, exist_ok=False)
    summary = dict(app=panel.sha(app), loom=panel.sha(app.parent / "libloom_gpui.so"),
                   strict=args.strict, stage=args.stage, cases={}, verdict="incomplete")
    with tempfile.TemporaryDirectory(prefix="wallpaper-") as root:
        seed = Path(root) / "input"
        fixtures.media(seed)
        check(not (seed / "stress.json").exists(), "Expected plain media only")
        for theme in (("day", "night") if args.theme == "both" else (args.theme,)):
            home = Path(root) / ("run-" + theme)
            home.mkdir(mode=0o700)
            try:
                data = cap.run_one(home, dict(theme=theme, stage=args.stage, app=str(app),
                    source=str(source), seed=str(seed), out=str(out / theme), strict=args.strict))
            except Exception as error:
                data = dict(errors=[str(error)[:140]])
            summary["cases"][theme] = data
            panel.save(out / "summary.json", summary)
            print(theme, "errors", data["errors"], flush=True)
    cases = list(summary["cases"].values())
    failed = any(case["errors"] for case in cases)
    manual = [key for key in ("themeVerified", "scrolled", "cancelVerified", "saveVerified")
              if any(case.get(key) is False for case in cases)]
    summary.update(manual=manual, verdict="failed" if failed else "inspect" if manual else args.stage)
    panel.save(out / "summary.json", summary)
    print(summary["verdict"], "manual", manual, flush=True)
    check(not failed, "A transition failed, inspect summary.json and the sample screenshots")


if __name__ == "__main__":
    os.umask(0o077)
    check(sys.platform == "linux" and os.getuid() != 0, "Unprivileged Linux only")
    cap.offline()
    if sys.argv[1:2] == ["--one"]:
        one(json.loads(sys.argv[2]))
    else:
        run()
