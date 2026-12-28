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
def client(base,mode,extras=()):
    env=start_env(base)
    env.pop('TG_QA_SLOW_RECIPIENTS',None)
    if mode.endswith(('-held','-down','-empty','-changed')):
        env['TG_QA_SLOW_RECIPIENTS']='1'
    env.pop('TG_MENU_COUNT')
    env.pop('LOOM_GPUI_DAMAGE')
    args=params(base)+list(extras)
    log=out/(mode+'.txt')
    with log.open('wb') as f:
        proc=sp.Popen(args,env=env,stdout=f,stderr=sp.STDOUT,start_new_session=True)
    try:
        w=wait(lambda:find_window(proc.pid),'no Telegram window',55)
        time.sleep(3.2)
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
            report=[line[:154] for line in f if line.startswith(('QA-STAGE','QA-TAP','OfflineAccountSeed'))]
        print(mode,proc.returncode,report[:4])

def keys(w,*chord):
    if run('xdotool','getactivewindow')!=w:raise RuntimeError('focus left the test window')
    run('xdotool','key','--delay','80',*chord)

def shot(w,name):
    run('import','-silent','-window',w,str(out/(name+'.png')))

def scan(pid):
    for attempt in range(5):
        for i in range(48):
            if not GLib.MainContext.default().iteration(False):break
        try:
            return list(tree(pid))
        except GLib.Error:
            if attempt==4:raise
            time.sleep(.06)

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

def forward(proc,w):
    wait(lambda:any(n['name'].startswith('Message Lab,') for n in scan(proc.pid)),'no Message Lab',8)
    keys(w,'ctrl+k');time.sleep(1)
    keys(w,'m','e','s','s');time.sleep(1.7)
    keys(w,'Return');time.sleep(2.2)
    picture(proc,w,'message-lab')

    if not press(proc.pid,'More'):return False
    time.sleep(.8)
    picture(proc,w,'more')
    edit=next((n['name'] for n in scan(proc.pid) if n['name'].lower().rstrip('.…')=='edit'),None)
    if not edit:return False
    if not press(proc.pid,edit):
        keys(w,'Down','Return')
    time.sleep(1.1)
    picture(proc,w,'selecting')
    ns=scan(proc.pid)
    if not any(n['name'].lower() in ('select messages','done','forward','cancel') for n in ns):return False
    def by_start(pid,prefix):
        for i in range(Atspi.get_desktop(0).get_child_count()):
            app=Atspi.get_desktop(0).get_child_at_index(i)
            if app and app.get_process_id()==pid:
                app.clear_cache()
                for n in walk(app):
                    name=n.get_name() or ''
                    if n.get_role_name()=='panel' and prefix in name and n.get_action_iface() and n.get_component_iface():
                        ext=n.get_component_iface().get_extents(Atspi.CoordType.WINDOW)
                        if ext.width>0 and ext.height>0:
                            return press(pid,name)
        return False
    if not by_start(proc.pid,'😀'):return False
    time.sleep(.8)
    picture(proc,w,'selected')
    name=next((n['name'] for n in scan(proc.pid) if n['name'].lower().rstrip('.…')=='forward' and n['actions']),None)
    if not name or not press(proc.pid,name):return False
    time.sleep(1.8)
    picture(proc,w,'forward')
    return True

build=os.environ['LABEL']
assert build in ('before','after')

def search(ns):
    return next((n['value'] for n in ns if n['role']=='entry' and n['name'].startswith(('Share to','Forward to'))),None)

def peers(ns):
    return [n['name'].split(',')[0] for n in ns if n['role'] in ('push button','check box') and n['name'].startswith(('Message Lab,','Alice Cooper,','Lab Group,','Saved Messages,'))]

def picked(ns):
    if any(n['role']=='entry' and n['name'].startswith('Forward to') for n in ns):return None
    if any(n['role']=='frame' and n['name'] in ('Alice Cooper','Message Lab','Lab Group','Saved Messages') for n in ns):
        if not any((n['role']=='label' and n['name'].startswith('Forward Message')) or (n['role']=='entry' and n['name']=='Add a caption...') for n in ns):return None
        return next(n['name'] for n in ns if n['role']=='frame')
    if any(n['role']=='entry' and n['name'].startswith('Share to') for n in ns):
        tokens={n['name'] for n in ns if n['role']=='push button'}
        for n in ns:
            if n['role']!='check box' or not n['checked']:continue
            peer=n['name'].split(',')[0]
            if ('Alice' if peer=='Alice Cooper' else peer) in tokens:return peer
    return None

def await_target(proc,q,peer):
    def predicate():
        ns=scan(proc.pid)
        if search(ns)==q and peers(ns)==[peer] and not picked(ns):
            return ns
    return wait(predicate,'missing query '+q+' → '+peer,8)

def cpu(proc,sec,label,phase):
    def ticks():
        vals=Path('/proc',str(proc.pid),'stat').read_text().rsplit(')',1)[1].split()
        return int(vals[11])+int(vals[12])
    prev=ticks()
    t=time.monotonic()
    time.sleep(sec)
    delta=time.monotonic()-t
    record('cpu',case=label,phase=phase,seconds=round(delta,2),percent=round(100*(ticks()-prev)/(os.sysconf('SC_CLK_TCK')*delta),2))

def check(proc,w,kind,action):
    tag=kind+'-'+action
    take=lambda suffix: picture(proc,w,tag+'-'+suffix)
    wait(lambda:search(scan(proc.pid))=='','missing share picker',10)
    keys(w,'m','e','s','s')
    old=await_target(proc,'mess','Message Lab')
    time.sleep(.36)
    assert peers(scan(proc.pid))==['Message Lab']
    if action=='normal':cpu(proc,10,tag,'first')
    take('previous')
    came_back=False
    if action=='fast':
        run('xdotool','key','--delay','0','ctrl+a','a','Return')
        q='a'
    else:
        keys(w,'ctrl+a','a','l','i','c','e')
        q='alice'
        if action in ('held','down','empty','changed'):
            stale=wait(lambda: (s if search(s:=scan(proc.pid))==q and peers(s)==['Message Lab'] else False),'old list never overlapped the new query',1.35)
            record('stale',case=tag,query=search(stale),peers=peers(stale))
            take('stale')
            if action=='down':keys(w,'Down')
            if action=='changed':
                keys(w,'Escape')
                wait(lambda:search(scan(proc.pid))=='','Escape did not clear the query')
                keys(w,'a','l','i','c','e')
            elif action=='empty':
                keys(w,'ctrl+a','q','z','x','z')
                q='qzxz'
            keys(w,'Return')
        elif action=='normal':
            await_target(proc,q,'Alice Cooper')
            cpu(proc,10,tag,'current')
            keys(w,'Return')
        else:raise ValueError(action)
    time.sleep(.95)
    take('returned')
    time.sleep(3.1 if action not in ('fast','normal') else .8)
    ns=scan(proc.pid)
    actual=picked(ns)
    record('action',case=tag,query=search(ns),peers=peers(ns),picked=actual)
    take('settled')
    if action=='normal':
        assert actual=='Alice Cooper',('normal choice',actual)
    elif action=='fast':
        if build=='after':
            assert actual!='Message Lab'
            assert actual=='Alice Cooper' or (search(ns)=='a' and 'Alice Cooper' in peers(ns))
    elif build=='before':
        if action in ('down','held'):
            assert actual=='Message Lab',('old result was not picked',actual)
    else:
        assert actual is None and search(ns)==q,(actual,search(ns))
        if action=='empty':
            assert peers(ns)==[]
            keys(w,'Return')
            time.sleep(.45)
            assert picked(scan(proc.pid)) is None
        else:
            assert peers(ns)==['Alice Cooper']
            if action=='down':keys(w,'Down')
            keys(w,'Return')
            wait(lambda:picked(scan(proc.pid))=='Alice Cooper','current row was not picked')
            time.sleep(.55)
            take('selected')
            came_back=True
    if proc.poll() is not None:raise RuntimeError('client exited')
    record('pass',case=tag,fresh=came_back)

def main():
    a11y(True)
    Atspi.init()
    failed=[]
    with tempfile.TemporaryDirectory() as h:
        b=Path(h)
        file=b/'SampleNote.txt'
        file.write_text('Sample, with no network.')
        seed=b/'seed'
        seed.mkdir()
        with client(seed,'seed') as (proc,w):
            wait(lambda: any(n['name'].startswith('Message Lab,') for n in scan(proc.pid)),'sample chats',12)
            time.sleep(1.7)
        for action in ('fast','held','down','empty','changed','normal'):
            for kind,extras in [('forward',[]),('file',['--share',str(file)]),('url',['--','tg://msg_url?url=https%3A%2F%2Fexample.org&text=Sample'])]:
                label=kind+'-'+action
                dest=b/label
                shutil.copytree(seed,dest,symlinks=True,ignore=lambda d,ls: [n for n in ls if not ((Path(d)/n).is_file() or (Path(d)/n).is_dir() or (Path(d)/n).is_symlink())])
                try:
                    with client(dest,label,extras) as (proc,w):
                        try:
                            if kind=='forward' and not forward(proc,w):raise RuntimeError('cannot open Forward')
                            check(proc,w,kind,action)
                        except Exception:
                            if proc.poll() is None:picture(proc,w,label+'-error')
                            raise
                except Exception as e:
                    failed.append(label)
                    record('failure',case=label,message=str(e)[:160])
    record('summary',build=build,failures=failed)
    if failed:raise SystemExit(1)

if __name__=='__main__':
    wm=sp.Popen(['openbox','--sm-disable'],stdout=sp.DEVNULL,stderr=sp.DEVNULL)
    try:main()
    finally:
        wm.terminate()
        wm.wait(5)
