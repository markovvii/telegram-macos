#!/usr/bin/python3
"""Offline Linux sample, Capture.py and PanelFocus.py beside this file.

Matched.py SOURCE BUNDLE/Telegram NEW_OUTPUT [--theme day|night|both]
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
    "fixtures.py": "3a55e1e8f2e6459093577bf83c17a06c99c2feab",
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
    info = dict(theme=theme, stage=stage, stages=[], errors=[])
    def capture(name, chain=(), where="settings.appearance"):
        shot=out/(name+".png")
        tree=out/(name+".json")
        args=cmd[:]
        link=where.startswith("tg://settings/appearance/")
        if link or not where:
            a=args.index("--open")
            del args[a:a+2]
        else:args[args.index("--open")+1]=where
        args+=["--wait","2.4"]+["--wait",".35"]*3
        for key in chain:
            if key.startswith("key:"):args+=["--key",key[4:]]
            elif key.startswith("wait:"):args+=["--wait",key[5:]]
            else: args+=["--tap",key]
            args+=["--wait",".8"]+["--wait",".35"]*3
        args+=["--tree",str(tree),"--shot",str(shot)]
        if link:args+=["--",where]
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
        info["stages"].append(dict(name=name,rc=p.returncode,keys=chain,visible=names[:320],seed=logged,pixels=shot.stat().st_size if shot.exists() else 0))
        print(name,p.returncode,logged,len(names),names[:20],flush=True)
        if p.returncode!=0 or not names:print("sample exit",p.returncode)
        return names
    try:
        def verify(name, steps=(), route="settings.appearance", need=(), absent=()):
            names=capture(name,steps,route)
            info["stages"][-1]["route"]=route
            missing=set(need)-set(names)
            wrong=set(absent)&set(names)
            item=info["stages"][-1]
            if missing or wrong or not item["pixels"] or not names or item["rc"]:
                info["errors"].append(f"{name} missing={sorted(missing)} unexpected={sorted(wrong)} rc={item['rc']}")
            return names
        bubble=["theme_chat_mode"]
        pick=["theme_wallpaper"]
        preview=pick+["accent"]
        top=verify("00-appearance",need=bubble+["theme_preview"])
        if not info["stages"][0]["seed"]:info["errors"].append("Offline seed not observed")
        if "theme_wallpaper" not in top:
            verify("01-bubbles",bubble,need=pick)
        verify("02-bubbles-off",bubble,need=bubble,absent=pick)
        verify("03-return",bubble+pick,need=["modal.left","modal.accept","default","accent"])
        verify("04-scrolled",route="tg://settings/appearance/text-size",need=["theme_text_size","theme_wallpaper"])
        verify("05-scrolled-picker",pick,"tg://settings/appearance/text-size",need=["modal.left","modal.accept","default","accent"])
        verify("06-close",pick+["modal.left"],need=pick,absent=["modal.root","accent"])
        verify("07-escape",pick+["key:escape"],need=pick,absent=["modal.root","accent"])
        verify("08-picker",pick,need=["default","accent","modal.header","modal.left","modal.accept"])
        verify("09-preview",preview,need=["chat-preview","apply","dismiss","share"])
        verify("10-color",preview+["toggle-color"],need=["apply","dismiss","color-picker"])
        verify("11-pattern",preview+["toggle-pattern"],need=["apply","dismiss","pattern-drawer","pattern-none"])
        verify("12-share-sheet",preview+["share"],need=["shareButton","dismiss","search"])
        verify("13-escape-preview",preview+["key:escape"],need=["accent"],absent=["chat-preview"])
        verify("14-cancel",preview+["dismiss"],need=["default","accent"],absent=["apply","dismiss"])
        verify("15-after-cancel",pick,need=["default","accent"])
        verify("16-save",preview+["apply"],need=pick,absent=["apply","dismiss","modal.root"])
        verify("17-reopened",pick,need=["default","accent"])
        verify("18-direct-default",pick+["default"],need=pick,absent=["modal.root"])
        verify("19-reopened",pick,need=["default","accent"])
        verify("20-file-key",pick+["modal.accept","key:escape"],need=["default","accent","modal.header"])
        if "cloud-builtin--0" in info["stages"][-1]["visible"]:
            verify("21-builtin",pick+["cloud-builtin--0"],need=pick,absent=["modal.root"])
            verify("22-builtin-reopen",pick,need=["default","accent"])
            verify("23-back-default",pick+["default"],need=pick,absent=["modal.root"])
        short="settings.shortcuts"
        quick=["quick_search"]
        overrides=["reset:quick_search"]
        verify("30-shortcuts",route=short,need=quick+["value:quick_search"],absent=overrides)
        verify("31-record",quick,short,need=quick)
        verify("32-cancel",quick+["key:escape"],short,need=quick,absent=overrides)
        verify("33-bind",quick+["key:ctrl+shift+j"],short,need=overrides)
        verify("34-reopen",route=short,need=overrides)
        verify("35-reset",overrides,short,need=quick,absent=overrides)
        verify("36-recheck",route=short,need=quick,absent=overrides)
        verify("40-account",route="settings.root",need=["info-name"])
        verify("41-private",route="settings.privacy",need=["presence","bio"])
        verify("42-bio",["bio"],"settings.privacy")
        verify("43-notifications",route="settings.notifications",need=["privateChats","groupChats"])
        verify("44-system-night",["system"],"settings.autonight",need=["system","disabled"])
        verify("45-night-prompt",["theme_night_mode"],need=["primary","secondary"])
        verify("46-prompt-escape",["theme_night_mode","key:escape"],need=bubble,absent=["primary","secondary"])
        verify("47-night-disabled",["disabled"],"settings.autonight",need=["system","disabled"])
        desktop = ["header-skin"]
        home = ""
        top = capture("50-desktop", ["skin.tdesktop", "wait:8"])
        info["stages"][-1]["route"]="settings.appearance"
        if "header-skin" not in top:
            first = info["stages"].pop()
            info["coldSkinAttempt"] = first
            if first["rc"] or not first["pixels"] or not top:
                info["errors"].append("Failed to load the first desktop skin attempt")
            for ext in (".json",".png"):
                (out/("50-desktop"+ext)).rename(out/("cold-attempt"+ext))
            verify("50-desktop", ["skin.tdesktop","wait:5"], need=desktop+pick)
        elif not info["stages"][-1]["pixels"] or info["stages"][-1]["rc"] or "theme_wallpaper" not in top:
            info["errors"].append("Desktop skin failed to settle")
        night="settings.autonight"
        verify("51-system", ["system","wait:1"], night, need=desktop+["disabled","system","nightAccent"])
        verify("52-initial", [], home, need=desktop, absent=["modal.root"])
        verify("53-drawer", desktop, home, need=desktop+["accounts","night"])
        menu=desktop+["night"]
        notice=["info","secondary","primary"]
        verify("54-notice", menu, home, need=desktop+notice)
        verify("55-escape", menu+["key:escape"], home, need=desktop, absent=["modal.root","secondary","primary"])
        verify("56-cancel", menu+["secondary"], home, need=desktop, absent=["modal.root","secondary","primary"])
        verify("57-picker", pick, need=desktop+["modal.left","default","accent","modal.accept"])
        verify("58-preview", preview, need=desktop+["apply","dismiss","chat-preview","share"])
        verify("59-back", preview+["dismiss","modal.left"], need=desktop+pick, absent=["apply","chat-preview","accent"])
        verify("60-confirm", menu+["primary"], home, need=desktop, absent=["modal.root","secondary","primary"])
        verify("61-verify", [], night, need=desktop+["disabled","system"], absent=["nightAccent","monochromeDark"])
        verify("62-builtin", ["skin.builtin","wait:4"], need=pick+["header-compose"], absent=desktop)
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
    manual = ["compare screenshots, values, overlays and visible state"]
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
