#!/usr/bin/python3
"""Read only the isolated offline sample, use the app's own controls and keep the modal plus selected accessibility frames."""
import hashlib, json, os, shutil, sys, time, subprocess
from pathlib import Path
sys.dont_write_bytecode=True
import Session as H
import Access as Q
import ProofPage as Page
import ReleaseTiming as T
Q.SCRIPT = Path(__file__).resolve()
CARD = (290, 40, 710, 820)


def pause(until):
    time.sleep(max(0,until-time.monotonic()))


def memory(pid):
    fields = Path(f"/proc/{pid}/status").read_text().splitlines()
    return {row.split(":")[0] : int(row.split()[1]) for row in fields if row.startswith(("VmHWM:","VmRSS:"))}


def shot(win,out,name,crop=CARD):
    from PIL import Image
    image = Image.frombytes("RGB",Q.SIZE,win.pixels(Q.SIZE[1]),"raw","BGRX")
    if crop:
        image = image.crop(crop)
    image.save(out / (name+".png"))


def tree(spec,cache,out,name,steps,height=860):
    from PIL import Image
    Q.SIZE=(1000,height)
    try:
        shown = Q.tree(spec,cache,out,["--wait","9","--tap","account-qr-code","--wait","5",*steps],name)
        relevant = ("tab-","sheet","colors-tab","gifts-empty","browse-gifts","gift-","palette-","emoji-picker-",
                    "code","card","share","close","capsule","toast","stage","scene-")
        selected = [{k: row[k] for k in ("id","frame","visible","role","enabled") if k in row}
                    for row in shown if str(row.get("id","")).startswith(relevant)]
        path = out/(name+".png")
        size = None
        if path.is_file():
            with Image.open(path) as image:
                size=image.size
        return dict(imageSize=size,requestedHeight=height,window=shown[0]["frame"],items=selected,total=len(shown))
    finally:
        Q.SIZE=H.SIZE=(1000,860)


def scroll_from_tree(tree):
    def frame(name):
        matches=[row["frame"][:4] for row in tree["items"] if row.get("id")==name and row.get("visible",True) and row.get("frame")]
        H.check(len(matches)==1,"missing scroll anchor "+name)
        return matches[0]
    root_x,root_y,window_w,window_h=tree["window"][:4]
    sx,sy,sw,sh=frame("sheet")
    vx,vy,vw,vh=frame("gifts-empty")
    # In the CLI tree QR controls are local to the centred modal. Its sheet fills the width and touches its bottom.
    stage_w,stage_h=sw,sy+sh
    H.check(sx==0 and 0<stage_w<=window_w and 0<stage_h<=window_h and vh>0 and vw>0,"invalid modal or scroll viewport")
    H.check(sx<=vx+vw/2<=sx+sw and sy<=vy+vh/2<=sy+sh,"scroll anchor outside panel")
    px=round(root_x+(window_w-stage_w)/2+vx+vw/2)
    py=round(root_y+(window_h-stage_h)/2+vy+vh/2)
    return dict(control="gifts-empty",frame=[vx,vy,vw,vh],window=tree["window"],sheet=[sx,sy,sw,sh],
                arguments=f"{px},{py},0,{-round(vh*2)}")


def show_tree(spec,cache,out,mode,result):
    records=result["trees"]={}
    if mode=="empty":
        extra=["--tap","tab-gift","--wait","3"]
        records["low"]=tree(spec,cache,out,"tree-low",extra,640)
        anchor=result["scrollAnchor"]=scroll_from_tree(records["low"])
        print("Scroll target from --tree",anchor,flush=True)
        records["scrolled"]=tree(spec,cache,out,"tree-scrolled",extra+["--scroll",anchor["arguments"],"--wait","2.5"],640)
    elif mode=="edges":
        # Supplement the live X11 sequence with the corresponding control trees.
        for phase,seconds in (("premium","15.5"),("readonly","27.5")):
            records[phase]=tree(spec,cache,out,"tree-"+phase,["--wait",seconds])
    if records:
        result["trees"]=records


def waves(win,out,log,kept,pid,result):
    H.wait_until(lambda:b"ExportFixture: shown" in log.read_bytes(),"QR Studio was not shown",25)
    opened=time.monotonic()
    pause(opened+3.0)
    shot(win,out,"initial")
    result["atRestKiB"]=memory(pid)
    result["samples"]=[]
    for i in range(4):
        event = opened+6+6*i
        pause(event-0.18)
        values,actual=[],[]
        for n in range(22):
            pause(event-0.15+n/15)
            data = win.pixels(Q.SIZE[1])
            actual.append(round(time.monotonic()-event,4))
            values.append(hashlib.sha256(data).hexdigest())
            if n in (1,5,9,14):
                shot(win,out,f"wave-{i}-{n:02}")
        pause(event+2.0)
        shot(win,out,f"live-{i}",None)
        before = memory(pid)
        H.wait_until(lambda:b"ExportFixture: failed" in log.read_bytes() or log.read_bytes().count(b"ExportFixture: kept")>i, f"export {i}",20)
        H.check(b"ExportFixture: failed" not in log.read_bytes(), "invalid wave export")
        result["samples"].append(dict(number=i,frames=len(values),distinct=len(set(values)),relativeSeconds=actual,
                                      beforeKiB=before,afterKiB=memory(pid)))
    for path in kept.iterdir():
        shutil.copyfile(path,out/path.name)
    (out/"links.txt").write_text("\n".join(Page.LINKS))
    lines=[line for line in log.read_text(errors="replace").splitlines() if "ExportFixture:" in line]
    result["timings"]=T.elapsed(lines)
    result["processKiB"]=memory(pid)


def timed(win,opened,out,result):
    keys=Page.EDGE_SHOTS
    delay=4
    start=opened+7
    for i,key in enumerate(keys):
        pause(start+1.50+delay*i)
        shot(win,out,key)
        if key in ("readonly","longname","widename"):
            # This Xvfb server and its selections belong exclusively to the network-isolated synthetic account.
            # Accept only the numeric marker from the current sample event.
            try:
                read=subprocess.run(["xclip","-selection","clipboard","-o"],timeout=0.8,capture_output=True,check=True)
                values=read.stdout.decode("ascii").strip().split()
                if len(values)==3+len(Page.MEASURE) and values[0]=="qr-frame" and float(values[1])==i:
                    result.setdefault("username",{})[key]=dict(zip(("scale",*Page.MEASURE),map(float,values[2:])))
            except (subprocess.SubprocessError,ValueError,OSError):
                pass


def interactive(spec,cache,out,mode,result):
    env,cmd=Q.base(spec,cache)
    kept=cache/"exports"
    if mode=="waves":
        kept.mkdir()
        env["TG_QR_EXPORT"]=str(kept)
    log=cache/"app.log"
    with H.process(["openbox","--sm-disable"]):
        H.wait_until(lambda:"window id #" in H.command("xprop","-root","_NET_SUPPORTING_WM_CHECK"),"WM start")
        Q.enable()
        with log.open("wb") as stream,H.process(cmd,env,stream) as child:
            win=H.Window(child.pid)
            controls=Q.Controls(child,cmd,win,result)
            H.wait_until(lambda:b"OfflineAccountSeed: switched" in log.read_bytes(),"sample account",65)
            time.sleep(3)
            controls.press("QR Code",28)
            opened=time.monotonic()
            if mode=="waves":
                waves(win,out,log,kept,child.pid,result)
            else:
                time.sleep(3.1)
                controls.find("Gift",30,True)
                controls.find("Share",40,True)
                time.sleep(1.3)
                shot(win,out,"studio",None)
                if mode=="empty":
                    controls.press("Gift",30)
                    time.sleep(3.0)
                    controls.find("Gift",44)
                    time.sleep(1.3)
                    shot(win,out,"live-low",None)
                    result["lowControls"]=[d for d,_ in controls.inspect() if d["name"] in ("Gift","Browse Gifts","No gifts yet")]
                    if controls.scroll_to_button():
                        shot(win,out,"live-scrolled",None)
                elif mode=="edges":
                    timed(win,opened,out,result)
            controls.verify()
            result["processKiB"]=memory(child.pid)
    result["issues"]=[l[-180:] for l in log.read_text(errors="replace").splitlines()
                      if "Fatal error" in l or "fatal error" in l or "qr.studio" in l and "error" in l.lower()][:15]


def single(spec):
    cache=Path.home()
    out=Path(spec["out"])
    out.mkdir()
    mode=out.name.split("-")[-1]
    result=dict(mode=mode,night=spec["night"],issues=[],errors=[],actions=[])
    try:
        show_tree(spec,cache,out,mode,result)
    except Exception as error:
        result["errors"].append(["--tree",type(error).__name__,str(error)[:160]])
    if mode=="empty":
        Q.SIZE=H.SIZE=(1000,640)
    try:
        interactive(spec,cache,out,mode,result)
    except Exception as error:
        result["errors"].append(["AT-SPI",type(error).__name__,str(error)[:160]])
    finally:
        Q.SIZE=H.SIZE=(1000,860)
    result["images"]=sorted(p.name for p in out.glob("*.png"))
    (cache/"sample.json").write_text(json.dumps(dict(mode=mode,night=spec["night"],count=len(result["images"]),issues=result["issues"],errors=result["errors"])))
    (out/"result.json").write_text(json.dumps(result,indent=2))
    H.check(not result["errors"],str(result["errors"]))


if __name__=="__main__":
    os.umask(0o077)
    H.offline()
    if sys.argv[1]=="--one":
        single(json.loads(sys.argv[2]))
    else:
        Q.main()
