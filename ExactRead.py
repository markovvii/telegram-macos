#!/usr/bin/python3
"""Check event-labelled frames, real runtime geometry, QR payloads and scroll evidence from the isolated samples."""
from pathlib import Path
import json,os,sys,hashlib
from PIL import Image,ImageChops
import ExactPage as source
from ExactPage import CONTACT,PHASES
import subprocess,collections,math,io,functools,qrcode
def decoded(path):
    p = subprocess.run(["zbarimg", "--quiet", "--raw", "-Sdisable", "-Sqrcode.enable", str(path)], capture_output=True, text=True)
    return dict(result=p.stdout.splitlines(), status=p.returncode, error=p.stderr[-240:] if p.returncode else "")


def ink(image, x, y, radius):
    code = image.crop((x - radius, y - radius, x + radius, y + radius))
    colors = collections.Counter(c for c in code.getdata() if min(c) < 190)
    assert colors, "no dark pixels in code"
    value, pixels = colors.most_common(1)[0]
    return dict(rgb="#%02x%02x%02x" % value, count=pixels)

@functools.lru_cache(maxsize=10)
def references(payload):
    code=qrcode.QRCode(version=None,error_correction=qrcode.constants.ERROR_CORRECT_Q,border=0)
    code.add_data(payload,optimize=0)
    code.best_fit()
    masks=[]
    for mask in range(8):
        code.makeImpl(False,mask)
        masks.append(tuple(tuple(row) for row in code.get_matrix()))
    return masks


def verify(data,payload,expected_size=None):
    candidates=references(payload)
    n=len(candidates[0])
    if expected_size is not None:
        assert n==expected_size
    with Image.open(io.BytesIO(data)) as photo:
        assert photo.size==(1080,1920)
        rgb=photo.convert("RGB")
    pixels=rgb.load()
    # qr-placement::Rect::fitted, QrStudioCardInk 200pt centred in a 300pt card at y=50.
    scale=3*min(1.0,360*.74/300,640*.62/319)
    side=200*scale
    center=(n-1)/2.
    band=max(1,2401//n)
    readings=[]
    for height in (300,319):
        y0=960-(height/2-50)*scale
        x0=540-side/2
        samples=[]
        per_band=[0]*math.ceil(n/band)
        for y in range(n):
            for x in range(n):
                eye=(x<7 and y<7) or (x>=n-7 and y<7) or (x<7 and y>=n-7)
                if eye or math.hypot(x-center,y-center)<n*.135+.5:
                    continue
                rx=int(x0+(x+.5)*side/n)
                ry=int(y0+(y+.5)*side/n)
                samples.append((x,y,min(pixels[rx,ry])<165))
                per_band[y//band]+=1
        for mask,rows in enumerate(candidates):
            bad=[(x,y) for x,y,black in samples if rows[y][x]!=black]
            misses=[0]*len(per_band)
            for x,y in bad:
                misses[y//band]+=1
            readings.append(dict(cardHeight=height,mask=mask,samples=len(samples),mismatches=len(bad),
                                 cellsByBand=per_band,errorsByBand=misses,examples=bad[:12]))
    readings.sort(key=lambda r:r["mismatches"])
    result=readings[0]
    result.update(digest=hashlib.sha256(data).hexdigest(),modules=n,otherFitErrors=readings[1]["mismatches"])
    return result




VALUES=dict(pending="https://t.me/contact/aB3dE6gH9jK2mN5pQ8rS1tU4vW7xY0zC",arrived=CONTACT,
            permanent="https://t.me/telegram?free=sample",
            readonly="https://t.me/durov",longname="https://t.me/some_long_username_1234567890",widename="https://t.me/"+"W"*32)


def check(folder,mode,errors,notes):
    record=json.loads((folder/"result.json").read_text())
    key="/".join(folder.parts[-3:])
    def expect(cond,message):
        if not cond:
            errors.append([key,message])
    expect(not record.get("error") and not record.get("errors"),[record.get("error"),record.get("errors")])
    expect([r["name"] for r in record["actions"] if r["accepted"]]==(["QR Code","Gift"] if mode=="empty" else ["QR Code"]),"accessible activation")
    if mode=="empty":
        scroll=record["scroll"]
        frame=scroll.get("after")
        report=dict(scroll=scroll,before=record["buttonBefore"].get("frame"),after=frame)
        expect(frame is not None,"Browse Gifts remained clipped")
        if frame:
            x,y,w,h=frame
            with Image.open(folder/"live-scrolled.png") as screen:
                assert screen.size==(1000,640)
                crop=screen.convert("RGB").crop((x+14,y+3,x+w-14,y+h-3))
                bright=sum(min(px)>222 for px in crop.getdata())
                dominant=max(crop.getcolors(crop.width*crop.height))
                report.update(whitePixels=bright,background=dominant,windowSize=screen.size,gap=600-y-h)
                expect(h>=38 and h<=42 and y+h<=600 and bright>16,["button size or text",frame,bright])
        return report
    report=dict(phases={},read={})
    markers=record["markers"]
    expect(list(markers)==list(PHASES),"phase order")
    for i,label in enumerate(PHASES):
        row=markers[label]
        expect(row["phase"]==i,label+" marker")
        visible=[n["name"] for n in row["nodes"] if n.get("frame") and n.get("verbs")]
        info={k:v for k,v in row.items() if k!="nodes"}
        info["visibleControls"]=visible
        report["phases"][label]=info
        if label=="readonly":
            expect(not row["editable"] and not row["sheet"] and "Gift" not in visible,"read-only controls")
        elif label=="editable":
            expect(row["editable"] and row["sheet"] and "Gift" in visible,"editable controls")
        elif label=="premium":
            expect(row["toast"]=="premiumEmoji","premium notice")
        elif label=="renewal":
            info["refusalVisible"]=row["toast"]=="somethingWentWrong"
            if not info["refusalVisible"]:
                notes.append([key,label,"offline renewal did not produce a refusal"])
        if label in ("longname","widename","readonly"):
            name=row.get("username",{})
            expect(name.get("width")==260 and 12<=name.get("size",0)<=24 and name.get("height",0)>0,[label,name])
        if label in VALUES:
            picture=folder/(label+".png")
            found=decoded(picture)["result"]
            report["read"][label]=dict(actual=found,expected=VALUES[label],sha=hashlib.sha256(picture.read_bytes()).hexdigest())
            if not found: notes.append([key,label,"independent scan needed"])
            else: expect(found==[VALUES[label]],[label,"wrong code",found])
    return report



def digest(value):
    return hashlib.sha256(value).hexdigest()

def inspect_image(path,payload,mode,preview,expect,notes):
    data=path.read_bytes()
    with Image.open(io.BytesIO(data)) as original:
        image=original.convert("RGB")
        expected="JPEG" if path.suffix==".jpg" else "PNG"
        expect(original.format==expected and image.size==((1000,860) if preview else (1080,1920)),[path.name,original.format,image.size])
    found=decoded(path)["result"]
    fact=dict(sha256=digest(data),rgb=digest(image.tobytes()),size=image.size,
              read=found==[payload],lengths=[len(s) for s in found])
    if not found and preview:
        if mode not in source.SIZES:
            notes.append([str(path.relative_to(path.parents[3])),"ZBar preview missing"])
    elif payload is not None:
        expect(found==[payload],[path.name,"wrong payload",fact["lengths"]])
    if mode in source.SIZES and not preview:
        result=fact["matrix"]=verify(data,payload,source.SIZES[mode][0])
        expect(result["mismatches"]==0 and result["otherFitErrors"]>0,[path.name,"module errors",result])
    if mode=="links" and path.suffix==".png":
        fact["ink"]=ink(image,500,400,99) if preview else ink(image,540,960,265)
    return fact

def found_modal(node_a,node_b):
    before={(r["role"],r["name"]) for r in node_a if r.get("frame")}
    after={(r["role"],r["name"]) for r in node_b if r.get("frame")}
    additions=sorted(after-before)
    evidence=[name for role,name in additions if role in ("entry","text","search box","text field") or
              any(term in name.casefold() for term in ("search","send","saved messages","share to","recipient","forward","select chat"))]
    return dict(modal=bool(evidence),added=additions,matched=evidence,
                qr=any(k=="QR Code" for r,k in after),same=before==after)

def assess(folder,side,mode,errors,notes):
    if mode in ("empty","edges"):
        return check(folder,mode,errors,notes)
    report=json.loads((folder/"result.json").read_text())
    key="/".join(folder.parts[-3:])
    def expect(ok,text):
        if not ok:
            errors.append([key,text])
    expect(report["mode"]==mode and report["side"]==side and report["night"]==(folder.parent.name=="night"),"unexpected side, mode, or theme")
    expect(not report.get("error") and not report.get("errors") and not report.get("pickerError"),[report.get("error"),report.get("errors"),report.get("pickerError")])
    expect([r["name"] for r in report["actions"] if r["accepted"]]==["QR Code"],"unexpected actions")
    if mode=="stock":
        names={r["name"] for r in report["stock"] if r["frame"]}
        expect({"QR Code","Gift","Emoji","Share","Color"}<=names,"missing stock controls")
        shot=folder/"stock.png"
        return dict(stock=True,sha256=digest(shot.read_bytes()),placeholder=decoded(shot)["result"]==[source.PLACEHOLDER],controls=sorted(names))
    stages=report["stages"]
    plan=source.cases(side,mode)
    expect([s["label"] for s in stages]==[x[0] for x in plan],"missing phase")
    summary={"rows":{}}
    if mode in source.SIZES:
        trace=report.get("response",{})
        summary["response"]=trace
        expect(trace.get("box")==[400,300,200,200],"missing fixed preview area")
        if trace.get("firstVisibleMs") is None:
            notes.append([key,"initial transition outside sampling interval"])
    for i,((label,payload),stage) in enumerate(zip(plan,stages)):
        marker=stage["marker"]
        action=stage["action"]
        early=label in ("nil","empty","unencodable")
        pressed=stage["clipboard"]
        row=summary["rows"][label]=dict(marker=marker,action=action,clipboard=pressed,memoryKiB=stage["memoryKiB"],images={})
        if "observedMs" in stage: row["observationMs"]=stage["observedMs"]
        if stage.get("save"): row["save"]=stage["save"]
        expect(marker["index"]==i and marker["length"]==len(payload),[label,"unexpected input length",marker])
        expect(action==source.ACTION.get(mode,"copyImage"),[label,"wrong action"])
        if side=="after":
            expect(marker["ready"]==int(label!="unencodable") and marker["modules"]>=21,[label,"ready",marker])
            if mode in source.SIZES:
                rows,parts,_=source.SIZES[mode]
                expect(marker["modules"]==rows and marker["parts"]==parts and 0<marker["longest"]<=65536 and marker["longest"]<marker["total"]<1048576,[label,"invalid matrix",marker])
        preview=(source.PLACEHOLDER if early else payload)
        if side=="before" and label=="unencodable": preview=None
        row["preview"]=inspect_image(folder/(label+".png"),preview,mode,True,expect,notes)
        expect(pressed!="unexpected",[label,"missing action confirmation"])
        if side=="after" and early and action!="copyLink":
            expect(pressed=="action",[label,"early clipboard replacement",pressed])
        if action=="copyImage" and stage.get("copied"):
            expect(pressed=="image",[label,"copied image disappeared"])
        if action=="copyLink":
            expect(pressed==("action" if not payload else label),[label,"Copy Link",pressed])
        if action=="share":
            modal=row["dialog"]=found_modal(stage["initialNodes"],stage["afterNodes"])
            if not early:
                expect(modal["modal"],[label,"no recipient chooser",modal])
            elif side=="after":
                expect(modal["qr"] and not modal["modal"] and modal["same"],[label,"unexpected early modal",modal])
        for kind,suffix,wanted in (("png","-copy.png",action=="copyImage"),("jpeg","-saved.jpg",action=="saveImage" or mode in source.DOUBLE)):
            path=folder/(label+suffix)
            expect(path.is_file()==bool(stage.get("copied" if kind=="png" else "save")),[label,"no "+kind+" delivery evidence"])
            if side=="after" or not early:
                expect(path.is_file()==(wanted and not early),[label,"unexpected "+kind+" delivery state"])
            if path.is_file():
                proof=row["images"][kind]=inspect_image(path,payload if not early else None,mode,False,expect,notes)
                if early:
                    proof["placeholder"]=decoded(path)["result"]==[source.PLACEHOLDER]
                if mode=="links" and kind=="png":
                    inks=(row["preview"]["ink"]["rgb"],proof["ink"]["rgb"],marker["ink"][:7])
                    expect(len(set(inks))==1,[label,"ink disagreement",inks])
        if mode=="links":
            profiles,palettes=marker["profiles"],marker["palettes"]
            if 0<i<=profiles: expect(marker["kind"]=="c",[label,"profile missing"])
            if not profiles and i==0: notes.append([key,"no native profile colors, report actual backdrop colors only"])
    return summary

def compare(groups,modes,errors,notes):
    pairs={}
    for mode in modes:
        for look in ("day","night"):
            name=mode+"/"+look
            a,b=(groups.get(name+"/"+s,{}) for s in ("before","after"))
            for label,row in a.get("rows",{}).items():
                other=b.get("rows",{}).get(label)
                if not other or label in ("nil","empty","unencodable"): continue
                for kind,old in row["images"].items():
                    new=other["images"].get(kind)
                    key=name+"/"+label+"/"+kind
                    if not new:
                        errors.append([key,"missing comparison"])
                        continue
                    pr=pairs[key]=dict(bytesEqual=old["sha256"]==new["sha256"],rgbEqual=old["rgb"]==new["rgb"],oldMs=row.get("observationMs"),newMs=other.get("observationMs"))
                    if not pr["rgbEqual"]: errors.append([key,"rendered output changed"])
                    elif not pr["bytesEqual"]: notes.append([key,"identical pixels with different encoding"])
    return pairs

def previews(root,modes):
    results={}
    for mode in source.SIZES.keys() & set(modes):
        for theme in ("day","night"):
            folder=root/mode/theme
            locations=[folder/side/(mode+".png") for side in ("before","after")]
            if not all(p.is_file() for p in locations): continue
            fields=[]
            for path in locations:
                with Image.open(path) as frame:
                    fields.append(frame.convert("RGB").crop((400,300,600,500)))
            delta=ImageChops.difference(*fields)
            pixels=delta.load()
            changed=[(x,y) for y in range(200) for x in range(200) if any(pixels[x,y])]
            outside=sum(math.hypot(x-99.5,y-99.5)>30 for x,y in changed)
            results[mode+"/"+theme]=dict(left=400,top=300,width=200,height=200,changed=len(changed),
                                       changedOutsideCentralRadius30=outside,bounds=delta.getbbox())
    return results

def main():
    root=Path(sys.argv[1])
    modes=sys.argv[2:]
    errors,notes=[],[]
    summary=dict(errors=errors,notes=notes,groups={},before=os.environ["BEFORE"],after=os.environ["AFTER"],
                 timeBasis="Clipboard command marker observed to first complete Xvfb PNG. Includes polling and transfer. Not renderer CPU time.")
    for mode in modes:
        for look in ("day","night"):
            for side in ("before","after"):
                if mode not in source.MODES[side]: continue
                folder=root/mode/look/side
                key="/".join((mode,look,side))
                try:
                    summary["groups"][key]=assess(folder,side,mode,errors,notes)
                except Exception as exc:
                    errors.append([key,type(exc).__name__,str(exc)[:250]])
    summary["previewComparison"]=previews(root,modes)
    summary["pairs"]=compare(summary["groups"],modes,errors,notes)
    (root/"summary/report.json").write_text(json.dumps(summary,indent=2))
    print("groups",len(summary["groups"]),"pairs",len(summary["pairs"]),"errors",errors[:20],"notes",notes[:10],flush=True)
    if errors: raise SystemExit(1)

if __name__=="__main__":
    main()
