#!/usr/bin/python3
"""Compare screenshots, card payloads, button reachability, motion samples and process memory in the release sample."""
import hashlib, json, os, shutil, sys
from pathlib import Path
from PIL import Image,ImageChops
from FinalCompare import decoded, main as export_comparison
from FinalFixture import LINKS
from ProofPage import CONTACT, EDGE_SHOTS, TOASTS, MODES

THEMES=("day","night")
SIDES=("before","after")
EXPECT={
    "pending":"https://t.me/contact/aB3dE6gH9jK2mN5pQ8rS1tU4vW7xY0zC",
    "arrived":CONTACT,
    "permanent":"https://t.me/telegram?free=sample",
    "refused":"https://t.me/telegram?free=sample",
    "readonly":"https://t.me/durov",
    "longname":"https://t.me/some_long_username_1234567890",
    "widename":"https://t.me/"+"W"*32,
}
SHOTS={
    "original":("settings","studio","share-menu","colors","tree-color","tree-emoji","tree-gift"),
    "empty":("studio","live-low","tree-low","tree-scrolled"),
    "edges":EDGE_SHOTS,
    "messages":TOASTS,
    "waves":("initial","live-0","live-1","live-2","live-3"),
    "paid":("live-paid","live-burning","live-menu","live-left","live-menu-permanent","live-restored"),
}


def rect(group,name):
    return next((row for row in group["items"] if row.get("id")==name),{})


def button_pixels(path):
    with Image.open(path) as src:
        image=src.convert("RGB")
    w,h=image.size
    middle=w//2
    floor=600 if h==640 else 770 if h==780 else h-50
    target=((36,129,204),(0,136,255))
    pixels=image.load()
    rows=[]
    for y in range(floor-150,floor+5):
        selected=[]
        for x in range(middle-150,middle+150):
            r,g,b=pixels[x,y]
            if b<182 or r>60:
                continue
            if any(max(abs(r-tr),abs(g-tg),abs(b-tb))<=14 for tr,tg,tb in target):
                selected.append(x)
        if len(selected)>=45 and selected[0]<middle-24 and selected[-1]>middle+24:
            rows.append((y,selected[0],selected[-1]))
    if not rows:
        return dict(height=0)
    top,bottom=rows[0][0],rows[-1][0]+1
    left,right=min(v[1] for v in rows),max(v[2] for v in rows)+1
    bright=sum(min(pixels[x,y])>=226 for x in range(left+16,right-16) for y in range(top+4,bottom-4))
    return dict(height=len(rows),bounds=[left,top,right,bottom],gap=floor-bottom,whitePixels=bright)


def inspect(folder,mode,errors,notes):
    record=json.loads((folder/"result.json").read_text())
    source="/".join(folder.parts[-3:])
    info={"images":len(list(folder.glob("*.png"))),"issues":record.get("issues",[])}
    info["actions"]=record.get("actions",[])
    if record.get("errors"):
        errors.append([source,"driver errors",record["errors"]])
    expected=["QR Code"]+{"empty":["Gift"],"edges":[],"waves":[]}[mode]
    if [a["name"] for a in info["actions"] if a["accepted"]]!=expected:
        errors.append([source,"missing accessible action",expected])
    if info["issues"]:
        errors.append([source,"reported issues",info["issues"]])
    for name in SHOTS[mode]:
        if not (folder/f"{name}.png").is_file():
            errors.append([source,"missing",name])
    if mode=="edges":
        info["read"]={}
        points=info["username"]=record.get("username",{})
        if set(points)!={"readonly","longname","widename"}:
            notes.append([source,"inspect username pixels, partial geometry",list(points)])
        for label,line in points.items():
            size=line["size"]
            if not (line["width"]==260 and line["height"]>0 and 12<=size<=24):
                errors.append([source,label,"unexpected name geometry",line])
            if (label=="readonly" and size!=24) or (label=="longname" and size>=24) or (label=="widename" and size!=12):
                notes.append([source,label,"check fitting on the installed typeface",size])
        trees = {phase:{item["id"] for item in group["items"] if item.get("visible",True)}
                 for phase,group in record.get("trees",{}).items()}
        info["activeControls"]={key:sorted(items) for key,items in trees.items()}
        premium=trees.get("premium",set())
        readonly=trees.get("readonly",set())
        if not {"toast","toast-action"} <= premium:
            notes.append([source,"inspect the premium overlay and action"])
        if not readonly.intersection({"card","share","code"}):
            notes.append([source,"inspect read-only capture, no modal controls in the frame tree"])
        elif readonly.intersection({"sheet","capsule","tab-color","tab-gift"}):
            errors.append([source,"editable controls remain visible without rights"])
        for key,expected in EXPECT.items():
            output=decoded(folder/(key+".png"))
            info["read"][key]={"expected":expected,"actual":output["result"]}
            if output["result"] and output["result"]!=[expected]:
                errors.append([source,key,"wrong code",output["result"]])
            elif output["result"]!=[expected]:
                notes.append([source,key,"needs independent scan"])
        if changed(folder/"readonly.png",folder/"editable.png").get("changed",0)<100:
            errors.append([source,"read-only and editable look identical"])
        if changed(folder/"permanent.png",folder/"refused.png").get("changed",0)<100:
            errors.append([source,"refusal has no visible effect"])
    if mode=="messages":
        pixels=set()
        for key in TOASTS:
            with Image.open(folder/(key+".png")) as image:
                pixels.add(hashlib.sha256(image.crop((10,530,410,765)).tobytes()).hexdigest())
        info["distinctMessages"]=len(pixels)
        if len(pixels)!=len(TOASTS):
            notes.append([source,"distinct toast crops",len(pixels)])
    if mode=="original":
        info["controls"]={name:sorted(set(row.get("id") for row in tree["items"]))[:80] for name,tree in record["trees"].items()}
        for name,ids in info["controls"].items():
            if "sheet" not in ids:
                notes.append([source,name,"inspect the sheet image and tree"])
    if mode=="empty":
        info["scrollAnchor"]=record.get("scrollAnchor")
        info["scroll"]=record.get("scroll")
        info["lowControls"]=record.get("lowControls")
        visible=info["liveButton"]={name:button_pixels(folder/(name+".png")) for name in ("live-low","tree-low","tree-scrolled","live-scrolled") if (folder/(name+".png")).is_file()}
        for name in ("tree-scrolled",):
            b=visible[name]
            if b["height"]<38 or b.get("whitePixels",0)<20 or b.get("gap",-1)<10:
                notes.append([source,name,"inspect button in the settled X11 capture",b])
        frames=info["frames"]={}
        for name,tree in record["trees"].items():
            frame=frames[name]=dict(size=tree["imageSize"])
            sheet,button=rect(tree,"sheet"),rect(tree,"browse-gifts")
            frame.update(button=button,sheet=sheet,empty=rect(tree,"gifts-empty"))
            if not (button.get("frame") and sheet.get("frame")):
                notes.append([source,name,"inspect empty gift image and tree"])
                continue
            b,s=button["frame"],sheet["frame"]
            frame["gap"]=round(s[1]+s[3]-b[1]-b[3],2)
            if abs(b[3]-40)>1 or (name!="low" and frame["gap"] < -1):
                notes.append([source,name,"button geometry",b,frame["gap"]])
    if mode=="paid":
        info["motion"]={key:record[key] for key in ("pour","burn","leave")}
        for key,values in info["motion"].items():
            if values["different"]<2:
                notes.append([source,key,"no visible animation"])
    if mode=="waves":
        info.update(peakResidentKiB=record["processKiB"]["VmHWM"],atRestKiB=record["atRestKiB"]["VmRSS"],
                    timings=record["timings"],samples=record["samples"])
        if len(info["timings"])!=4:
            errors.append([source,"missing timings"])
        if any(s["distinct"] < 2 for s in info["samples"][1:]):
            notes.append([source,"some transitions have only a single distinct frame"])
    return info


def changed(left,right):
    with Image.open(left) as x,Image.open(right) as y:
        result=dict(before=x.size,after=y.size)
        if x.size==y.size:
            r,g,b=ImageChops.difference(x.convert("RGB"),y.convert("RGB")).split()
            delta=ImageChops.lighter(ImageChops.lighter(r,g),b)
            result.update(changed=sum(delta.histogram()[1:]),largest=delta.getextrema()[1],bounds=delta.getbbox())
        return result


def compare(root):
    errors,notes=[],[]
    summary=dict(revisions={side:os.environ[side.upper()] for side in SIDES},savedAfter=os.environ['SAVED_AFTER'],errors=errors,notes=notes,
                 groups={},pixels={},exports={},
                 profileCases=[dict(position=i,profile=0 if i==0 else 950+i,label=label,ink=ink,link=LINKS[i])
                               for i,(label,ink) in enumerate((("Default","#050506"),("Profile blue","#2869e3"),
                                                               ("Profile red","#d54c55"),("Profile green","#328c56")))],
                 usernameCases=dict(pending="No public username",readonly="@DUROV",
                                    longname="@SOME_LONG_USERNAME_1234567890",widename="@"+"W"*32))
    out=root/"summary"
    out.mkdir(parents=True,exist_ok=True)
    for mode in MODES:
        for look in THEMES:
            group=root/mode/look
            key=f"{mode}/{look}"
            observations=summary["groups"][key]={}
            for side in SIDES:
                try:
                    observations[side]=inspect(group/side,mode,errors,notes)
                except Exception as exc:
                    errors.append([key,side,str(exc)])
            pairs=summary["pixels"][key]={}
            for name in SHOTS[mode]:
                try:
                    pairs[name]=changed(group/"before"/(name+".png"),group/"after"/(name+".png"))
                except Exception as exc:
                    errors.append([key,name,str(exc)])
            if mode=="waves":
                try:
                    status=export_comparison([str(group),str(group/"jpeg")])
                    summary["exports"][look]=json.loads((group/"jpeg/result.json").read_text())
                    if status:
                        errors.append([key,"export comparison failed"])
                except Exception as exc:
                    errors.append([key,str(exc)])
    (out/"report.json").write_text(json.dumps(summary,indent=2))
    print("Release scenarios", len(summary["groups"]), "errors",len(errors),"notes",len(notes))
    print("Errors",errors[:12])
    print("Notes",notes[:16])
    assert not errors


if __name__=="__main__":
    compare(Path(sys.argv[1]))
