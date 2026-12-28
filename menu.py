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
    env=dict(os.environ, HOME=str(base),TG_ISOLATED_PROFILE='menu-measure',
          TG_OFFLINE_SEED_MESSAGES='1',LOOM_GPUI_DAMAGE='1', TG_MENU_COUNT='1',
          LD_LIBRARY_PATH=str(exe.parent)+':'+os.environ.get('LD_LIBRARY_PATH',''),
          XDG_CONFIG_HOME=str(base/'.config'),XDG_CACHE_HOME=str(base/'.cache'),XDG_DATA_HOME=str(base/'.local/share'))
    env.pop('NO_AT_BRIDGE',None)
    env.pop('TG_QA_MENU_TAP',None)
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
def client(base,mode,tap_id=None):
    env=start_env(base)
    if mode=='calibration':
        env['LOOM_GPUI_DAMAGE']='0'
        env.pop('TG_MENU_COUNT')
    else:
        env['NO_AT_BRIDGE']='1'
        env.pop('AT_SPI_BUS_ADDRESS',None)
    args=params(base)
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

def row_target(rows):
    for peer in peers:
        ids={row['id'] for row in rows
             if row.get('visible') and row.get('role')=='button'
             and (row.get('label') or '').split(',')[0].strip()==peer
             and re.fullmatch(r'cp-?\d+\.-?\d+\.-?\d+',row.get('id') or '')}
        if len(ids)==1:return peer,ids.pop()
    raise RuntimeError('no unique sample chat id in rows.json')

def sample_id(base):
    env=start_env(base)
    env.pop('TG_MENU_COUNT')
    env['LOOM_GPUI_DAMAGE']='0'
    args=params(base)+['--wait','8','--tree',str(out/'rows.json'),'--shot',str(out/'rows.png')]
    with (out/'rows.log').open('wb') as f:
        sp.run(args,env=env,stdout=f,stderr=sp.STDOUT,timeout=95,check=True)
    name,uid=row_target(json.loads((out/'rows.json').read_text()))
    record('target-id',name=name,id=uid)
    return uid

def visible(n):
    return n['box'] and min(n['box'][2:])>0

def focused_peer(nodes):
    return next((n['name'].split(',')[0] for n in nodes
                 if n['focus'] and n['role']=='push button' and visible(n)
                 and n['name'].split(',')[0] in peers),None)

def menu_labels(nodes):
    labels={}
    for n in nodes:
        key=n['name'].lower().strip()
        if key in tags and visible(n) and (key not in labels or 'menu' in n['role']):
            labels[key]=n
    return labels if 'select chats' in labels and len(labels)>2 else {}

def inspect_menu(proc,w,name,timeout=3):
    start=time.monotonic()
    nodes=[]
    labels={}
    while time.monotonic()-start<timeout:
        time.sleep(.16)
        nodes=scan(proc.pid)
        if menu_labels(nodes):
            time.sleep(.35)
            nodes=scan(proc.pid)
            labels=menu_labels(nodes)
            if labels:break
    dump(name,nodes)
    shot(w,name)
    pop=[n['name'] for n in nodes if visible(n) and 'menu' in n['role']]
    record('observed',step=name,labels=sorted(labels),roles=pop[:12],
           focus=[n['name'] for n in nodes if n['focus']],wait=round(time.monotonic()-start,2))
    return labels, bool(pop or any(visible(n) and n['name'].lower()=='cut' for n in nodes))

def identify(proc,w,nav='Tab'):
    wait(lambda: any(n['name'].startswith('Alice Cooper,') for n in scan(proc.pid)),'chat list',25)
    dump('list-'+nav,scan(proc.pid))
    directions=[]
    tried=set()
    for i in range(10):
        keys(w,nav);directions.append(nav);time.sleep(.4)
        nodes=scan(proc.pid)
        focus=[n for n in nodes if n['focus']]
        peer=focused_peer(nodes)
        record("tab",index=i+1,key=nav,focus=focus[:3],peer=peer)
        if not peer or peer in tried:continue
        tried.add(peer)
        name=f'{nav}-{i+1}'
        dump('before-'+name,nodes)
        shot(w,'before-'+name)
        keys(w,'Menu');directions.append('Menu')
        labels,opened=inspect_menu(proc,w,'after-'+name,5 if len(tried)==1 else 2)
        if labels:return directions,labels
        if opened:
            keys(w,'Escape');directions.append('Escape')
            time.sleep(.4)
        if len(tried)==len(peers):break
    return [],{}

def check_plain():
    with (out/'plain.txt').open(errors='replace') as f:
        stages=[line.strip() for line in f if line.startswith('QA-STAGE ')]
    if not stages or any(not row.endswith('a11y=false') for row in stages):
        raise RuntimeError(('unverified plain render mode',stages[:6]))
    record('plain-stage',stages=stages)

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
        if run('xdotool','getactivewindow')!=w:raise RuntimeError('focus left the test window')
        run('xdotool','mousemove','--window',w,str(x+width//2),str(y+height//2))
        time.sleep(.95)
        record('stop',mode=mode,index=i)
        if i in (0,1,5,6,7,8):shot(w,f'{mode}-{i}')
        time.sleep(.15)
    shot(w,mode+'-end')

def main():
    with tempfile.TemporaryDirectory() as h:
        base=Path(h)
        prepare(base)
        uid=sample_id(base) if method=='secondary' else None
        a11y(True)
        Atspi.init()
        try:
            for nav in (['id'] if uid else ['Tab','shift+Tab']):
                with client(base,'calibration-'+nav,uid) as (proc,w):
                    if uid:
                        directions=[]
                        labels,_=inspect_menu(proc,w,'secondary',8)
                    else:
                        directions,labels=identify(proc,w,nav)
                    if labels:
                        record('targets',sequence=directions,labels=labels,method=method)
                        shot(w,'calibration-opened')
                        break
                    shot(w,'error-'+nav)
                    dump('error-'+nav,scan(proc.pid))
            else:raise RuntimeError('no Desktop Select Chats menu on visible sample chat')
        finally:
            Atspi.exit()
            a11y(False)
        time.sleep(1.3)
        with client(base,'plain',uid) as (proc,w):
            for key in directions:
                keys(w,key)
                time.sleep(2 if key=='Menu' else .4)
            time.sleep(1)
            check_plain()
            measure(w,labels,'plain')
            check_plain()
            keys(w,'Escape')

if __name__=='__main__':
    wm=sp.Popen(['openbox','--sm-disable'],stdout=sp.DEVNULL,stderr=sp.DEVNULL)
    try:main()
    finally:
        wm.terminate()
        wm.wait(5)
