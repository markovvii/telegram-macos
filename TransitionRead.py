#!/usr/bin/python3
"""Check all attempted destinations before and after the late contact link, retaining evidence and real platform JPEGs."""
from pathlib import Path
import hashlib,json,os,sys
from PIL import Image
from FinalCompare import decoded,ink
from TransitionPage import PLACEHOLDER,ARRIVED,STATES,ACTIONS,ACTION_NAMES,PHASE_NAMES
import LargeCode


def inspect(folder,issues,notes):
    action=folder.name.split("-")[-1]
    result=json.loads((folder/"result.json").read_text())
    assert result["action"]==action
    bad=[]
    screens=result["screens"]={}
    shots={"initial":PLACEHOLDER}
    assert action in ACTIONS
    assert [a["name"] for a in result["actions"] if a["accepted"]]==["QR Code"]
    if action in LargeCode.CASES:
        return LargeCode.inspect(folder,result,issues,notes)
    assert [row["phase"] for row in result["stages"]]==list(STATES)
    for i,row in enumerate(result["stages"]):
        phase=row["phase"]
        shots[phase]=ARRIVED if phase=="ready" else PLACEHOLDER
        if phase!="ready":
            shots[phase+"-attempt"]=PLACEHOLDER
        before,after=row["before"],row["after"]
        if before["deliveries"] or before["failures"] or before["files"]:
            bad.append(phase+" export before the requested action")
        marker=row.get("marker")
        if marker is not None:
            if marker[0]!=i or marker[1]!=int(i!=2) or marker[2]<21 or marker[3]!=int(i>=2):
                bad.append(phase+" wrong readiness marker "+str(marker))
        else:
            notes.append([folder.name,phase,"no clipboard marker"])
        if after["automaticShares"] or after["automaticCopies"]!=min(3,i+1):
            bad.append(phase+" did not remain inside the intended export interval")
        expected=int(phase=="ready" and action!="copyLink")
        if after["deliveries"]!=expected or after["failures"] or (not expected and after["files"]):
            bad.append(phase+" delivery count or encoder failure")
        if phase!="ready" and marker is not None:
            expected_clipboard="unencodable" if action=="copyLink" and phase=="unencodable" else marker
            if row.get("afterClipboard")!=expected_clipboard:
                bad.append(phase+" isolated clipboard changed unexpectedly")
        if action=="copyLink":
            answer=row.get("clipboard")
            if phase=="ready" and answer!="arrived":
                bad.append("Copy Link did not reach the isolated clipboard after recovery")
            if phase=="unencodable" and answer!="unencodable":
                bad.append("Copy Link did not copy the nonempty text independently of image encoding")
            if phase in ("nil","empty") and answer!=marker:
                bad.append(phase+" Copy Link modified the diagnostic clipboard while no link existed")
    if action!="copyLink":
        raw,=folder.glob("*.raw")
        _,dimensions,stride,_=raw.name.split(".")
        size=tuple(map(int,dimensions.split("x")))
        assert size in (((400,740),(400,760)) if action=="share" else ((1080,1920),))
        assert raw.stat().st_size==int(stride)*size[1]
        image=Image.frombytes("RGBA",size,raw.read_bytes(),"raw","BGRA",int(stride))
        path=folder/"0-app.jpg"
        with Image.open(path) as jpeg:
            assert jpeg.format=="JPEG" and jpeg.size==size and getattr(jpeg,"n_frames",1)==1
        qrcode=decoded(path)
        if qrcode["result"]!=[ARRIVED] or qrcode["status"]!=0:
            bad.append("JPEG does not carry the late contact link")
        result["export"]=dict(size=size,decoder=qrcode,rgba=hashlib.sha256(image.tobytes()).hexdigest(),
                               sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        if action=="copyImage":
            clipboard=folder/"clipboard.png"
            if clipboard.exists():
                with Image.open(clipboard) as png:
                    assert png.size==size and png.format=="PNG"
                    same=png.convert("RGB").tobytes()==image.convert("RGB").tobytes()
                read=decoded(clipboard)
                result["clipboardPNG"]=dict(same=same,decoder=read)
                if not same or read["result"]!=[ARRIVED]:
                    bad.append("clipboard PNG content did not match the delivered image")
            else:
                notes.append([folder.name,"copy delivered, no system PNG proof in Xvfb"])
    for name,payload in shots.items():
        path=folder/(name+".png")
        scan=decoded(path)
        with Image.open(path) as img:
            screens[name]=dict(expected=payload,actual=scan["result"],size=img.size,
                               centralInk=ink(img.convert("RGB"),img.width//2,img.height//2-30,100))
        if scan["result"] and scan["result"]!=[payload]:
            bad.append(name+" wrong preview payload "+str(scan["result"]))
        elif scan["result"]!=[payload]:
            notes.append([folder.name,name,"no ZBar result, use ZXing on saved preview"])
    issues.extend([[folder.name,problem] for problem in bad])
    return result


def compare(root):
    errors,notes=[],[]
    summary=dict(binary=os.environ["SAVED_AFTER"],document=os.environ["AFTER"],errors=errors,notes=notes,
                 groups={},comparison={},actions=ACTION_NAMES,states=PHASE_NAMES)
    old=os.environ.get("OLD_CARDS")=="1"
    if old:
        summary["binary"]=summary["document"]=os.environ["BEFORE"]
    for look in ("day","night"):
        groups=summary["groups"][look]={}
        for action in (LargeCode.CASES if old else ACTIONS):
            folder=root/(look+"-"+action)
            try:
                groups[action]=inspect(folder,errors,notes)
            except Exception as exc:
                errors.append([folder.name,type(exc).__name__,str(exc)])
            print(look,action,"collected",action in groups,flush=True)
        if all("export" in groups.get(action,{}) for action in ("copyImage","saveImage")):
            saved,copied=[groups[key]["export"] for key in ("saveImage","copyImage")]
            summary["comparison"][look]=dict(sameRaw=saved["rgba"]==copied["rgba"],sameJPEG=saved["sha256"]==copied["sha256"])
    (root/"summary.json").write_text(json.dumps(summary,indent=2))
    print("Release transition",summary["comparison"],"errors",errors,"notes",notes[:10])
    assert not errors


if __name__=="__main__":
    compare(Path(sys.argv[1]))
