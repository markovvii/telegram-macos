#!/usr/bin/python3
"""Check wallpaper import limits by measuring two independent offline sample windows."""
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



LIMIT=10*1024*1024
CASES={
    "pixels":[("min-pass",501,801,None,"preview"),("long-fit",2048,4096,None,"preview"),
              ("long-over",2048,4097,None,"preview"),("thin-fit",501,4096,None,"preview"),
              ("thin-over",501,4106,None,"rejected"),("min-fail",500,801,None,"rejected")],
    "bytes":[("small",1800,1939,None,"preview"),("under",1800,1939,LIMIT-1,"preview"),
             ("equal",1800,1939,LIMIT,"preview"),("plus",1800,1939,LIMIT+1,"preview"),
             ("over",2048,1792,"raw","preview")],
}


def synthetic(path,width,height,target):
    from PIL import Image,ImageDraw,PngImagePlugin
    img=Image.new("RGB",(width,height),"#39bddf")
    canvas=ImageDraw.Draw(img)
    size=max(16,height//55)
    for y in range(0,height,size):
        for x in range((y//size%2)*size,width,size*2):
            canvas.rectangle((x,y,x+size-1,y+size-1),fill="#70105b")
    img.save(path,compress_level=0 if target else 6)
    if type(target) is int:
        # Keep the raster identical; a legal PNG comment fills the small gap to the exact byte limit.
        remaining=target-path.stat().st_size-12-len("Comment")-1
        h.check(0<remaining<64000,"Unexpected uncompressed PNG length")
        info=PngImagePlugin.PngInfo()
        info.add_text("Comment","x"*remaining)
        img.save(path,compress_level=0,pnginfo=info)
        h.check(path.stat().st_size==target,"Byte fixture did not meet its target")
    if target=="raw": h.check(path.stat().st_size>LIMIT,"Need an ordinary over-limit image")
    with Image.open(path) as check:
        check.load()
        h.check(check.size==(width,height) and check.format=="PNG","Invalid fixture")
    return dict(size=[width,height],format="PNG",bytes=path.stat().st_size,pixels=hashlib.sha256(img.tobytes()).hexdigest(),
                sha=hashlib.sha256(path.read_bytes()).hexdigest())


def examine(ui):
    from PIL import Image, ImageChops, ImageStat
    out=ui.out
    samples={}
    ui.result["cases"]=[]
    ui.result["chooser"]=[]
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

    nodes=ui.snapshot("01-settings","Bubble Mode",delay=3)
    if not w.matching(nodes,w.LINK):
        ui.press("Bubble Mode")
        ui.snapshot("02-bubbles",w.LINK)
    ui.press(w.LINK)
    ui.snapshot("03-gallery",OPEN,w.TILE)
    issues=[]
    for index,(case,width,height,target,expected) in enumerate(CASES[ui.result["set"]],1):
        key="case"+str(index)+"-"+case
        source=Path.home()/("Wallpaper"+str(index)+".png")
        attributes=synthetic(source,width,height,target)
        row=dict(case=case,input=attributes,expected=expected)
        ui.result["cases"].append(row)
        dialog(key)
        time.sleep(2.2)
        def ready():
            controls=ui.read()
            if w.matching(controls,BLUR) or any("image can't be used" in n["name"].lower() for n,_ in controls):
                return controls
        controls=h.wait_until(ready,"Neither image preview nor size rejection for "+case,23)
        ui.store(key+"-result",controls)
        shown=bool(w.matching(controls,BLUR) and w.matching(controls,"Apply"))
        row["preview"]=shown
        row["alerts"]=[n["name"] for n,_ in controls if "image can't be used" in n["name"].lower()]
        if shown:
            # Only the actual visible wallpaper, away from title, controls and preview text.
            with Image.open(out/(key+"-result.png")) as screenshot:
                tile=screenshot.crop(BOX).convert("RGB")
                samples[case]=tile
                row["visibleSHA256"]=hashlib.sha256(tile.tobytes()).hexdigest()
                row["lumaDeviation"]=round(ImageStat.Stat(tile.convert("L")).stddev[0],3)
                row["applyWidth"]=w.matching(controls,"Apply")[0][0]["frame"][2]
        passed=(not shown and bool(row["alerts"])) if expected=="rejected" else shown and row["lumaDeviation"]>1
        row["pass"]=passed
        if not passed: issues.append(case)
        print("Limit",json.dumps(row),flush=True)
        if shown:
            ui.press("Close")
            ui.snapshot(key+"-returned",OPEN,w.TILE,absent=("Apply",BLUR))
        elif index<len(CASES[ui.result["set"]]):
            ui.press("OK")
            ui.snapshot(key+"-returned",OPEN,w.TILE)
    if ui.result["set"]=="bytes":
        h.check(len({row["input"]["pixels"] for row in ui.result["cases"][:4]})==1,"Input rasters differ")
        def delta(first,second):
            diff=ImageChops.difference(samples[first],samples[second])
            return dict(changed=sum(max(px)>1 for px in diff.getdata()),
                        peak=max(channel[1] for channel in diff.getextrema()))
        comparisons={a+"-"+b:delta(a,b) for a,b in (("small","under"),("under","equal"),("equal","plus"))}
        ui.result["visibleDelta"]=comparisons
        print("Visible byte-limit transitions",comparisons,flush=True)
        if comparisons["small-under"]["changed"] or comparisons["equal-plus"]["changed"] or not comparisons["under-equal"]["changed"]:
            issues.append("visible change must occur at exactly 10 MiB")
    h.check(not issues,"Unexpected import result "+str(issues))
    ui.result["verified"]=True
    ui.verify()


def one(spec):
    os.environ["STRESS_CHAT_CACHE"]=str(Path.home())
    launcher=h.load_tools(spec["source"])
    out=Path(spec["out"])
    out.mkdir()
    env,cmd=w.start(spec,launcher)
    env.update(GDK_BACKEND="x11",GSK_RENDERER="cairo",GIO_USE_VFS="local",GSETTINGS_BACKEND="memory",
               GTK_A11Y="atspi",GTK_USE_PORTAL="0")
    result=dict(night=spec["night"],screens={},actions=[],errors=[],set=spec["set"],extended=spec.get("extended",False))
    try: w.live(env,cmd,out,result,examine)
    except Exception as error:
        print("Limit check error",type(error).__name__,str(error)[:150],flush=True)
        result["errors"].append(("live",type(error).__name__,str(error)[:180]))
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
        for name in CASES:
            home=Path(root)/("run-"+name)
            home.mkdir(mode=0o700)
            spec=dict(night=False,set=name,source=str(source),app=str(binary),seed=str(seed),out=str(dest/name))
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
