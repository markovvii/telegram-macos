import os, plistlib, json, time, sys, re, signal, subprocess as sp, tempfile, contextlib, shutil
from pathlib import Path
import gi
gi.require_version("Atspi","2.0")
from gi.repository import Atspi, Gio, GLib

exe=Path(sys.argv[1]).resolve(strict=True)
out=Path(sys.argv[2]).resolve()
out.mkdir(parents=True,exist_ok=True)
events=out/'events.jsonl'
if events.exists():raise RuntimeError('use a new output directory for each run')
method=os.getenv('TG_QA_MENU_MODE','keyboard')
if method not in ('keyboard','secondary'):raise ValueError(method)
peers=('Alice Cooper','Message Lab','Lab Group','Lab Channel')
bus=Gio.bus_get_sync(Gio.BusType.SESSION)
tags=['select chats','clear history','archive','pin','unpin','open in window','delete','delete chat','mark as read','mark as unread','mute','unmute']

def record(event,**values):
    row=dict(at=time.time_ns()//1000, event=event, **values)
    with events.open('a') as f:print(json.dumps(row),file=f)
    print(json.dumps(row)[:400],flush=True)

def run(*cmd,optional=False):
    p=sp.run(cmd,capture_output=True,text=True,timeout=10)
    if p.returncode and not optional:raise ValueError((cmd,p.stderr[:175]))
    return p.stdout.strip()

def wait(call,what,timeout=6):
    stop=time.monotonic()+timeout
    while time.monotonic()<stop:
        for i in range(32):
            if not GLib.MainContext.default().iteration(False):break
        try:
            val=call()
            if val:return val
        except GLib.Error:pass
        time.sleep(.075)
    raise RuntimeError(what)

def a11y(enabled):
    for prop,val in [('ScreenReaderEnabled',False),('IsEnabled',enabled)]:
        bus.call_sync("org.a11y.Bus","/org/a11y/bus","org.freedesktop.DBus.Properties","Set",
            GLib.Variant("(ssv)",("org.a11y.Status",prop,GLib.Variant("b",val))),None,0,-1,None)
    record('access',enabled=enabled)

def walk(n):
    yield n
    for i in range(n.get_child_count()):
        child=n.get_child_at_index(i)
        if child:yield from walk(child)

def tree(pid):
    d=Atspi.get_desktop(0)
    for i in range(d.get_child_count()):
        app=d.get_child_at_index(i)
        if app and app.get_process_id()==pid:
            app.clear_cache()
            for node in walk(app):
                name=node.get_name() or ''
                role=node.get_role_name()
                focus=node.get_state_set().contains(Atspi.StateType.FOCUSED)
                if not name and not focus:continue
                box=None
                if node.get_component_iface():
                    ext=node.get_component_iface().get_extents(Atspi.CoordType.WINDOW)
                    box=[ext.x,ext.y,ext.width,ext.height]
                yield dict(name=name[:108],role=role,box=box,focus=focus)
            return

def find_window(pid):
    for wid in run('xdotool','search','--onlyvisible','--name','^Telegram',optional=True).split():
        if run('xdotool','getwindowpid',wid,optional=True) in ('',str(pid)):return wid

def start_env(base):
    env=dict(os.environ, HOME=str(base),TG_ISOLATED_PROFILE='share-probe',
          TG_OFFLINE_SEED_MESSAGES='1',TG_OFFLINE_SEED_ONLINE='1',LOOM_GPUI_DAMAGE='1', TG_MENU_COUNT='1',
          LD_LIBRARY_PATH=str(exe.parent)+':'+os.environ.get('LD_LIBRARY_PATH',''),
          XDG_CONFIG_HOME=str(base/'.config'),XDG_CACHE_HOME=str(base/'.cache'),XDG_DATA_HOME=str(base/'.local/share'))
    env.pop('NO_AT_BRIDGE',None)
    env.pop('TG_QA_MENU_TAP',None)
    return env

def params(base):
    return [str(exe),'--sample',str(base/'sample'),'--root',str(base/'root'),'--day','--size','1160,800']

@contextlib.contextmanager
def client(base,mode,extras=(),tap_id=None):
    env=start_env(base)
    env.pop('TG_MENU_COUNT')
    env.pop('LOOM_GPUI_DAMAGE')
    args=params(base)+list(extras)
    if tap_id:
        env['TG_QA_MENU_TAP']=tap_id
        args+=['--tap',tap_id]
    log=out/(mode+'.txt')
    with log.open('wb') as f:
        proc=sp.Popen(args,env=env,stdout=f,stderr=sp.STDOUT,start_new_session=True)
    try:
        w=wait(lambda:find_window(proc.pid),'no Telegram window',55)
        time.sleep(4)
        run('xdotool','windowactivate','--sync',w)
        record("open",mode=mode,window=w,title=run('xdotool','getwindowname',w),geometry=run('xdotool','getwindowgeometry','--shell',w))
        if tap_id:
            def tapped():
                with log.open(errors='replace') as f:
                    for line in f:
                        if not line.startswith('QA-TAP '):continue
                        if line.strip()=='QA-TAP end '+tap_id:return True
                        if line.strip()!='QA-TAP begin '+tap_id:raise RuntimeError(line.strip())
                if proc.poll() is not None:raise RuntimeError('client exited before --tap')
            wait(tapped,'no live secondary --tap marker in '+log.name,22)
        yield proc,w
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid,signal.SIGTERM)
            try:proc.wait(3)
            except sp.TimeoutExpired:
                os.killpg(proc.pid,signal.SIGKILL)
                proc.wait()
        with log.open('r',errors='replace') as f:
            report=[line[:154] for line in f if line.startswith(('QA-STAGE','QA-TAP','OfflineAccountSeed'))]
        print(mode,proc.returncode,report[:4])

def keys(w,*chord):
    if run('xdotool','getactivewindow')!=w:raise RuntimeError('focus left the test window')
    run('xdotool','key','--delay','80',*chord)

def shot(w,name):
    run('import','-silent','-window',w,str(out/(name+'.png')))

def scan(pid):
    for i in range(48):
        if not GLib.MainContext.default().iteration(False):break
    return list(tree(pid))

def dump(name,nodes):
    (out/(name+'.json')).write_text(json.dumps(nodes,ensure_ascii=False,indent=2))


def picture(proc,w,name):
    ns=scan(proc.pid)
    dump(name,ns)
    shot(w,name)
    print(name,len(ns),[n['name'][:38] for n in ns if n['focus'] or 'hare' in n['name']][:8],flush=True)

def main():
    a11y(True)
    Atspi.init()
    with tempfile.TemporaryDirectory() as h:
        b=Path(h)
        file=b/'SampleNote.txt'
        file.write_text('Sample, with no network.')
        with client(b,'seed') as (proc,w):
            time.sleep(3)
            picture(proc,w,'start')
            keys(w,'ctrl+k');time.sleep(1)
            keys(w,'m','e','s','s');time.sleep(1)
            keys(w,'Return');time.sleep(2.5)
            picture(proc,w,'chat')
            for n in range(1,9):
                keys(w,'Tab');time.sleep(.32)
                nodes=scan(proc.pid)
                print('tab',n,[s['name'][:85] for s in nodes if s['focus']])
                dump('tab-'+str(n),nodes)
        for label,extras in [('file',['--share',str(file)]),('url',['--','tg://msg_url?url=https%3A%2F%2Fexample.org&text=Sample']),('route',['--open','share.modal'])]:
            try:
                with client(b,label,extras) as (proc,w):
                    time.sleep(3)
                    picture(proc,w,label+'-initial')
                    keys(w,'l','y','d','i','a')
                    time.sleep(2)
                    picture(proc,w,label+'-query')
            except Exception as e:
                print(label,str(e)[:150])

if __name__=='__main__':
    wm=sp.Popen(['openbox','--sm-disable'],stdout=sp.DEVNULL,stderr=sp.DEVNULL)
    try:main()
    finally:
        wm.terminate()
        wm.wait(5)
