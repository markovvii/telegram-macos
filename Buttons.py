"""Drive only the child process launched by this check on a new Windows CI runner."""
import ctypes as ct
from ctypes import wintypes as wt
import os, subprocess as sp, sys, tempfile, time, uuid, hashlib
from pathlib import Path

assert sys.platform=="win32" and os.environ.get("GITHUB_ACTIONS")=="true"
assert os.environ.get("RUNNER_OS")=="Windows" and os.environ.get("GITHUB_REPOSITORY")=="markovvii/telegram-macos"
user=ct.WinDLL("user32", use_last_error=True)
enumfn=ct.WINFUNCTYPE(wt.BOOL,wt.HWND,wt.LPARAM)
def sig(name,*types):
    f=getattr(user,name)
    f.argtypes=types
    f.restype=wt.LPARAM
    return f
windows=sig("EnumWindows",enumfn,wt.LPARAM)
children=sig("EnumChildWindows",wt.HWND,enumfn,wt.LPARAM)
owner=sig("GetWindowThreadProcessId",wt.HWND,ct.POINTER(wt.DWORD))
classname=sig("GetClassNameW",wt.HWND,wt.LPWSTR,ct.c_int)
msg=sig("SendMessageTimeoutW",wt.HWND,wt.UINT,wt.WPARAM,wt.LPARAM,wt.UINT,wt.UINT,ct.POINTER(wt.WPARAM))
post=sig("PostMessageW",wt.HWND,wt.UINT,wt.WPARAM,wt.LPARAM)
visible=sig("IsWindowVisible",wt.HWND)
bounds=sig("GetWindowRect",wt.HWND,ct.POINTER(wt.RECT))

def own(hwnd,pid):
    n=wt.DWORD()
    owner(hwnd,ct.byref(n))
    return n.value==pid

def members(pid,parent=None):
    rows=[]
    @enumfn
    def callback(hwnd,_):
        if visible(hwnd) and own(hwnd,pid):
            rows.append(hwnd)
        return 1
    if parent: children(parent,callback,0)
    else: windows(callback,0)
    return rows

def send(hwnd,pid,event,val=0,buf=None):
    assert own(hwnd,pid)
    out=wt.WPARAM()
    assert msg(hwnd,event,val,ct.addressof(buf) if buf is not None else 0,2,3500,ct.byref(out))
    return out.value

def drive(exe,action,env,manual=False):
    p=sp.Popen([str(exe)],cwd=exe.parents[1],env=env)
    try:
        until=time.monotonic()+34
        while time.monotonic()<until:
            assert p.poll() is None
            buttons={}
            inputs=[]
            for win in members(p.pid):
                for hwnd in members(p.pid,win):
                    klass=ct.create_unicode_buffer(256)
                    classname(hwnd,klass,len(klass))
                    kind=klass.value.upper()
                    if "BUTTON" in kind:
                        label=ct.create_unicode_buffer(256)
                        send(hwnd,p.pid,13,len(label),label)
                        buttons[label.value]=hwnd
                    if "EDIT" in kind:
                        rect=wt.RECT()
                        assert bounds(hwnd,ct.byref(rect))
                        inputs.append((rect.top,hwnd))
            if action in buttons and len(inputs)==2: break
            time.sleep(.15)
        assert action in buttons, ("No button",sorted(buttons))
        if manual:
            for (_,field),value in zip(sorted(inputs),["42",env["TEST_VALUE"]]):
                assert send(field,p.pid,12,0,ct.create_unicode_buffer(value))
            send(buttons["Сохранить для этого пользователя Windows"],p.pid,245)
        handle=buttons[action]
        assert own(handle,p.pid) and post(handle,245,0,0)
        assert p.wait(timeout=55)==0
    finally:
        if p.poll() is None:
            p.terminate()
            p.wait(timeout=10)

def fake():
    from Compile import compile_exe,compile_starter
    assert os.environ["RUNNER_ENVIRONMENT"]=="github-hosted"
    testroot=Path(os.environ["LOCALAPPDATA"])/"TelegramLoomTest"
    assert not testroot.exists()
    assert not (testroot.parent/"TelegramLoomVideo").exists()
    with tempfile.TemporaryDirectory(dir=os.environ["RUNNER_TEMP"],prefix="Запуск теста & local! ") as name:
        d=Path(name)
        app=d/"Telegram-windows-x86_64"
        app.mkdir()
        (app/"Info.plist").write_bytes(b"fixture")
        compile_exe(app/"Telegram.exe",Path(__file__).with_name("Arguments.cs"))
        files={f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in app.iterdir()}
        starter=d/"Start.exe"
        compile_starter(starter,files)
        value=uuid.uuid4().hex
        for mode,action in [("shortcuts","Сочетания клавиш без входа"), ("entry","Открыть Telegram"), ("stored","Запустить с сохранёнными ключами приложения")]:
            result=d/(mode+".test")
            env=dict(os.environ,TEST_VALUE=value,TEST_OUTPUT=str(result),TEST_MODE=mode)
            drive(starter,action,env,mode=="entry")
            for _ in range(50):
                if result.exists(): break
                time.sleep(.1)
            assert result.read_text().strip()=="OK",mode
            if mode=="entry":
                data=(testroot/"app.dat").read_bytes()
                assert value.encode("ascii") not in data and len(data)>48
            print(mode, "correct executable, working directory, switches, profile, PATH and child environment")
if __name__=="__main__":
    fake()
