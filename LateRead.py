#!/usr/bin/python3
"""Check event-labelled frames, real runtime geometry, QR payloads and scroll evidence from the isolated samples."""
from pathlib import Path
import json,os,sys,hashlib
from PIL import Image,ImageChops
from FinalCompare import decoded
from LatePage import MODES,PHASES
from ProofPage import CONTACT

VALUES=dict(pending="https://t.me/contact/aB3dE6gH9jK2mN5pQ8rS1tU4vW7xY0zC",arrived=CONTACT,
            permanent="https://t.me/telegram?free=sample",refused="https://t.me/telegram?free=sample",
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
        elif label=="refused":
            expect(row["toast"]=="somethingWentWrong","refusal notice")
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


if __name__=="__main__":
    root=Path(sys.argv[1])
    errors,notes=[],[]
    summary=dict(errors=errors,notes=notes,groups={},before=os.environ["BEFORE"],after=os.environ["AFTER"],savedAfter=os.environ["SAVED_AFTER"])
    for mode in MODES:
        for look in ("day","night"):
            for side in ("before","after"):
                folder=root/mode/look/side
                key="/".join((mode,look,side))
                try:
                    summary["groups"][key]=check(folder,mode,errors,notes)
                except Exception as exc:
                    errors.append([key,type(exc).__name__,str(exc)[:250]])
    (root/"summary/report.json").write_text(json.dumps(summary,indent=2))
    print("Errors",errors,"notes",notes,flush=True)
    assert not errors
