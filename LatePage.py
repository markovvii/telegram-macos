#!/usr/bin/env python3
"""A gated, synthetic input for the real QR sheet. No change to export, rendering, or permissions handlers."""
import os,subprocess as sp,sys
from pathlib import Path
import ProofPage as page

MODES=("empty","edges")
PHASES=page.EDGE_SHOTS
PARAMETERS=page.MEASURE
MEASURE=' + " " + '.join("str(usernameLine."+key+")" for key in PARAMETERS)
SIGNAL='''    sampleMark.cancel()
    sampleMark = after(0.35) {
        let marker = "qr-phase " + str(i) + " " + str(editable ? 1 : 0) + " " + str(sheetOpen ? 1 : 0) + " " + activeTab + " " + (toast?.kind ?? "-")
        if (i == 6 || i == 8 || i == 9) && usernameLine != nil {
            ui.copy(marker + " " + str(screenScale) + " " + @values@)
        } else {
            ui.copy(marker)
        }
    }
'''.replace("@values@",MEASURE)


def prepare(original,mode):
    assert mode in MODES
    active=page.prepare(original,mode)
    if mode=="edges":
        target=page.EDGE
        a=target.index("    if (i == 6 || i == 8 || i == 9)")
        b=target.index("    if i < 9 {",a)
        revised=target[:a]+SIGNAL+target[b:]
        revised=page.swap(revised,"state sampleTimer = nil","state sampleTimer = nil\nstate sampleMark = nil")
        active=page.swap(active,target,revised)
        assert active.count("qr-phase ")==1 and "qr-frame " not in active
    for func in ("func renderLink()","func cardInk()","func shareURL()","on openTab(kind)","on pickSymbol(item, requiresPremium)","on sharePicked(action)","on showToast(kind)"):
        assert active.split(func)[1].split("\n}")[0]==original.split(func)[1].split("\n}")[0]
    return active


if __name__=="__main__":
    root,package,mode=sys.argv[1:]
    root=Path(root).resolve()
    assert root.parent==Path(os.environ["GITHUB_WORKSPACE"]).resolve() and root.name in ("app","candidate")
    state=os.environ["BEFORE" if root.name=="app" else "AFTER"]
    assert sp.check_output(["git","rev-parse","HEAD"],cwd=root).decode().strip()==state
    file=page.page(package)
    original=sp.check_output(["git","show","HEAD:"+str(file)],cwd=root).decode()
    (root/file).write_text(prepare(original,mode))
    print("Selected",state,package,mode)
