#!/usr/bin/env python3
"""Add only controlled inputs and event dispatch in a disposable copy. Original functions and actions must round-trip."""
from pathlib import Path
import difflib, json, os, re, shutil, sys
from ExactOrigin import check, git, sha

PACKAGE={"before":"QrStudioUI","after":"SettingsUI"}
STATES=("nil","empty","unencodable","ready")
LINKS=("https://t.me/telegram","https://t.me/durov","https://t.me/TelegramTips","https://t.me/BotFather")
PLACEHOLDER="https://t.me/contact/aB3dE6gH9jK2mN5pQ8rS1tU4vW7xY0zC"
ARRIVED=LINKS[-1]
TOO_LONG="https://t.me/"+"a"*3000
SIZES={"large":(177,14,"a"*1663),"longlink":(53,2,"https://t.me/"+"longname"*12)}
CONTACT="https://t.me/contact/QrStudio12abc34def56ghi78jkl90Mn"
BOTH=("stock","empty","edges","links","longlink","large","copyImage","copyLink","saveImage","share")
MODES={"before":(*BOTH,"shareReady"),"after":BOTH}
PHASES=("pending","arrived","empty","premium","permanent","renewal","readonly","editable","longname","widename")
MEASURE=PARAMETERS=("x","y","width","height","size","origin","sign","body","signTop","top")
ACTION={"copyImage":"copyImage","copyLink":"copyLink","saveImage":"saveImage","share":"share","shareReady":"share"}
DURATION=5.5
PREPARED=0.45
ATTEMPT=2.15
SAVE=3.65
DOUBLE=("links","longlink","large")

def cases(side,mode):
    if mode in SIZES:
        return [(mode,SIZES[mode][2])]
    if mode=="links":
        return [("link"+str(i),v) for i,v in enumerate(LINKS)]
    if mode=="shareReady":
        return [("ready",ARRIVED)]
    if side=="before" and mode=="share":
        # A first Share can open a modal on the old build. Keep the valid control in a fresh process.
        return [("nil","")]
    return list(zip(STATES,("","",TOO_LONG,ARRIVED)))

EDGE = '''state sampleStart = false from ui.after(7)
state sampleTimer = nil
state sampleMark = nil


on sampleNext(i) {
    if i == 0 {
        contactOnly = true
        contact = nil
        price = nil
        codeRemoveFee = false
        codeExpires = false
        renderLink()
    } else if i == 1 {
        contact = ["url": "@contact@", "expires": app.now() + 1800]
        renderLink()
    } else if i == 2 {
        giftsLoaded = true
        emit("openTab", "gift")
    } else if i == 3 {
        emit("openTab", "emoji")
        emit("pickSymbol", ["text": "❤"], true)
    } else if i == 4 {
        emit("closeSheet")
        contactOnly = false
        contact = nil
        address = "telegram"
        price = 50
        permanent = ["token": "sample", "url": "https://t.me/telegram?free=sample"]
        codeRemoveFee = true
        codeExpires = false
        syncUsernameLine()
        renderLink()
        syncPill()
    } else if i == 5 {
        emit("codeMenuPicked", "renew")
    } else if i == 6 {
        price = nil
        permanent = nil
        codeRemoveFee = false
        codeExpires = false
        editable = false
        ownCard = false
        address = "durov"
        syncUsernameLine()
        renderLink()
        syncPill()
        emit("openTab", "color")
    } else if i == 7 {
        editable = true
        emit("openTab", "color")
    } else if i == 8 || i == 9 {
        emit("closeSheet")
        editable = false
        address = i == 8 ? "some_long_username_1234567890" : "WWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWW"
        syncUsernameLine()
        renderLink()
    }
    sampleMark.cancel()
    sampleMark = after(0.35) {
        let marker = "qr-phase " + str(i) + " " + str(editable ? 1 : 0) + " " + str(sheetOpen ? 1 : 0) + " " + activeTab + " " + (toast?.kind ?? "-")
        if (i == 6 || i == 8 || i == 9) && usernameLine != nil {
            ui.copy(marker + " " + str(screenScale) + " " + @values@)
        } else {
            ui.copy(marker)
        }
    }
    if i < 9 {
        sampleTimer.cancel()
        sampleTimer = after(4) { emit("sampleNext", i + 1) }
    }
}
'''.replace("@contact@", CONTACT).replace("@values@", ' + " " + '.join("str(usernameLine."+key+")" for key in MEASURE))

INPUT = '''state sampleStart = false from ui.after(7)
state sampleTimer = nil
state sampleMark = nil
state sampleAttempt = nil
state sampleSave = nil

on sampleNext(i) {
    contactOnly = true
@contact@
    emit("change", "contact")
    sampleMark.cancel()
    sampleMark = after(@prepared@) {
        let p = activePalette()
        let marker = "qr-source " + str(i) + " " + str(count(shareURL())) + " " + str(count(data.profilePalettes ?? [])) + " " + str(count(data.palettes ?? [])) + " " + p.kind + " " + str(p.id) + " " + cardInk()
@measure@
    }
    sampleAttempt.cancel()
    sampleAttempt = after(@attempt@) {
        ui.copy("qr-action " + str(i))
        emit("sharePicked", "@action@")
    }
@save@
@next@
}
'''
STATES_INPUT='''    if i == 0 {
        contact = nil
    } else if i == 1 {
        contact = ["url": "", "expires": app.now() + 1800]
    } else if i == 2 {
        contact = ["url": "https://t.me/" + join(map(range(3000), n => "a"), ""), "expires": app.now() + 1800]
    } else {
        contact = ["url": "@arrived@", "expires": app.now() + 1800]
    }'''.replace("@arrived@",ARRIVED)
LINKS_INPUT='''    let values = @links@
    contact = ["url": values[i], "expires": app.now() + 1800]
    let profiles = data.profilePalettes ?? []
    let colors = filter(data.palettes ?? [], p => p.id != 0)
    editedArtwork = true
    artworkKind = "color"
    profileColor = nil
    backdrop = nil
    if i > 0 {
        if i <= count(profiles) {
            profileColor = profiles[i - 1].id
        } else if i - count(profiles) <= count(colors) {
            backdrop = colors[i - count(profiles) - 1].id
        }
    }
    applyArtwork(true)'''.replace("@links@",json.dumps(LINKS))
MEASUREMENT='''        let paths = cardCode?.shape ?? []
        let biggest = reduce(paths, 0, (n, p) => max(n, count(p)))
        let bytes = reduce(paths, 0, (n, p) => n + count(p))
        ui.copy(marker + " " + str(codeReady ? 1 : 0) + " " + str(count(cardCode?.rows ?? [])) + " " + str(count(paths)) + " " + str(biggest) + " " + str(bytes))'''
SAVE_STEP='''    sampleSave.cancel()
    sampleSave = after(@save@) { emit("sharePicked", "saveImage") }'''.replace("@save@",str(SAVE))
NEXT_STEP='''    if i < 3 {
        sampleTimer.cancel()
        sampleTimer = after(@duration@) { emit("sampleNext", i + 1) }
    }'''.replace("@duration@",str(DURATION))
EVENT='    .onChange(of: sampleStart) { if newValue { emit("sampleNext", 0) } }\n'
START='on openShareMenu() {\n'
INK='    .onChange(of: cardInk()) {\n'
DEFAULTS={
    "contact":("state contact = nil from account.contactLink(contactOnly, contactRevision)","state contact = nil"),
    "inventory":("state inventory = nil from gifts.inventory(editable ? sharePeer : nil)",'state inventory = ["ready": true, "gifts": []]'),
    "gifts":("state giftsLoaded = false","state giftsLoaded = true"),
    "price":("state price = nil from account.nonContactFee(ownCard)","state price = nil"),
    "premium":("state premium = false from account.isPremium()","state premium = false")
}

def event(side,mode):
    if mode=="edges":
        return EDGE
    content=STATES_INPUT
    if mode=="links":
        content=LINKS_INPUT
    elif mode in SIZES or mode=="shareReady":
        value=cases(side,mode)[0][1]
        expr='join(map(range(1663), n => "a"), "")' if mode=="large" else json.dumps(value)
        content='    contact = ["url": '+expr+', "expires": app.now() + 1800]'
    values={"contact":content,"measure":MEASUREMENT if side=="after" else "        ui.copy(marker)",
            "prepared":str(PREPARED),"attempt":str(ATTEMPT),"action":ACTION.get(mode,"copyImage"),
            "save":SAVE_STEP if mode in DOUBLE else "","next":NEXT_STEP if len(cases(side,mode))==4 else ""}
    text=INPUT
    for field,value in values.items():
        text=text.replace("@"+field+"@",value)
    check("@" not in text and "app.exportCard" not in text and "app.qrMatrix" not in text,"unexpected event substitution")
    return text

def edits(side,mode):
    check(mode in MODES[side],"unknown mode")
    if mode=="stock":
        return []
    names=["inventory","gifts"] if mode in ("empty","edges") else []
    if mode!="empty": names.append("contact")
    if mode=="edges": names.extend(("price","premium"))
    patches=[(a+"\n",b+"\n") for a,b in (DEFAULTS[name] for name in names)]
    if mode!="empty":
        extra=event(side,mode)+"\n"
        check("func " not in extra and re.findall(r"^on (\w+)",extra,re.M)==["sampleNext"],"unexpected production hook")
        listener=EVENT
        if mode in SIZES:
            listener='''    .onChange(of: sampleStart) {
        if newValue {
            ui.copy("qr-begin")
            sampleTimer = after(0.8) { emit("sampleNext", 0) }
        }
    }
'''
        patches.extend(((START,extra+START),(INK,listener+INK)))
    return patches

def verify(original,modified,side,mode):
    value=modified
    for old,new in reversed(edits(side,mode)):
        check(value.count(new)==1,"missing fixture block")
        value=value.replace(new,old)
    check(value==original,"production logic changed")
    for needle in ("app.qrMatrix(","app.setCardLink(","app.exportCard(","await account.exportMessageLink("):
        check(original.count(needle)==modified.count(needle),"production calls changed")
    check(("app.qrMatrix(" in original)==(side=="after"),"unexpected QR generation side")
    if side=="after":
        for needle in ("func traceCode(rows)",'if link != "" && link == codeLink && codeReady {',
                       "next = code.trace(rows, 200)","code.outline(","next = code.drawing(rows, 200, shape)"):
            check(needle in original,"missing production QR rule "+needle)

def prepare(original,side,mode):
    value=original
    for old,new in edits(side,mode):
        check(value.count(old)==1,"unexpected page anchor "+old)
        value=value.replace(old,new)
    verify(original,value,side,mode)
    return value

def page(side):
    package=PACKAGE[side]
    return Path("packages")/package/"Sources"/package/"Loom/qr.studio.loom"

def replay_interval(document,mode,reverse=False):
    # A previous Save Image temporarily darkens the window with "Saved!".
    # The portably compiled reference keeps its original 5.5 s fixture interval.
    # Allow exactly one additional delay between the four copy + save probes.
    if mode!="links":
        return document
    old='sampleTimer = after(5.5) { emit("sampleNext", i + 1) }'
    new='sampleTimer = after(10.5) { emit("sampleNext", i + 1) }'
    if reverse:
        old,new=new,old
    check(document.count(old)==1 and new not in document,"unexpected link fixture interval")
    return document.replace(old,new)

def main():
    side,mode=sys.argv[1:]
    root=Path(os.environ["GITHUB_WORKSPACE"])/{"before":"app","after":"candidate"}[side]
    temp=Path(os.environ["RUNNER_TEMP"])
    path=page(side)
    original=git(root,"show",os.environ[side.upper()]+":"+str(path))
    check((root/path).read_bytes()==original,"checkout was modified")
    reference=prepare(original.decode(),side,mode)
    value=replay_interval(reference,mode).encode()
    label=side+"-"+mode
    report=temp/"proof/summary"
    delta="".join(difflib.unified_diff(original.decode().splitlines(True),value.decode().splitlines(True),str(path),"fixture/"+label))
    if mode!="stock":
        directory=temp/("fixture-"+label)
        shutil.copytree((root/path).parent,directory)
        (directory/path.name).write_bytes(value)
        restored=replay_interval((directory/path.name).read_text(),mode,reverse=True)
        check(restored==reference,"unexpected change outside the link interval")
        verify(original.decode(),restored,side,mode)
        (report/(label+".patch")).write_text(delta)
    check((root/path).read_bytes()==original,"source mutation")
    (report/(label+".json")).write_text(json.dumps(dict(source=sha(original),reference=sha(reference.encode()),fixture=sha(value),roundTrip=True,changes=len(edits(side,mode)),production=mode=="stock"),indent=2))
    print(label,sha(original),sha(value))

if __name__=="__main__":
    main()
