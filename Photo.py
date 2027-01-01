#!/usr/bin/python3
"""Use Loom's ordinary Linux file chooser on a synthetic, offline --sample profile."""
import contextlib, hashlib, json, os, re, subprocess as sp, sys, tempfile, time
from pathlib import Path
import Session as h
import Wallpaper as w

OPEN="Select From File"
BLUR="Blurred"
PHOTO="Wallpaper 3, Photo"
BOX=(400,255,600,325)


def photo_nodes(nodes):
    return [d for d,_ in nodes if re.fullmatch(r"Wallpaper \d+, Photo(?:, Selected)?",d["name"]) and d["verbs"]]


def file_proof(cmd,result,stage):
    from PIL import Image
    # The app protects this directory. Compare storage hashes only within the same sample.
    root=Path(cmd[cmd.index("--root")+1]).resolve()
    h.check(root.is_relative_to(Path.home().resolve()) and "--sample" in cmd,"Expected isolated sample root")
    records=[]
    for p in sorted(root.glob("*/Wallpapers/*_isDark__?.png")):
        if p.is_symlink() or not p.resolve().is_relative_to(root): continue
        data=p.read_bytes()
        item=dict(style=p.stem[-1],blur="blur_isDark" in p.name,size=len(data),
                  file="Wallpapers/ID"+re.sub(r"^.*?(?=blur_isDark|_isDark)","",p.name),
                  storageSHA256=hashlib.sha256(data).hexdigest())
        if data.startswith((b"\x89PNG\r\n\x1a\n",b"\xff\xd8\xff")):
            with Image.open(p) as decoded:
                item.update(dimensions=decoded.size,RGB=hashlib.sha256(decoded.convert("RGB").tobytes()).hexdigest())
        records.append(item)
    result.setdefault("files",{})[stage]=records
    print("Sample wallpaper files",stage,records,flush=True)

def cold(env,cmd,out,result):
    cmd=cmd.copy()
    cmd[cmd.index("settings.appearance")]="wallpaper.picker"
    with h.process(["openbox","--sm-disable"]):
        h.wait_until(lambda:"window id #" in h.command("xprop","-root","_NET_SUPPORTING_WM_CHECK"),"missing WM")
        with h.process(cmd,env) as child:
            ui=w.Driver(child,cmd,out,result)
            chosen=photo_nodes(ui.snapshot("20-cold-gallery",OPEN,w.TILE,delay=5))
            h.check(len(chosen)==1 and chosen[0]["name"]==result["selected"],"No selected photo after cold start")
            ui.press(chosen[0]["name"])
            ui.snapshot("21-cold-preview",BLUR,"Apply","Close",delay=3)
            ui.press(BLUR)
            ui.snapshot("22-cold-sharp",BLUR,"Apply","Close",delay=3)
            file_proof(cmd,result,"cold")
            from PIL import Image,ImageStat
            cases={}
            for key in ["15-saved","16-sharp","18-reopened","21-cold-preview","22-cold-sharp"]:
                with Image.open(out/(key+".png")) as shot:
                    area=shot.crop(BOX).convert("RGB")
                    cases[key]=dict(rgb=hashlib.sha256(area.tobytes()).hexdigest(),
                                    std=round(ImageStat.Stat(area.convert("L")).stddev[0],3))
            result["cold"]=cases
            print("Cold preview",cases,flush=True)
            h.check(cases["21-cold-preview"]==cases["15-saved"]==cases["18-reopened"],"Cold blurred photo changed")
            h.check(cases["22-cold-sharp"]==cases["16-sharp"],"Cold underlying checkerboard changed")
            h.check(cases["22-cold-sharp"]["std"]>10,"Empty persisted photo")
            proofs=result["files"]
            h.check(proofs["applied"]==proofs["cold"] and proofs["applied"]!=proofs["before"],"Stored wallpaper changed")
            h.check({f["style"] for f in proofs["cold"] if f["blur"]}=={"0","1"},"No day/night wallpaper files")

def exercise(ui):
    from PIL import Image, ImageChops, ImageDraw, ImageStat
    out=ui.out
    source=Path.home()/"Synthetic.png"
    img=Image.new("RGB",(900,1350),"#39bddf")
    draw=ImageDraw.Draw(img)
    for y in range(0,img.height,24):
        for x in range((y//24%2)*24,img.width,48):
            draw.rectangle((x,y,x+23,y+23),fill="#70105b")
    if ui.result.get("large"):
        import Boundary
        ui.result["largeInput"]=Boundary.synthetic(source,2048,4097,None)
    else: img.save(source)
    (out/"input.png").write_bytes(source.read_bytes())
    ui.result["inputSHA256"]=hashlib.sha256(source.read_bytes()).hexdigest()
    ui.result["chooser"]=[]
    ui.result["measurements"]={}
    def find():
        for what in ("getwindowfocus","getactivewindow"):
            wid=h.command("xdotool",what)
            if wid==ui.win.wid or not wid.isdigit(): continue
            pid=h.command("xdotool","getwindowpid",wid)
            if not pid.isdigit() or pid==str(ui.child.pid): continue
            directory=Path("/proc")/pid
            try:
                exe=(directory/"exe").resolve(strict=True)
                if exe.name not in ("zenity","kdialog"): continue
                h.check(directory.stat().st_uid==os.getuid(),"Wrong chooser account")
                h.offline(pid)
                argv=(directory/"cmdline").read_bytes().split(b"\0")
                h.check(b"--file-selection" in argv or b"--getopenfilename" in argv,"Wrong chooser command")
                return wid,pid,exe
            except FileNotFoundError: continue
    def capture(wid,key):
        win=ui.win.d.create_resource_object("window",int(wid))
        g=win.get_geometry()
        h.check(g.depth in (24,32) and 80<g.width<=1600 and 80<g.height<=1200,"Unexpected dialog bounds")
        shot=win.get_image(0,0,g.width,g.height,ui.win.x.ZPixmap,0xffffffff)
        Image.frombytes("RGB",(g.width,g.height),shot.data,"raw","BGRX").save(out/(key+".png"))
    def dialog(key,cancel=False):
        ui.press(OPEN)
        wid,pid,exe=h.wait_until(find,"No real zenity/kdialog window",18)
        time.sleep(1.0)
        record=dict(name=exe.name,operation=key,cancel=cancel)
        ui.result["chooser"].append(record)
        with contextlib.suppress(Exception):
            record["buttons"]=[d["name"] for d,_ in w.actions(int(pid)) if d["verbs"] and
                d["name"].casefold() in ("open","cancel","select","ok")]
        print("Verified file chooser",record,flush=True)
        def xdo(*args):
            ui.verify()
            h.check(find()==(wid,pid,exe),"Chooser focus changed")
            sp.run(["xdotool",*args],check=True,timeout=10)
            time.sleep(.45)
        capture(wid,key+"-chooser")
        if cancel: xdo("key","--clearmodifiers","Escape")
        else:
            xdo("key","--clearmodifiers","ctrl+l")
            xdo("key","--clearmodifiers","ctrl+a")
            # GTK autocompletes directory prefixes while typing. Paste the absolute
            # path once, then check the private chooser field before submitting it.
            sp.run(["xclip","-selection","clipboard","-t","UTF8_STRING","-i"],input=os.fsencode(source),
                   stdout=sp.DEVNULL,stderr=sp.DEVNULL,check=True,timeout=8)
            xdo("key","--clearmodifiers","ctrl+v")
            time.sleep(.65)
            def fields():
                found=[]
                with contextlib.suppress(Exception):
                    for data,ref in w.actions(int(pid)):
                        if data["role"] not in ("entry","text"): continue
                        text=ref.get_text_iface()
                        if not text: continue
                        value=text.get_text(0,-1)
                        if value and source.name in value: found.append((value,ref))
                return found
            values=fields()
            if values and values[0][0]!=str(source):
                editable=values[0][1].get_editable_text_iface()
                if editable:
                    editable.set_text_contents(str(source))
                    time.sleep(.5)
                    values=fields()
            record["pathReadback"]=None if not values else values[0][0]==str(source)
            print("Chooser matches input",record["pathReadback"],flush=True)
            capture(wid,key+"-path")
            xdo("key","--clearmodifiers","Return")
            if find()==(wid,pid,exe):
                time.sleep(1)
                if find()==(wid,pid,exe):
                    capture(wid,key+"-waiting")
                    xdo("key","--clearmodifiers","Return")
        h.wait_until(lambda:h.command("xdotool","getwindowfocus")==ui.win.wid,"Chooser did not close",15)
        print("Dialog returned focus to Telegram",key,flush=True)
    def measure(key):
        ui.snapshot(key,BLUR,"Apply","Close",delay=3.0)
        with Image.open(out/(key+".png")) as image:
            region=image.crop(BOX).convert("RGB")
            info=ImageStat.Stat(region)
            metrics=dict(std=round(ImageStat.Stat(region.convert("L")).stddev[0],3),
                         rgb=[round(v,1) for v in info.mean])
            ui.result["measurements"][key]=metrics
            print("Picture",key,metrics,flush=True)
            return metrics["std"]
    def discard(key):
        ui.press("Close")
        ui.snapshot(key+"-confirm","Discard","Cancel")
        ui.press("Discard")
        return ui.snapshot(key+"-return",OPEN,w.TILE,absent=("Apply","Discard",BLUR))
    def selected(nodes):
        photos=photo_nodes(nodes)
        h.check(len(photos)==1 and photos[0]["name"].endswith(", Selected"),"No selected local photo")
        return photos[0]["name"]
    # Independent startup through Settings, including the real picker cancellation.
    nodes=ui.snapshot("01-settings","Bubble Mode",delay=3)
    if not w.matching(nodes,w.LINK):
        ui.press("Bubble Mode")
        ui.snapshot("02-bubbles",w.LINK)
    ui.press(w.LINK)
    before=ui.snapshot("03-gallery",OPEN,w.TILE)
    h.check(not photo_nodes(before),"Unexpected sample image")
    dialog("04-cancel",True)
    h.check(not photo_nodes(ui.snapshot("05-cancelled",OPEN,w.TILE,absent=("Apply",BLUR))),"Cancel added photo")
    dialog("06-open")
    first=measure("07-sharp")
    ui.press(BLUR)
    blurred=measure("08-blur")
    h.check(not photo_nodes(discard("09-discard")),"Discard added photo")
    dialog("10-again")
    second=measure("11-restored")
    ui.press(BLUR)
    second_blur=measure("12-blur")
    if ui.result.get("extended"): file_proof(ui.cmd,ui.result,"before")
    ui.press("Apply")
    ui.snapshot("13-applied",w.LINK,absent=("Apply",w.TILE,BLUR),delay=3)
    ui.press(w.LINK)
    chosen=selected(ui.snapshot("14-selected",OPEN,w.TILE,delay=2))
    ui.press(chosen)
    saved=measure("15-saved")
    ui.press(BLUR)
    restored=measure("16-sharp")
    chosen=selected(discard("17-discard"))
    ui.press(chosen)
    final=measure("18-reopened")
    ui.result["selected"]=chosen
    if ui.result.get("extended"):
        file_proof(ui.cmd,ui.result,"applied")
        source.unlink()
    h.check(min(first,second,restored)>10,"Synthetic checkerboard absent")
    h.check(max(blurred,second_blur,saved,final)<min(first,second,restored)*.75,"Image did not visibly blur")
    h.check(abs(first-second)<max(3,first*.1),"Discard failed to restore unblurred input")
    ui.result["verified"]=True
    ui.verify()


def restart(env,args,out,result):
    args=args.copy()
    args[args.index("settings.appearance")]="wallpaper.picker"
    tree=out/"19-restart.json"
    proc=sp.run(args+["--size","1000x860","--wait","10","--shot",str(out/"19-restart.png"),"--tree",str(tree)],
                env=env,capture_output=True,timeout=70)
    h.check(proc.returncode==0 and tree.is_file(),"No picker tree")
    items=json.loads(tree.read_text())
    for item in items:
        if item.get("id")=="selection" and item.get("visible"):
            result["restart"]=dict(label=item.get("label",""),visible=True)
            print("Photo selection after restart",result["restart"],flush=True)
            h.check(result["restart"]["label"].startswith(PHOTO),"Wrong selection type")
            return
    raise RuntimeError("No restored photo selection")


def one(spec):
    os.environ["STRESS_CHAT_CACHE"]=str(Path.home())
    launcher=h.load_tools(spec["source"])
    out=Path(spec["out"])
    out.mkdir()
    env,cmd=w.start(spec,launcher)
    env.update(GDK_BACKEND="x11",GSK_RENDERER="cairo",GIO_USE_VFS="local",GSETTINGS_BACKEND="memory",
               GTK_A11Y="atspi",GTK_USE_PORTAL="0")
    result=dict(night=spec["night"],screens={},actions=[],errors=[],extended=spec.get("extended",False),large=spec.get("set")=="large")
    try:
        w.live(env,cmd,out,result,exercise)
    except Exception as error:
        print("Photo error",type(error).__name__,str(error)[:150],flush=True)
        result["errors"].append(("live",type(error).__name__,str(error)[:180]))
    if "13-applied" in result["screens"]:
        try: restart(env,cmd,out,result)
        except Exception as error:
            print("Photo restart error",type(error).__name__,str(error)[:150],flush=True)
            result["errors"].append(("restart",type(error).__name__,str(error)[:180]))
    if result.get("extended") and result.get("verified"):
        try: cold(env,cmd,out,result)
        except Exception as error:
            print("Cold photo error",type(error).__name__,str(error)[:160],flush=True)
            result["errors"].append(("cold",type(error).__name__,str(error)[:180]))
    (out/"observed.json").write_text(json.dumps(result,indent=2))
    (Path.home()/"sample.json").write_text(json.dumps(result))


def main():
    source,binary,dest=(Path(p).resolve() for p in sys.argv[1:4])
    launcher=h.load_tools(source)
    dest.mkdir(parents=True)
    failed=[]
    with tempfile.TemporaryDirectory(prefix="wallpaper-photo-") as root:
        seed=Path(root)/"input"
        launcher.fixtures.prepare(seed,launcher.fixtures.history(6,only=("text",)))
        for name in ("day","night"):
            home=Path(root)/("run-"+name)
            home.mkdir(mode=0o700)
            spec=dict(night=name=="night",source=str(source),app=str(binary),seed=str(seed),out=str(dest/name))
            h.SCRIPT=Path(__file__).resolve()
            try:
                result=h.run_one(home,spec)
                if result["errors"] or not result.get("verified"): failed.append((name,result["errors"]))
            except Exception as error: failed.append((name,str(error)[:240]))
    h.check(not failed,f"Review {failed}")


if __name__=="__main__":
    os.umask(0o077)
    h.offline()
    if sys.argv[1]=="--one": one(json.loads(sys.argv[2]))
    else: main()
