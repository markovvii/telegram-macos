#!/usr/bin/python3
"""Observe the disposable Xvfb sample using its AT-SPI tree and test-side phase markers."""
from pathlib import Path
import json,os,subprocess as sp,sys,time
import Session as h,Access as a,LatePage as source
a.SCRIPT=Path(__file__).resolve()

def lookup(controls,name):
    values=[(d,r) for d,r in controls.inspect() if d["name"]==name]
    return values[0] if len(values)==1 else None


def snapshot(win,folder,label,controls):
    controls.verify()
    win.snapshot(folder/(label+".png"))
    return [d for d,_ in controls.inspect() if d["name"] and d["role"]!="application"]


def read_marker(number):
    h.offline()
    h.check(os.environ.get("DISPLAY","").startswith(":"),"isolated Xvfb required")
    try:
        job=sp.run(["xclip","-selection","clipboard","-o"],capture_output=True,timeout=0.4)
        values=job.stdout.decode("ascii").split()
        if job.returncode==0 and len(values)>=6 and values[0]=="qr-phase" and float(values[1])==number:
            marker=dict(phase=number,editable=bool(float(values[2])),sheet=bool(float(values[3])),tab=values[4],toast=values[5])
            if len(values)>6:
                data=list(map(float,values[6:]))
                h.check(len(data)==len(source.PARAMETERS)+1,"bad text measurements")
                marker["username"]=dict(zip(("scale",*source.PARAMETERS),data))
            return marker
    except (ValueError,OSError,sp.SubprocessError):
        return None


def edges(controls,win,out,report):
    marks=report["markers"]={}
    for i,label in enumerate(source.PHASES):
        row=h.wait_until(lambda:read_marker(i),"missing source event "+label,21 if i==0 else 10)
        time.sleep(0.94)
        row["nodes"]=snapshot(win,out,label,controls)
        h.check(read_marker(i) is not None,"source changed before capture "+label)
        marks[label]=row
        print(label,row["phase"],row["editable"],row["sheet"],row["tab"],row["toast"],flush=True)


def frame_present(controls):
    button=lookup(controls,"Browse Gifts")
    if not button or not button[0]["frame"]:
        return None
    x,y,w,height=button[0]["frame"]
    return button[0]["frame"] if height>=37 and w>40 and y+height<=h.SIZE[1] else None


def scroll(controls,win,out,report):
    target=h.wait_until(lambda:lookup(controls,"Browse Gifts"),"missing accessible Browse Gifts",8)
    report["buttonBefore"]=target[0]
    report["initialNodes"]=snapshot(win,out,"live-low",controls)
    result=report["scroll"]={}
    # Attempt the component operation first, including when its frame is initially clipped.
    try:
        controls.verify()
        result["component"]=bool(target[1].get_component_iface().scroll_to(h.Atspi.ScrollType.ANYWHERE))
    except (h.GLib.Error,AttributeError,RuntimeError,TypeError) as err:
        result["component"]=type(err).__name__
    time.sleep(1.2)
    if not frame_present(controls):
        # X11 wheel-down is reported by XTest as button 5. There are no pointer clicks.
        # The anchor comes from the current, verified process's accessibility tree.
        from Xlib.ext import xtest
        for attempt in range(2):
            controls.verify()
            h.offline(controls.child.pid)
            label=h.wait_until(lambda:lookup(controls,"No gifts yet"),"missing live scroll anchor",5)[0]
            x,y,w,height=label["frame"]
            px,py=x+w//2,y+height//2
            h.check(w>0 and height>0 and 0<px<h.SIZE[0] and 0<py<h.SIZE[1],"bad live anchor")
            result.setdefault("wheel",[]).append(dict(source=label,point=[px,py]))
            h.command("xdotool","mousemove","--window",win.wid,str(px),str(py))
            time.sleep(0.18)
            controls.verify()
            pointer=win.win.query_pointer()
            h.check(abs(pointer.win_x-px)<=2 and abs(pointer.win_y-py)<=2,"pointer outside named label")
            for _ in range(6):
                xtest.fake_input(win.d,win.x.ButtonPress,detail=5)
                xtest.fake_input(win.d,win.x.ButtonRelease,detail=5)
                win.d.sync()
                time.sleep(0.09)
            time.sleep(1.5)
            if frame_present(controls):
                break
    report["finalNodes"]=snapshot(win,out,"live-scrolled",controls)
    result["after"]=frame_present(controls)
    print("Browse Gifts",result,flush=True)
    h.check(result["after"] is not None,"button remained clipped after scrolling")


def run(spec):
    cache=Path.home()
    out=Path(spec["out"])
    out.mkdir()
    mode=out.name.split("-")[-1]
    assert mode in source.MODES
    h.SIZE=a.SIZE=(1000,640 if mode=="empty" else 860)
    env,cmd=a.base(spec,cache)
    log=cache/"app.log"
    report=dict(mode=mode,night=spec["night"],actions=[])
    try:
        with h.process(["openbox","--sm-disable"]):
            h.wait_until(lambda:"window id #" in h.command("xprop","-root","_NET_SUPPORTING_WM_CHECK"),"missing WM")
            a.enable()
            with log.open("wb") as stream,h.process(cmd,env,stream) as child:
                h.offline(child.pid)
                win=h.Window(child.pid)
                controls=a.Controls(child,cmd,win,report)
                h.wait_until(lambda:b"OfflineAccountSeed: switched" in log.read_bytes(),"sample account",65)
                time.sleep(4)
                controls.press("QR Code",28)
                if mode=="edges":
                    edges(controls,win,out,report)
                else:
                    time.sleep(4.5)
                    controls.press("Gift",30)
                    controls.find("Gift",44)
                    time.sleep(3.2)
                    scroll(controls,win,out,report)
                controls.verify()
    except Exception as exc:
        report["error"]=[type(exc).__name__,str(exc)[:160]]
        raise
    finally:
        if log.exists():
            report["errors"]=[l[-190:] for l in log.read_text(errors="replace").splitlines() if
                         "fatal error" in l.lower() or "qr.studio" in l and "error" in l.lower()][:12]
        (out/"result.json").write_text(json.dumps(report,indent=2))
        (cache/"sample.json").write_text(json.dumps(dict(mode=mode,night=spec["night"],count=len(list(out.glob("*.png"))))))


if __name__=="__main__":
    os.umask(0o077)
    h.offline()
    if sys.argv[1]=="--one":
        run(json.loads(sys.argv[2]))
    else:
        a.main()
