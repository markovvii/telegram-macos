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
                actions=node.get_action_iface()
                labels=[Atspi.Action.get_action_name(actions,i) for i in range(Atspi.Action.get_n_actions(actions))] if actions else []
                val=None
                if role in ('entry','text','search box') and node.get_text_iface():
                    text=node.get_text_iface()
                    val=Atspi.Text.get_text(text,0,Atspi.Text.get_character_count(text))[:80]
                yield dict(name=name[:108],role=role,box=box,focus=focus,actions=labels,value=val,checked=node.get_state_set().contains(Atspi.StateType.CHECKED))
            return

def find_window(pid):
    for wid in run('xdotool','search','--onlyvisible','--name','^Telegram',optional=True).split():
        if run('xdotool','getwindowpid',wid,optional=True) in ('',str(pid)):return wid

def start_env(base):
    env=dict(os.environ, HOME=str(base),TG_ISOLATED_PROFILE='access-check',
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
    deadline=time.monotonic()+2.
    while True:
        for i in range(48):
            if not GLib.MainContext.default().iteration(False):break
        try:
            ns=list(tree(pid))
        except GLib.Error as exc:
            if time.monotonic()>=deadline or not str(exc).startswith('atspi_error:'):raise
            record('tree-replaced',reason=str(exc)[:155])
            time.sleep(.125)
            continue
        if ns:
            return ns
        if time.monotonic()>=deadline:
            raise RuntimeError('client accessibility tree remained empty')
        time.sleep(.075)

def dump(name,nodes):
    (out/(name+'.json')).write_text(json.dumps(nodes,ensure_ascii=False,indent=2))


def picture(proc,w,name):
    ns=scan(proc.pid)
    dump(name,ns)
    shot(w,name)
    print(name,len(ns),[n['name'][:38] for n in ns if n['focus'] or 'hare' in n['name']][:8],flush=True)


def press(pid,target,number=-1):
    desktop=Atspi.get_desktop(0)
    for i in range(desktop.get_child_count()):
        app=desktop.get_child_at_index(i)
        if app and app.get_process_id()==pid:
            app.clear_cache()
            possible=[n for n in walk(app) if (n.get_name() or '')==target and n.get_action_iface()]
            if possible:
                obj=possible[number].get_action_iface()
                names=[Atspi.Action.get_action_name(obj,j) for j in range(Atspi.Action.get_n_actions(obj))]
                if not names:return False
                allowed=['click','press','activate','invoke','default']
                j=next((k for k,n in enumerate(names) if n.lower() in allowed),0 if len(names)==1 else None)
                record('press',target=target,names=names,index=j)
                return j!=None and Atspi.Action.do_action(obj,j)
    return False


build=os.environ['LABEL']
def menu(ns):
    return [n['name'].lower().rstrip('.…') for n in ns if n['role'].startswith('menu item')]

def emoji_row(pid):
    d=Atspi.get_desktop(0)
    possible=[]
    for i in range(d.get_child_count()):
        app=d.get_child_at_index(i)
        if app and app.get_process_id()==pid:
            app.clear_cache()
            for n in walk(app):
                if n.get_role_name()!='panel' or not (n.get_name() or '').startswith('Your message, 😀') or not n.get_component_iface():continue
                box=n.get_component_iface().get_extents(Atspi.CoordType.WINDOW)
                if box.width<=0 or box.height<=0:continue
                possible.append(n)
    if len(possible)!=1:return None
    return possible[0]

def row_action(proc,name):
    n=wait(lambda:emoji_row(proc.pid),'no single visible emoji message')
    children=[n.get_child_at_index(j) for j in range(n.get_child_count())]
    choices=[c for c in children if c.get_name()==name and c.get_role_name()=='push button' and c.get_action_iface()]
    if len(choices)!=1:raise RuntimeError(('missing direct named child',[(c.get_name(),c.get_role_name()) for c in children]))
    node=choices[0].get_action_iface()
    actions=[Atspi.Action.get_action_name(node,i) for i in range(Atspi.Action.get_n_actions(node))]
    assert actions==['click'],actions
    ok=Atspi.Action.do_action(node,0)
    record('press',target=name,actions=actions,ok=ok)
    assert ok

def windows(proc):
    return run('xdotool','search','--onlyvisible','--pid',str(proc.pid),optional=True).split()

def capture(proc,w,label):
    ns=scan(proc.pid)
    dump(label,ns)
    shot(w,label+'-main')
    run('import','-silent','-window','root',str(out/(label+'-display.png')))
    record('capture',label=label,windows=windows(proc),menu=menu(ns),frames=[n['name'] for n in ns if n['role']=='frame'])
    return ns

def wait_menu(proc,maximum):
    deadline=time.monotonic()+maximum
    time.sleep(.32)
    previous=None
    while time.monotonic()<deadline:
        ns=scan(proc.pid)
        labels=menu(ns)
        if labels and labels==previous:return labels
        previous=labels
        if proc.poll()!=None:raise RuntimeError('client exited')
        time.sleep(.09)
    return []

def close(proc,w):
    active=run('xdotool','getactivewindow')
    assert active==w or active in windows(proc)
    keys(active,'Escape')
    wait(lambda:not menu(scan(proc.pid)),'menu stayed open')
    time.sleep(.35)
    assert run('xdotool','getactivewindow')==w

def cpu(proc,sec,label,phase):
    def ticks():
        vals=Path('/proc',str(proc.pid),'stat').read_text().rsplit(')',1)[1].split()
        return int(vals[11])+int(vals[12])
    prev=ticks()
    t=time.monotonic()
    time.sleep(sec)
    delta=time.monotonic()-t
    record('cpu',case=label,phase=phase,seconds=round(delta,2),percent=round(100*(ticks()-prev)/(os.sysconf('SC_CLK_TCK')*delta),2))


def reply_preview(ns):
    return any(s['name']=='Reply to Media Lab. 😀' for s in ns) or (any(s['name']=='Reply to Media Lab' for s in ns) and any(s['name']=='😀' for s in ns))

def inspect(proc,w):
    wait(lambda:any(n['name'].startswith('Message Lab,') for n in scan(proc.pid)),'missing Message Lab',8)
    keys(w,'ctrl+k');time.sleep(1)
    keys(w,'m','e','s','s');time.sleep(1.7)
    keys(w,'Return');time.sleep(2)
    wait(lambda:emoji_row(proc.pid),'emoji message not loaded',8)
    assert not menu(scan(proc.pid))
    cpu(proc,20,'history','initial')
    original=capture(proc,w,'start')
    # Positive control for showing and detecting menus in this X11 session.
    assert press(proc.pid,'More')
    main_menu=wait_menu(proc,6)
    capture(proc,w,'header')
    assert 'edit' in main_menu
    close(proc,w)
    row_action(proc,'Open message menu')
    labels=wait_menu(proc,8)
    time.sleep(.42)
    opened=capture(proc,w,'requested')
    assert bool(labels)==bool(menu(opened))
    if labels:
        assert 'forward' in labels and 'reply' in labels,labels
        close(proc,w)
    assert (build=='after')==bool(labels),(build,labels)
    repeats=0
    if build=='after':
        for i in range(19):
            row_action(proc,'Open message menu')
            again=wait_menu(proc,4)
            assert 'reply' in again and 'forward' in again,again
            if i==18:capture(proc,w,'repeat')
            close(proc,w)
            repeats+=1
    time.sleep(2)
    cpu(proc,20,'history','returned')
    after=capture(proc,w,'rest')
    assert not menu(after)
    row_action(proc,'Reply')
    time.sleep(1)
    reply=capture(proc,w,'reply')
    previous={(n['name'],n['role']) for n in after}
    new=[n['name'] for n in reply if (n['name'],n['role']) not in previous]
    record('reply',change=new[:8])
    assert new and reply_preview(reply), 'Reply did not target the selected message'
    keys(w,'Escape')
    time.sleep(.55)
    assert not reply_preview(capture(proc,w,'closed'))
    if build=='after':
        row_action(proc,'Open message menu')
        assert 'reply' in wait_menu(proc,6)
        root=Atspi.get_desktop(0)
        targets=[]
        for i in range(root.get_child_count()):
            app=root.get_child_at_index(i)
            if app and app.get_process_id()==proc.pid:
                app.clear_cache()
                targets.extend(n for n in walk(app) if n.get_role_name().startswith('menu item') and n.get_name()=='Reply' and n.get_action_iface())
        assert len(targets)==1
        act=targets[0].get_action_iface()
        assert Atspi.Action.get_n_actions(act)==1 and Atspi.Action.do_action(act,0)
        wait(lambda:reply_preview(scan(proc.pid)),'menu Reply target did not match the emoji',6)
        time.sleep(.65)
        capture(proc,w,'menu-reply')
        keys(w,'Escape')
        wait(lambda:not reply_preview(scan(proc.pid)),'could not clear the reply preview',5)
    assert proc.poll() is None
    record('success',build=build,displayed=bool(labels),cycles=(repeats+int(bool(labels))))

def main():
    a11y(True)
    Atspi.init()
    with tempfile.TemporaryDirectory() as h:
        with client(Path(h),'response') as (proc,w):
            try:inspect(proc,w)
            except Exception:
                if proc.poll() is None:capture(proc,w,'exception')
                raise
if __name__=='__main__':
    wm=sp.Popen(['openbox','--sm-disable'],stdout=sp.DEVNULL,stderr=sp.DEVNULL)
    try:main()
    finally:
        wm.terminate()
        wm.wait(5)
