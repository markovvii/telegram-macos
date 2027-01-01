#!/usr/bin/env python3
"""Exercise the actual QR page with late contact input. Leave the rendering and action handlers byte-for-byte unchanged."""
from pathlib import Path
import hashlib, os, subprocess as sp, sys
import LargeCode

PAGE = Path("packages/SettingsUI/Sources/SettingsUI/Loom/qr.studio.loom")
ACTIONS = ("share","saveImage","copyImage","copyLink",*LargeCode.CASES)
ACTION_NAMES = dict(share="Share",saveImage="Save Image",copyImage="Copy Image",copyLink="Copy Link",large="Copy Image · 177 × 177",longlink="Copy Image · 53 × 53")
PHASE_NAMES = dict(nil="No contact",empty="Empty contact URL",unencodable="3013 bytes, no QR matrix",ready="Valid contact URL")
STATES = ("nil","empty","unencodable","ready")
PLACEHOLDER = "https://t.me/contact/aB3dE6gH9jK2mN5pQ8rS1tU4vW7xY0zC"
ARRIVED = "https://t.me/BotFather"
SOURCE = "state contact = nil from account.contactLink(contactOnly, contactRevision)"
ANCHOR = "on openShareMenu() {\n"
EVENTS = '''state samplePosition = 0
state sampleMeasure = nil
state sampleAttempt = nil

on sampleLinkPicked(link) {
    let i = samplePosition
    samplePosition += 1
    contactOnly = true
    if i == 0 {
        contact = nil
    } else if i == 1 {
        contact = ["url": "", "expires": app.now() + 1800]
    } else if i == 2 {
        contact = ["url": "https://t.me/" + join(map(range(3000), n => "a"), ""), "expires": app.now() + 1800]
    } else {
        contact = ["url": link, "expires": app.now() + 1800]
    }
    emit("change", "contact")
    sampleMeasure.cancel()
    sampleMeasure = after(0.5) {
        ui.copy("qr-source " + str(i) + " " + str(codeReady ? 1 : 0) + " " + str(count(cardCode?.rows ?? [])) + " " + str(shareURL() == "" ? 0 : 1))
    }
    sampleAttempt.cancel()
    sampleAttempt = after(1.55) {
        emit("sharePicked", "@action@")
    }
}

'''


def prepare(text,action):
    assert action in ("stock",*ACTIONS)
    assert 'let matrix = link == "" ? nil : app.qrMatrix(link)' in text
    assert 'func traceCode(rows)' in text and 'traceCode(rows)' in text and 'codeReady = false' in text
    assert 'code.outline(' in text and 'code.drawing(rows, 200, shape)' in text
    assert 'if size <= step {' in text and 'next = code.trace(rows, 200)' in text
    assert 'for i in range(ceil(size / step)) {' in text and 'shape += [path]' in text
    assert 'if link != "" && link == codeLink && codeReady {' in text
    if action=="stock":
        return text
    assert text.count(SOURCE)==text.count(ANCHOR)==1
    events=LargeCode.fixture(action) if action in LargeCode.CASES else EVENTS.replace("@action@",action)
    out=text.replace(SOURCE,"state contact = nil").replace(ANCHOR,events+ANCHOR)
    restored=out.replace(events,"").replace("state contact = nil\n",SOURCE+"\n")
    assert restored==text
    assert out.count("app.qrMatrix(")==text.count("app.qrMatrix(")==1
    assert out.count("app.exportCard(")==text.count("app.exportCard(")==1
    return out


if __name__=="__main__":
    root=Path(sys.argv[1]).resolve()
    assert root==Path(os.environ["GITHUB_WORKSPACE"]).resolve()/"candidate"
    assert sp.check_output(["git","rev-parse","HEAD"],cwd=root).decode().strip()==os.environ["AFTER"]
    original=sp.check_output(["git","show","HEAD:"+str(PAGE)],cwd=root)
    out=prepare(original.decode(),sys.argv[2]).encode()
    (root/PAGE).write_bytes(out)
    print(sys.argv[2],"document",hashlib.sha256(original).hexdigest(),"input",hashlib.sha256(out).hexdigest())
