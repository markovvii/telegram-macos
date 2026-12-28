import os, plistlib, json, time, sys, re, signal, subprocess as sp, tempfile, contextlib, shutil
from pathlib import Path
import gi
gi.require_version("Atspi","2.0")
from gi.repository import Atspi, Gio, GLib

exe=Path(sys.argv[1]).resolve(strict=True)
out=Path(sys.argv[2]).resolve()
out.mkdir(parents=True,exist_ok=True)
events=out/'events.jsonl'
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
    env=dict(os.environ, HOME=str(base),TG_ISOLATED_PROFILE='menu-measure',
          TG_OFFLINE_SEED_MESSAGES='1',LOOM_GPUI_DAMAGE='1', TG_MENU_COUNT='1',
          LD_LIBRARY_PATH=str(exe.parent)+':'+os.environ.get('LD_LIBRARY_PATH',''),
          XDG_CONFIG_HOME=str(base/'.config'),XDG_CACHE_HOME=str(base/'.cache'),XDG_DATA_HOME=str(base/'.local/share'))
    env.pop('NO_AT_BRIDGE',None)
    return env

def params(base):
    return [str(exe),'--sample',str(base/'sample'),'--root',str(base/'root'),'--day','--size','1160,800']

def prepare(base):
    (base/'sample').mkdir()
    env=start_env(base)
    env.pop('TG_MENU_COUNT')
    env['LOOM_GPUI_DAMAGE']='0'
    for delay in (6,12):
        with (out/'setup.log').open('ab') as f:
            p=sp.run(params(base)+['--open','settings.skins','--wait',str(delay),'--tap','tdesktop','--wait','6',
                 '--tree',str(out/'skin.json'),'--shot',str(out/'skin.png')],env=env,stdout=f,stderr=sp.STDOUT,timeout=95)
        files=list((base/'.config').glob('*.plist'))
        chosen={}
        for file in files:
            try: d=plistlib.loads(file.read_bytes())
            except Exception:continue
            if isinstance(d,dict):
                chosen.update({key:v for key,v in d.items() if key.endswith('.selected') and 'Skins.' in key and isinstance(v,str)})
        record("choose-skin",status=p.returncode,shot=(out/'skin.png').exists(),delay=delay,plists=len(files),selected=chosen)
        if p.returncode:print((out/'setup.log').read_text(errors='replace')[-1250:])
        if 'tdesktop' in chosen.values():return
    record("verify-via-menu",required="Select Chats")

@contextlib.contextmanager
def client(base,mode):
    env=start_env(base)
    if mode=='calibration':
        env['LOOM_GPUI_DAMAGE']='0'
        env.pop('TG_MENU_COUNT')
    log=out/(mode+'.txt')
    with log.open('wb') as f:
        proc=sp.Popen(params(base),env=env,stdout=f,stderr=sp.STDOUT,start_new_session=True)
    try:
        w=wait(lambda:find_window(proc.pid),'no Telegram window',55)
        time.sleep(4)
        run('xdotool','windowactivate','--sync',w)
        record("open",mode=mode,window=w,title=run('xdotool','getwindowname',w),geometry=run('xdotool','getwindowgeometry','--shell',w))
        yield proc,w
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid,signal.SIGTERM)
            try:proc.wait(3)
            except sp.TimeoutExpired:
                os.killpg(proc.pid,signal.SIGKILL)
                proc.wait()
        with log.open('r',errors='replace') as f:
            report=[line[:154] for line in f if line.startswith(('QA-STAGE','OfflineAccountSeed'))]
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

def identify(proc,w):
    wait(lambda: any('Alice Cooper' in n['name'] for n in scan(proc.pid)),'chat list',25)
    first=scan(proc.pid)
    (out/'list.json').write_text(json.dumps(first,ensure_ascii=False,indent=2))
    directions=[]
    for i in range(36):
        keys(w,'Tab');directions.append('Tab');time.sleep(.18)
        nodes=scan(proc.pid)
        focus=[n for n in nodes if n['focus']]
        record("tab",index=i+1,focus=focus[:3])
        if i<17 and focus and not any(re.search('Alice Cooper|Message Lab|Lab Group|Lab Channel',n['name']) for n in focus):continue
        keys(w,'Menu');directions.append('Menu')
        time.sleep(.42)
        nodes=scan(proc.pid)
        pop=[n for n in nodes if 'menu' in n['role']]
        labels={}
        for n in nodes:
            key=n['name'].lower().strip()
            if key in tags and n['box'] and min(n['box'][2:])>0 and (key not in labels or 'menu' in n['role']):
                labels[key]=n
        if len(labels)>=2 or len(pop)>=3:
            (out/f'menu-{i}.json').write_text(json.dumps(nodes,ensure_ascii=False,indent=2))
            shot(w,f'open-{i}')
            record('possible-menu',labels=sorted(labels),roles=[n['name'] for n in pop[:9]])
        if 'select chats' in labels and len(labels)>2:
            return directions,labels
        if pop or labels or any('cut'==n['name'].lower() for n in nodes):
            keys(w,'Escape');directions.append('Escape')
            time.sleep(.25)
    raise RuntimeError("no focused chat exposing the Desktop selection action")

def path(labels):
    names=[k for k in ['archive','pin','unpin','mute','unmute','clear history','mark as read','mark as unread','select chats','delete chat','delete'] if k in labels]
    names.sort(key=lambda k:labels[k]['box'][1])
    static=[]
    for a,b in zip(names,names[1:]):
        if any(s in (a,b) for s in ['select chats','delete','delete chat']):continue
        box=labels[a]['box']
        if abs(box[1]+box[3]-labels[b]['box'][1])<8:static=[a,b];break
    if not static:static=[k for k in names if k!='select chats'][:2]
    near=min((k for k in names if k!='select chats'),key=lambda k:abs(labels[k]['box'][1]-labels['select chats']['box'][1]))
    assert len(static)==2
    return [*static,static[1],static[0],static[1],near,'select chats',near,'select chats',near]

def measure(w,labels,mode):
    shot(w,mode+'-opened')
    record('settled',mode=mode);time.sleep(1.3)
    for i,name in enumerate(path(labels)):
        x,y,width,height=labels[name]['box']
        assert 0<=x<1160 and 0<=y<800 and 20<=width<=700 and 8<=height<=100
        record('move',mode=mode,role=labels[name]['role'],name=name,box=labels[name]['box'],index=i)
        run('xdotool','mousemove','--window',w,str(x+width//2),str(y+height//2))
        time.sleep(.95)
        record('stop',mode=mode,index=i)
        if i in (0,1,5,6,7,8):shot(w,f'{mode}-{i}')
        time.sleep(.15)
    shot(w,mode+'-end')

def main():
    a11y(True)
    Atspi.init()
    with tempfile.TemporaryDirectory() as h:
        base=Path(h)
        prepare(base)
        with client(base,'calibration') as (proc,w):
            try:
                directions,labels=identify(proc,w)
                record('targets',sequence=directions,labels=labels)
            except Exception:
                shot(w,'calibration-error')
                (out/'tree-error.json').write_text(json.dumps(scan(proc.pid),ensure_ascii=False,indent=2))
                raise
        Atspi.exit()
        a11y(False)
        time.sleep(1.3)
        with client(base,'plain') as (proc,w):
            for key in directions:
                keys(w,key)
                time.sleep(.42 if key=='Menu' else .25)
            time.sleep(1)
            measure(w,labels,'plain')
            keys(w,'Escape')

if __name__=='__main__':
    wm=sp.Popen(['openbox','--sm-disable'],stdout=sp.DEVNULL,stderr=sp.DEVNULL)
    try:main()
    finally:
        wm.terminate()
        wm.wait(5)
