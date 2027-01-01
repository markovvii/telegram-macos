#!/usr/bin/env python3
"""Generate isolated sample inputs in a disposable runner checkout. Use the original release app for every run."""
import json, os, subprocess as sp, sys
from pathlib import Path
from FinalFixture import CONTACT, LINKS, EVENT

MODES = ("empty","edges","waves")
EDGE_SHOTS = ("pending","arrived","empty","premium","permanent","refused","readonly","editable","longname","widename")
MEASURE = ("x","y","width","height","size","origin","sign","body","signTop","top")
TOASTS = ("premiumEmoji","codeExpiresInMinute","codeFree","codePermanent","codeReset","feeRestored","linkCopied","imageCopied","somethingWentWrong")
CONTACT_SOURCE = "state contact = nil from account.contactLink(contactOnly, contactRevision)"
INVENTORY_SOURCE = "state inventory = nil from gifts.inventory(editable ? sharePeer : nil)"
PRICE_SOURCE = "state price = nil from account.nonContactFee(ownCard)"
ISSUE = "    let result = await account.exportMessageLink(timer, revoke)"
OPEN = '''on openShareMenu() {
    ui.menu("sharePicked", shareMenuItems())
}
'''
EDGE = '''state sampleStart = false from ui.after(7)
state sampleTimer = nil
state sampleRefusal = nil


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
    if (i == 6 || i == 8 || i == 9) && usernameLine != nil {
        ui.copy("qr-frame " + str(i) + " " + str(screenScale) + " " + @values@)
    }
    if i < 9 {
        sampleTimer.cancel()
        sampleTimer = after(4) { emit("sampleNext", i + 1) }
    }
}
'''.replace("@contact@", CONTACT).replace("@values@", ' + " " + '.join("str(usernameLine."+key+")" for key in MEASURE))
MESSAGES = '''state sampleTimer = nil

on openShareMenu() {
    emit("sampleToast", 0)
}

on sampleToast(i) {
    let kinds = @toasts@
    if i < 9 {
        emit("showToast", kinds[i])
        sampleTimer.cancel()
        sampleTimer = after(3.2) { emit("sampleToast", i + 1) }
    }
}
'''.replace("@toasts@",json.dumps(TOASTS))


def swap(text, old, new):
    assert text.count(old)==1,(old,text.count(old))
    return text.replace(old,new)


def prepare(original,mode):
    assert mode in MODES
    text = original
    if mode in ("empty","edges"):
        text = swap(text, INVENTORY_SOURCE, 'state inventory = ["ready": true, "gifts": []]')
        text = swap(text, 'state giftsLoaded = false','state giftsLoaded = true')
    if mode in ("edges","waves"):
        text = swap(text,CONTACT_SOURCE,"state contact = nil")
    if mode=="edges":
        text = swap(text, PRICE_SOURCE, "state price = nil")
        text = swap(text, 'state premium = false from account.isPremium()','state premium = false')
        text = swap(text, ISSUE, "    let result = sampleRefusal")
        text = swap(text, OPEN, EDGE+"\n"+OPEN)
        ink = "    .onChange(of: cardInk()) {"
        text = swap(text, ink, '    .onChange(of: sampleStart) { if newValue { emit("sampleNext", 0) } }\n'+ink)
    if mode=="paid":
        text = swap(text,PRICE_SOURCE,"state price = 50")
        text = swap(text, ISSUE, '    let result = ["token": "sample" + str(generation), "url": "https://t.me/telegram", "expires": timer ? app.now() + 60 : nil, "remaining": timer ? 60 : nil]')
    if mode=="waves":
        event = EVENT.replace("@LINK@", "link").replace("applyArtwork(false)", "applyArtwork(true)")
        text = swap(text, OPEN, event+OPEN)
    if mode=="messages":
        text = swap(text,OPEN,MESSAGES)
    return text


def page(package):
    return Path("packages")/package/"Sources"/package/"Loom/qr.studio.loom"


if __name__=="__main__":
    root,package,mode = sys.argv[1:]
    root = Path(root).resolve()
    assert root.parent == Path(os.environ["GITHUB_WORKSPACE"]).resolve() and root.name in ("app","candidate")
    file = page(package)
    original = sp.check_output(["git","show","HEAD:"+str(file)],cwd=root).decode()
    (root/file).write_text(prepare(original,mode))
    print("Page input",package,mode)
