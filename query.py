"""Keyboard-only validation of packaged --sample builds. Keep only screenshots and checks."""
import contextlib, json, os, plistlib, signal, subprocess as sp, sys, tempfile, time
from pathlib import Path

ALICE = "Alice Cooper"
CHANNEL = "Lab Channel"

def record(event,**values):
    row=dict(at=time.time_ns()//1000, event=event, **values)
    with events.open('a') as f:print(json.dumps(row),file=f)
    print(json.dumps(row)[:400],flush=True)

def run(*cmd,optional=False):
    p=sp.run(cmd,capture_output=True,text=True,timeout=10)
    if p.returncode and not optional:raise RuntimeError('command failed: '+cmd[0])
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
                states=node.get_state_set()
                focus=states.contains(Atspi.StateType.FOCUSED)
                selected=states.contains(Atspi.StateType.SELECTED)
                if not name and not focus:continue
                box=None
                if node.get_component_iface():
                    ext=node.get_component_iface().get_extents(Atspi.CoordType.WINDOW)
                    box=[ext.x,ext.y,ext.width,ext.height]
                yield dict(name=name[:108],role=role,box=box,focus=focus,selected=selected)
            return

def keys(w,*chord):
    if run('xdotool','getactivewindow')!=w:raise RuntimeError('focus left the test window')
    run('xdotool','key','--delay','80',*chord)

def shot(w,name):
    run('import','-silent','-window',w,str(out/(name+'.png')))

def scan(pid):
    for i in range(48):
        if not GLib.MainContext.default().iteration(False):break
    return list(tree(pid))

def find_window(pid):
    candidates = run('xdotool','search','--onlyvisible','--name','^Telegram',optional=True).split()
    if len(candidates) == 1 and run('xdotool','getwindowpid',candidates[0],optional=True) in ('',str(pid)):
        # Some X11 clients omit _NET_WM_PID. A dedicated display and the AT-SPI PID are also checked.
        return candidates[0]

def start_env(base):
    env = {k:v for k,v in os.environ.items() if not k.startswith(('TG_', 'LOOM_'))}
    env.pop('NO_AT_BRIDGE', None)
    env.update(HOME=str(base), TG_ISOLATED_PROFILE='menu-shipping',
               TG_OFFLINE_SEED_MESSAGES='1', TG_OFFLINE_SEED_ONLINE='1', LC_ALL='C.UTF-8',
               LD_LIBRARY_PATH=str(exe.parent)+(':'+env['LD_LIBRARY_PATH'] if env.get('LD_LIBRARY_PATH') else ''),
               XDG_CONFIG_HOME=str(base/'.config'), XDG_CACHE_HOME=str(base/'.cache'),
               XDG_DATA_HOME=str(base/'.local/share'))
    return env

def params(base):
    return [str(exe), '--sample', str(base/'sample'), '--root', str(base/'root'), '--day', '--size', '1160,800']

def prepare(base):
    (base/'sample').mkdir()
    for delay in (6,12):
        args = params(base)+['--open','settings.skins','--wait',str(delay),'--tap','tdesktop',
                             '--wait','6','--tree',str(base/'setup.json'),'--shot',str(out/'skin.png')]
        p = sp.run(args,env=start_env(base),stdout=sp.DEVNULL,stderr=sp.DEVNULL,timeout=95)
        for file in (base/'.config').glob('*.plist'):
            try:
                data = plistlib.loads(file.read_bytes())
            except plistlib.InvalidFileException:
                continue
            if (not p.returncode and isinstance(data,dict)
                    and any('Skins.' in k and k.endswith('.selected') and v=='tdesktop' for k,v in data.items())):
                record('skin', selected='tdesktop')
                return
    raise RuntimeError('cannot confirm Desktop skin')

@contextlib.contextmanager
def client(base, case):
    sink=base/(case+'.log')
    with sink.open('wb') as log:
        proc = sp.Popen(params(base),env=start_env(base),stdout=log,stderr=log,start_new_session=True)
    w = None
    try:
        w = wait(lambda:find_window(proc.pid), 'no unique sample window', 55)
        time.sleep(4)
        run('xdotool','windowactivate','--sync',w)
        wait(lambda: all(any(is_row(n,x) for n in nodes) for x in (CHANNEL,ALICE))
             if (nodes:=scan(proc.pid)) else False, 'sample rows missing', 17)
        line=wait(lambda:next((line for line in sink.read_text(errors='replace').splitlines() if 'Loom user prelude:' in line),None),'no user prelude',70)
        record('ready',case=case,prelude=line.split('Loom user prelude:')[-1][:120])
        time.sleep(.6)
        yield proc.pid, w
    except Exception:
        if w and proc.poll() is None and find_window(proc.pid)==w:
            with contextlib.suppress(Exception):
                shot(w, case+'-failure')
        raise
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid,signal.SIGTERM)
            try:
                proc.wait(3)
            except sp.TimeoutExpired:
                os.killpg(proc.pid,signal.SIGKILL)
                proc.wait()

def visible(n):
    return n['box'] and min(n['box'][2:])>0

def is_row(n, peer):
    return n['role']=='push button' and visible(n) and n['name'].split(',')[0].strip()==peer

def popup(nodes):
    return sorted((n for n in nodes if n['role']=='menu item' and visible(n)),key=lambda n:n['box'][1])

def focused(nodes,peer):
    if popup(nodes):
        return None
    return next((n['box'] for n in nodes if n['focus'] and is_row(n,peer)),None)

def expect_focus(pid,peer):
    return wait(lambda:focused(scan(pid),peer), 'expected list focus on '+peer)

def check_popup(items,peer):
    labels = [i['name'].strip().casefold().rstrip('….') for i in items]
    if not labels or labels[0]!='open in window':
        raise RuntimeError('wrong first action')
    if labels.count('open in window')!=1 or labels.count('select chats')!=1:
        raise RuntimeError('missing or duplicate Desktop menu')
    if peer==ALICE and (not {'clear history','delete chat'}.issubset(labels) or 'leave channel' in labels):
        raise RuntimeError('wrong private chat actions')
    if peer==CHANNEL and ('leave channel' not in labels or 'delete chat' in labels):
        raise RuntimeError('wrong channel actions')
    return labels

def inspect(pid,w,case,stage,peer,expect=None):
    wait(lambda:popup(scan(pid)), 'no visible menu items', 4)
    time.sleep(.45)
    items = popup(scan(pid))
    shot(w,case+'-'+stage)
    record('menu',case=case,stage=stage,items=[i['name'] for i in items],
           boxes=[i['box'] for i in items],selected=[i for i,n in enumerate(items) if n['focus'] or n['selected']])
    labels = check_popup(items,peer)
    if expect and labels!=expect:
        raise RuntimeError('menu actions changed')
    return labels, items

def query(pid,peer):
    desktop=Atspi.get_desktop(0)
    for i in range(desktop.get_child_count()):
        app=desktop.get_child_at_index(i)
        if app and app.get_process_id()==pid:
            app.clear_cache()
            for node in walk(app):
                if node.get_role_name()!='push button':continue
                if (node.get_name() or '').split(',')[0].strip()!=peer:continue
                if not node.get_state_set().contains(Atspi.StateType.FOCUSED):continue
                action=node.get_action_iface()
                labels=[] if not action else [Atspi.Action.get_action_name(action,j) for j in range(Atspi.Action.get_n_actions(action))]
                return action, labels
    return None

def verify():
    with tempfile.TemporaryDirectory() as h:
        base=Path(h)
        prepare(base)
        a11y(True)
        Atspi.init()
        try:
            for peer,n in [(ALICE,5),(CHANNEL,7)]:
                case='row-'+peer.split()[0].lower()
                with client(base,case) as (pid,w):
                    keys(w,*['shift+Tab']*n)
                    box=expect_focus(pid,peer)
                    action,labels=wait(lambda:query(pid,peer),'no focused peer in the sample')
                    record('actions',peer=peer,box=box,names=labels)
                    details=scan(pid)
                    (out/(case+'.json')).write_text(json.dumps(details,indent=2,ensure_ascii=False))
                    for index,name in enumerate(labels):
                        if (name or '').casefold().replace(' ','').replace('-','').replace('_','') not in ('showcontextmenu','menu','contextmenu','showmenu'):continue
                        if focused(scan(pid),peer)!=box: raise RuntimeError('focus left the test row')
                        ok=Atspi.Action.do_action(action,index)
                        time.sleep(1.6)
                        items=popup(scan(pid))
                        record('accessible',peer=peer,invoked=ok,items=[item['name'] for item in items])
                        shot(w,case+'-accessible')
                        if items:
                            check_popup(items,peer)
                            keys(w,'Escape')
                            expect_focus(pid,peer)
                        break
                    keys(w,'Menu')
                    labels,items=inspect(pid,w,case,'open',peer)
                    record('keyboard',peer=peer,items=labels)
                    keys(w,'Escape')
                    expect_focus(pid,peer)
        finally:
            Atspi.exit()
            a11y(False)
    return 0

if __name__=='__main__':
    import gi
    gi.require_version('Atspi','2.0')
    from gi.repository import Atspi, Gio, GLib
    exe=Path(sys.argv[1]).resolve(strict=True)
    out=Path(sys.argv[2]).resolve()
    label=sys.argv[3]
    if label not in ('before','after') or exe.name!='Telegram':
        raise ValueError('usage: ship.py /path/Telegram new-output-directory after|before')
    out.mkdir(parents=True,exist_ok=False)
    events=out/'events.jsonl'
    bus=Gio.bus_get_sync(Gio.BusType.SESSION)
    record('bundle',build=label,instrumented_control=label=='before',optional_hooks=False,atspi=True)
    wm=sp.Popen(['openbox','--sm-disable'],stdout=sp.DEVNULL,stderr=sp.DEVNULL)
    try:
        sys.exit(verify())
    finally:
        wm.terminate()
        wm.wait(5)
