"""Check the real settings window with UIA and compare the client's offline shot path."""
import os, json, shutil, subprocess as sp, tempfile, time, sys, zipfile
from pathlib import Path
import VerifyZip as check
assert os.environ["RUNNER_ENVIRONMENT"]=="github-hosted" and os.environ["GITHUB_REPOSITORY"]=="markovvii/telegram-macos"
assert sys.platform=="win32" and os.environ["RUNNER_OS"]=="Windows"
temp=Path(os.environ["RUNNER_TEMP"]).resolve()
source=temp/"native"
out=temp/"readiness"
out.mkdir()
original=check.validate_inputs(source)
assert original[0].startswith("9863f2b5c3c980ffb98717c6343f6c48c4d7550e6187b061740551e56b56f5c2 ")
raw=source/(check.NAME+".zip")
files=check.catalog(raw)
system=Path(os.environ["SystemRoot"])
restricted={k:v for k,v in os.environ.items() if k.upper() in {"USERPROFILE","APPDATA","LOCALAPPDATA","HOMEPATH","HOMEDRIVE","SYSTEMDRIVE","PROGRAMFILES","WINDIR","SYSTEMROOT","PROGRAMDATA","TEMP","TMP","OS","NUMBER_OF_PROCESSORS","COMSPEC","USERNAME","USERDOMAIN","COMPUTERNAME","PUBLIC","PROCESSOR_ARCHITECTURE","PROCESSOR_IDENTIFIER","ALLUSERSPROFILE","COMMONPROGRAMFILES"}}
restricted["PATH"]=str(system/"System32")+";"+str(system)
target_ids={"liteMode","spellWhileTyping","video","gif","chat_open_info","edit_message","toggle_camera","data","shortcuts","settings.general","emojiReplacements","callsTab","sending","contactsTab"}
target_words={"Power Saving Mode","Check Spelling While Typing","General Settings","Shortcuts","Toggle Camera","Edit Last Message","Open Info","GIFs","Videos","Show Calls Tab","Autoplay Videos","Keyboard Shortcuts"}
def read_frame(exe,mode,folder,name,wait,more=()):
    shot=folder.parent/(name+".png")
    tree=folder.parent/(name+".json")
    args=[str(exe),"--root",str(folder),"--day","--wait",str(wait),"--open","settings."+mode,*more,"--shot",str(shot),"--tree",str(tree)]
    start=time.monotonic()
    p=sp.run(args,env=restricted,cwd=exe.parent,capture_output=True,timeout=140)
    result={"exit":p.returncode,"seconds":round(time.monotonic()-start,2)}
    if p.returncode==0 and tree.exists() and shot.exists():
        nodes=json.loads(tree.read_text(encoding="utf-8-sig"))
        result.update(nodes=len(nodes), ids=sorted(set(n.get("id") for n in nodes)&target_ids), words=sorted(set(n.get("text") for n in nodes)&target_words))
        if result["words"] or result["ids"]:
            shutil.copyfile(shot,out/shot.name)
    return result
def normal_pixels(exe,mode,folder):
    # Inspect only the client area of this test process on a disposable Windows VM.
    # No keyboard or pointer input. Save only an aggregate histogram of the body.
    import ctypes as c
    from ctypes import wintypes as w
    from collections import Counter
    u=c.WinDLL("user32",use_last_error=True)
    g=c.WinDLL("gdi32",use_last_error=True)
    def proc(lib,name,result,*args):
        f=getattr(lib,name)
        f.argtypes=list(args)
        f.restype=result
        return f
    proc(u,"SetProcessDPIAware",w.BOOL)()
    H=w.HANDLE
    pidOf=proc(u,"GetWindowThreadProcessId",H,H,c.POINTER(w.DWORD))
    front=proc(u,"GetForegroundWindow",H)
    visible=proc(u,"IsWindowVisible",w.BOOL,H)
    size=proc(u,"GetClientRect",w.BOOL,H,c.POINTER(w.RECT))
    dc=proc(u,"GetDC",H,H)
    release=proc(u,"ReleaseDC",c.c_int,H,H)
    pixel=proc(g,"GetPixel",w.DWORD,H,c.c_int,c.c_int)
    p=sp.Popen([str(exe),"--root",str(folder),"--open","settings."+mode,"--day"],env=restricted,cwd=exe.parent,stdin=sp.DEVNULL,stderr=sp.DEVNULL,stdout=sp.DEVNULL)
    def owned(window):
        if not window or not visible(window):return False
        pid=w.DWORD()
        pidOf(window,c.byref(pid))
        return pid.value==p.pid and p.poll() is None
    samples=[]
    try:
        until=time.monotonic()+26
        while not owned(front()) and time.monotonic()<until:
            if p.poll() is not None: return dict(exit=p.returncode)
            time.sleep(.25)
        initial=front()
        if not owned(initial): return dict(noForeground=True)
        start=time.monotonic()
        for mark in (2,7):
            time.sleep(max(0,mark-(time.monotonic()-start)))
            h=front()
            if h!=initial or not owned(h):break
            rect=w.RECT()
            if not size(h,c.byref(rect)) or rect.right<200 or rect.bottom<200: break
            context=dc(h)
            if not context: break
            try:
                counts=Counter(pixel(context,x,y) for y in range(rect.bottom//5,rect.bottom-12,9)
                    for x in range(rect.right//4,rect.right*3//4,7))
            finally:
                release(h,context)
            if not owned(h) or front()!=initial:break
            missing=counts.pop(0xffffffff,0)
            n=sum(counts.values())
            samples.append(dict(mark=mark,width=rect.right,height=rect.bottom,distinct=len(counts),count=n,invalid=missing,
                                white=counts[0xffffff],gray=counts[0xf3efef],dominant=max(counts.values(),default=0)))
        return samples
    finally:
        if p.poll() is None:
            if 'initial' in locals() and owned(initial):
                proc(u,"PostMessageW",w.BOOL,H,w.UINT,w.WPARAM,w.LPARAM)(initial,16,0,0)
            try:p.wait(timeout=6)
            except sp.TimeoutExpired:p.terminate();p.wait(timeout=10)
run={}
def record(key,r):
    run[key]=r
    (out/"report.json").write_text(json.dumps(run,indent=2),encoding="ascii")
    print(key,r,flush=True)
with tempfile.TemporaryDirectory(dir=temp,prefix="Windows test ") as wd:
    cwd=Path(wd)
    with zipfile.ZipFile(raw) as z: z.extractall(cwd)
    app=cwd/check.NAME
    exe=app/"Telegram.exe"
    assert all(check.digest(app/f)==expected for f,expected in files.items())
    record("client",check.digest(exe))
    for mode in ("general","shortcuts","litemode"):
        record("window-"+mode,normal_pixels(exe,mode,cwd/("interactive-"+mode)))
    for label, args in [("single",[]),("secondWait",["--wait","1"]),("zeroWait",["--wait","0.1"]),("longWait",["--wait","12"]),("escape",["--key","escape","--wait","1"])]:
        record(label,read_frame(exe,"general",cwd/("capture-"+label),label,3,args))
    record("key",read_frame(exe,"shortcuts",cwd/"capture-keys","key",3))
assert all("chat_open_info" in run[k]["ids"] for k in ("key",))
assert all({"Power Saving Mode","Check Spelling While Typing"}.issubset(run[k].get("words",[])) for k in ("single","secondWait","escape"))
