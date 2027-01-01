#!/usr/bin/python3
"""Observe the disposable Xvfb sample using its AT-SPI tree and test-side phase markers."""
from pathlib import Path
import json,os,subprocess as sp,sys,time
import Session as h,Access as a,ExactPage as source,ExactPortal as private
import re,shutil,struct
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



def clip(target=None):
    private.isolated()
    try:
        job=sp.run(["xclip","-selection","clipboard","-o"]+(["-target",target] if target else []),capture_output=True,timeout=0.45)
        if job.returncode==0:
            return job.stdout if target else job.stdout.decode("ascii").strip()
    except (ValueError,OSError,sp.SubprocessError):
        return None

def integer(value):
    h.check(re.fullmatch(r"-?\d+(\.0+)?",value),"non-integral marker")
    return int(float(value))

def parse_marker(text,side,index):
    fields=text.split() if text else []
    if not fields or fields[0]!="qr-source" or integer(fields[1])!=index:
        return None
    h.check(len(fields)==(13 if side=="after" else 8),"incomplete source marker "+str(len(fields)))
    row=dict(index=index,length=integer(fields[2]),profiles=integer(fields[3]),palettes=integer(fields[4]),
             kind=fields[5],palette=integer(fields[6]),ink=fields[7].lower())
    if side=="after":
        row.update(zip(("ready","modules","parts","longest","total"),map(integer,fields[8:])))
    h.check(row["kind"] in ("c","b") and re.fullmatch(r"#[a-f0-9]{6,8}",row["ink"]),"unexpected palette data")
    return row

def wait_for_marker(side,index):
    deadline=time.monotonic()+(22 if index==0 else 10)
    while time.monotonic()<deadline:
        row=parse_marker(clip(),side,index)
        if row is not None:
            return row
        time.sleep(0.016)
    raise RuntimeError("missing state "+str(index))

def pause(at):
    time.sleep(max(0,at-time.monotonic()))

def sample_dense(win,report):
    from PIL import Image,ImageChops
    def pixels():
        area=win.win.get_image(400,300,200,200,win.x.ZPixmap,0xffffffff)
        return Image.frombytes("RGB",(200,200),area.data,"raw","BGRX")
    def start():
        if clip()=="qr-begin":
            return time.monotonic()
    deadline=time.monotonic()+20
    t=start()
    while t is None and time.monotonic()<deadline:
        time.sleep(0.014)
        t=start()
    h.check(t is not None,"dense input was not armed")
    due=t+0.8
    pause(due-0.28)
    before=pixels()
    points=[]
    while time.monotonic()<due+0.39:
        difference=ImageChops.difference(pixels(),before)
        changed=40000-difference.convert("L").histogram()[0]
        points.append([round(1000*(time.monotonic()-due),2),changed])
        time.sleep(0.016)
    first=next((x for x,c in points if c>2000),None)
    report["response"]=dict(origin="Observed initial clipboard marker + 800ms, includes polling uncertainty",
                            firstVisibleMs=first,box=[400,300,200,200],points=points)

def png(out,label,deadline):
    while time.monotonic()<deadline:
        data=clip("image/png")
        if data:
            h.check(24<len(data)<9*1024*1024 and data.startswith(b"\x89PNG\r\n\x1a\n"),"bad Xvfb image")
            h.check(struct.unpack(">II",data[16:24])==(1080,1920),"unexpected copy dimensions")
            (out/(label+"-copy.png")).write_bytes(data)
            return time.monotonic()
        time.sleep(0.025)
    return None

def save_result(picker,start,out,label):
    requests=sorted(picker.glob("request-*.json"))
    h.check(len(requests)-start in (0,1),"unexpected number of SaveFile calls")
    if len(requests)==start:
        return None
    info=json.loads(requests[start].read_text())
    target=picker/("image-"+str(start)+".jpg")
    h.wait_until(lambda:target.exists() and target.stat().st_size>100 and target.read_bytes()[-2:]==b"\xff\xd9","missing complete JPEG",1.3)
    h.check(target.is_file() and not target.is_symlink() and target.stat().st_size<9000000,"unexpected save destination")
    shutil.copyfile(target,out/(label+"-saved.jpg"))
    return info

def app_memory(child):
    records=Path("/proc",str(child.pid),"status").read_text().splitlines()
    return {k:int(line.split()[1]) for k in ("VmRSS","VmHWM") for line in records if line.startswith(k+":")}

def collect(controls,win,out,side,mode,report,picker):
    if mode in source.SIZES:
        sample_dense(win,report)
    report["stages"]=[]
    for i,(label,payload) in enumerate(source.cases(side,mode)):
        row=dict(label=label)
        report["stages"].append(row)
        row["marker"]=wait_for_marker(side,i)
        observed=time.monotonic()
        target=observed+source.ATTEMPT-source.PREPARED
        pause(observed+0.65)
        # Capture the settled QR, and bind it to a marker that is still active.
        row["initialNodes"]=snapshot(win,out,label,controls)
        h.check(parse_marker(clip(),side,i)==row["marker"],"state changed before capture")
        requests=len(list(picker.glob("request-*.json"))) if picker else 0
        row["requestsBefore"]=requests
        pause(target-0.14)
        action=source.ACTION.get(mode,"copyImage")
        row["action"]=action
        if action=="copyImage":
            started=None
            deadline=target+1.15
            while time.monotonic()<deadline:
                mark=clip()
                if mark and mark.startswith("qr-action ") and integer(mark.split()[1])==i:
                    started=time.monotonic()
                    break
                if not mark and time.monotonic()>target:
                    break
                time.sleep(0.007)
            copied=png(out,label,deadline)
            row["copied"]=copied is not None
            if copied is not None and started is not None:
                row["observedMs"]=round(1000*(copied-started),2)
        pause(target+1.18)
        answer=clip()
        if answer==source.ARRIVED:
            row["clipboard"]="ready"
        elif answer==source.TOO_LONG:
            row["clipboard"]="unencodable"
        elif answer and answer.startswith("qr-action ") and integer(answer.split()[1])==i:
            row["clipboard"]="action"
        elif row.get("copied"):
            row["clipboard"]="image"
        else:
            row["clipboard"]="unexpected"
        if action=="share":
            row["afterNodes"]=snapshot(win,out,label+"-attempt",controls)
        if picker:
            if mode in source.DOUBLE:
                pause(target+(source.SAVE-source.ATTEMPT)+1.2)
            row["save"]=save_result(picker,requests,out,label)
        row["memoryKiB"]=app_memory(controls.child)
        print(mode,side,label,row["marker"],row["clipboard"],bool(row.get("save")),flush=True)
    if picker:
        h.check(len(list(picker.glob("request-*.json")))==sum(bool(row.get("save")) for row in report["stages"]),"unassigned file selection request")


def run(spec):
    cache=Path.home()
    out=Path(spec["out"])
    out.mkdir()
    look,side,mode=out.name.split("-")
    assert mode in source.MODES[side] and spec["night"]==(look=="night")
    h.SIZE=a.SIZE=(1000,640 if mode=="empty" else 860)
    env,cmd=a.base(spec,cache)
    log=cache/"app.log"
    report=dict(mode=mode,side=side,night=spec["night"],actions=[])
    try:
        with h.process(["openbox","--sm-disable"]):
            h.wait_until(lambda:"window id #" in h.command("xprop","-root","_NET_SUPPORTING_WM_CHECK"),"missing WM")
            a.enable()
            with private.start(mode=="saveImage" or mode in source.DOUBLE) as picker, log.open("wb") as stream,h.process(cmd,env,stream) as child:
                if picker:
                    (picker/"client.pid").write_text(str(child.pid))
                h.offline(child.pid)
                win=h.Window(child.pid)
                controls=a.Controls(child,cmd,win,report)
                h.wait_until(lambda:b"OfflineAccountSeed: switched" in log.read_bytes(),"sample account",65)
                time.sleep(4)
                controls.press("QR Code",28)
                if mode=="edges":
                    edges(controls,win,out,report)
                elif mode=="empty":
                    time.sleep(4.5)
                    controls.press("Gift",30)
                    controls.find("Gift",44)
                    time.sleep(3.2)
                    scroll(controls,win,out,report)
                elif mode=="stock":
                    time.sleep(4.6)
                    controls.find("Gift",30)
                    report["stock"]=snapshot(win,out,"stock",controls)
                else:
                    collect(controls,win,out,side,mode,report,picker)
                controls.verify()
    except Exception as exc:
        report["error"]=[type(exc).__name__,str(exc)[:160]]
        raise
    finally:
        if (cache/"picker/error").is_file():
            report["pickerError"]=(cache/"picker/error").read_text()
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
