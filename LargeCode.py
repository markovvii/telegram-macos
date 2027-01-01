#!/usr/bin/env python3
"""Measure a maximal 177-module code in the original card renderer. The release driver itself requests Copy Image."""
from pathlib import Path
import hashlib, json, time, os, re

PAYLOAD="a"*1663
CASES={"large":(177,14,PAYLOAD),"longlink":(53,2,"https://t.me/"+"longname"*12)}
EVENTS='''state sampleMeasure = nil
state sampleSent = false

on sampleLinkPicked(link) {
    if !sampleSent {
        sampleSent = true
        contactOnly = true
        contact = ["url": join(map(range(1663), n => "a"), ""), "expires": app.now() + 1800]
        emit("change", "contact")
        sampleMeasure = after(0.35) {
            let paths = cardCode?.shape ?? []
            let biggest = reduce(paths, 0, (n, p) => max(n, count(p)))
            let bytes = reduce(paths, 0, (n, p) => n + count(p))
            ui.copy("qr-large " + str(codeReady ? 1 : 0) + " " + str(count(cardCode?.rows ?? [])) + " " + str(count(paths)) + " " + str(biggest) + " " + str(bytes) + " " + str(count(shareURL())))
        }
    }
}

'''


def fixture(action):
    if action=="large":
        return EVENTS
    assert action=="longlink"
    return EVENTS.replace('join(map(range(1663), n => "a"), "")',json.dumps(CASES[action][2]))


def trace_pixels(win,log,opened,pause):
    # Both original and moved cards are measured at the same in-window pixels.
    # This includes the document, rasterisation and composition until the new code is visible.
    from PIL import Image,ImageChops
    stamp=re.search(r"(\d\d):(\d\d):(\d\d)[.,](\d{3}).*?ExportFixture: shown",log.read_text(errors="replace"))
    link_at=opened+6
    origin="observed shown line + 6s"
    if stamp:
        h,m,s,f=map(int,stamp.groups())
        now=time.monotonic()
        ago=(time.time()-(h*3600+m*60+s+f/1000)+43200)%86400-43200
        if abs(now-ago-opened)<0.6:
            link_at=now-ago+6
            origin="shown timestamp + 6s"
    pause(link_at-0.18)
    samples=[]
    while time.monotonic()<link_at+1.39:
        raw=win.win.get_image(400,300,200,200,win.x.ZPixmap,0xffffffff)
        pixels=Image.frombytes("RGB",(200,200),raw.data,"raw","BGRX").convert("L")
        samples.append((round((time.monotonic()-link_at)*1000,2),pixels))
        time.sleep(0.018)
    assert len(samples)>1
    def changed(p,q): return sum(ImageChops.difference(p,q).histogram()[48:])
    start,end=samples[0][1],samples[-1][1]
    samples=[[t,changed(pic,start),changed(pic,end)] for t,pic in samples]
    return dict(crop=[400,300,200,200],origin=origin,samples=samples,
                firstVisibleMs=next((t for t,old,new in samples if t>=0 and old>2000),None),
                settledMs=next((t for t,old,new in samples if t>=0 and old>2000 and new<400),None))


def record(win,log,kept,out,report,opened,pause,counts,sample_text,sample_png):
    # At t=6 the existing release fixture sends a link. Its first automatic copy is at t=9.
    report["tracePixels"]=trace_pixels(win,log,opened,pause)
    pause(opened+7.5)
    marker=sample_text()
    while marker is None and time.monotonic()<opened+8.32:
        time.sleep(0.06)
        marker=sample_text()
    report["large"]=row=dict(marker=marker,before=counts(log,kept))
    win.snapshot(out/"large.png")
    pause(opened+9.55)
    row["clipboardPNG"]=sample_png(out,opened+11.15)
    pause(opened+11.2)
    row["after"]=counts(log,kept)
    row["afterSeconds"]=round(time.monotonic()-opened-9,3)
    win.snapshot(out/"large-attempt.png")


def inspect(folder,result,errors,notes):
    from PIL import Image
    from FinalCompare import decoded
    from ReleaseTiming import elapsed
    expected,parts,text=CASES[result["action"]]
    row=result["large"]
    marker=row.get("marker")
    if os.environ.get("OLD_CARDS")=="1":
        result["referenceModules"]=expected
    elif marker and len(marker)==6:
        ready,rows,bands,biggest,total,length=marker
        result["matrix"]=dict(ready=ready,modules=rows,parts=bands,longest=biggest,totalBytes=total,characters=length)
        if not (ready==1 and rows==expected and bands==parts and 0<biggest<=65536 and biggest<total<1048576 and length==len(text)):
            errors.append([folder.name,"wrong multi-band code marker",marker])
    else:
        errors.append([folder.name,"missing multi-band marker",marker])
    before,after=row["before"],row["after"]
    if before["files"] or before["automaticCopies"] or before["deliveries"] or before["failures"]:
        errors.append([folder.name,"premature export"])
    if after["automaticCopies"]!=1 or after["deliveries"]!=1 or after["automaticShares"] or after["failures"]:
        errors.append([folder.name,"multi-band code export failed",after])
        return result
    raws=list(folder.glob("*.raw"))
    if len(raws)!=1:
        errors.append([folder.name,"expected one raw export",len(raws)])
        return result
    raw=raws[0]
    _,dimensions,stride,_=raw.name.split(".")
    size=tuple(map(int,dimensions.split("x")))
    assert size==(1080,1920) and raw.stat().st_size==int(stride)*size[1]
    direct=Image.frombytes("RGBA",size,raw.read_bytes(),"raw","BGRA",int(stride)).convert("RGB")
    result["timing"]=elapsed(result["log"],count=1)[0]
    result["files"]={}
    for filename in ("0-app.jpg","clipboard.png","large.png"):
        path=folder/filename
        if not path.is_file():
            errors.append([folder.name,"missing",filename])
            continue
        with Image.open(path) as image:
            report=result["files"][filename]=dict(size=image.size,sha256=hashlib.sha256(path.read_bytes()).hexdigest())
            if filename!="large.png":
                assert image.size==size and getattr(image,"n_frames",1)==1
            if filename=="clipboard.png":
                report["sameRGB"]=direct.tobytes()==image.convert("RGB").tobytes()
                if not report["sameRGB"]:
                    errors.append([folder.name,"clipboard differs from delivered RGB"])
        read=decoded(path)["result"]
        report["read"]=read==[text]
        if read and not report["read"]:
            errors.append([folder.name,"wrong multi-band payload",filename])
        elif not read:
            notes.append([folder.name,"no ZBar result for dense code",filename])
    return result
