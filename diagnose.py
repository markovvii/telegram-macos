from pathlib import Path
import os,json,sys,subprocess as sp
import packages as p
from resilient import FLAGS,run
root=Path(__file__).resolve().parent
path=p.APP/"packages/SettingsUI/Tests/SettingsUIAccountResetTests/QrStudio/QrStudioCardPictureTests.swift"
def git(*a):
    return sp.check_output(["git",*a],cwd=p.APP,text=True).strip()
if sys.argv[1]=="setup":
    assert git("hash-object",str(path))=="432c2355d8c517461e682954648938e9bc313e48"
    old=path.read_text()
    test=(root/"read.swift").read_text()
    assert old.rstrip().endswith("}")
    path.write_text(old.rstrip()[:-1]+test+"}\n")
    assert git("diff","--name-only","--","packages/SettingsUI")==str(path.relative_to(p.APP))
elif sys.argv[1]=="inspect":
    env=p.environment('SettingsUI')
    code,lines=run(env,"limits",["--filter","QrStudioCardPictureTests/testReadOneCode$"])
    for line in lines:
        if line.startswith("BOUND "): print(line[:200])
    assert code==0 and len([t for t in lines if t.startswith("BOUND phase")])>=24

