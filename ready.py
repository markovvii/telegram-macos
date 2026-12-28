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

def cpu(pid,case,stage,seconds=12):
    # No AT-SPI polling, screenshot or event delivery during the interval.
    def sample():
        s=Path('/proc',str(pid),'stat').read_text().rsplit(')',1)[1].split()
        return time.monotonic(),int(s[11])+int(s[12]),int(s[21])*os.sysconf('SC_PAGE_SIZE')
    time.sleep(3)
    start,ticks,_ = sample()
    time.sleep(seconds)
    end,final,rss = sample()
    elapsed=end-start
    hz=os.sysconf('SC_CLK_TCK')
    record('idle',case=case,stage=stage,seconds=round(elapsed,3),ticks=final-ticks,hz=hz,
           pct_one_core=round(100*(final-ticks)/hz/elapsed,3),rss_mib=round(rss/2**20,2))

def appearance(case,items):
    """Measure only the appearance of the first two AT-SPI menu items. Never target input by pixels."""
    from PIL import Image, ImageChops, ImageStat
    def rows(stage):
        with Image.open(out/(case+'-'+stage+'.png')) as frame:
            return [frame.crop((x+3,y+3,x+w-3,y+h-3)).convert('RGB') for x,y,w,h in [item['box'] for item in items[:2]]]
    def delta(a,b):
        return [round(sum(ImageStat.Stat(ImageChops.difference(i,j)).mean)/3,3) for i,j in zip(a,b)]
    a,b,c,d,e = map(rows,['open','down','repeat','down2','up'])
    advance,reverse,repeat,restored = delta(c,d),delta(d,e),delta(b,c),delta(b,e)
    record('highlight',case=case,first_down=delta(a,b),second_down=advance,up=reverse,
           repeated_key=repeat,restored=restored)
    # A pass requires a visible, reversible move between the two rows.
    return (len(advance)==2 and min(advance+reverse)>.6 and
            max(repeat+restored) < max(.5,min(advance+reverse)*.3))

def dismiss(pid,w,case,stage,peer,box):
    keys(w,'Escape')
    time.sleep(.45)
    restored=expect_focus(pid,peer)
    shot(w,case+'-'+stage)
    record('escape',case=case,stage=stage,focus=peer,box=restored)
    if restored!=box:
        raise RuntimeError('focus moved on dismiss')

def baseline(pid,w,case,peer,shortcut,box):
    # The unpatched control must have a healthy, focused row and no popup over the whole observation.
    start=time.monotonic()
    checks=0
    while time.monotonic()-start<3:
        time.sleep(.18)
        nodes=scan(pid)
        if popup(nodes):
            raise RuntimeError('unexpected menu in row-host control')
        if focused(nodes,peer)==box:
            checks+=1
    shot(w,case+'-no-menu')
    if checks<2 or focused(scan(pid),peer)!=box:
        raise RuntimeError('inconclusive control focus')
    record('control',case=case,shortcut=shortcut,focus=peer,checks=checks,menu=False)

def exercise(base,case,peer,tabs,shortcut):
    measure=shortcut=='Menu'
    with client(base,case) as (pid,w):
        keys(w,*['shift+Tab']*tabs)
        box=expect_focus(pid,peer)
        time.sleep(.45)
        shot(w,case+'-focus')
        record('focus',case=case,peer=peer,shortcut=shortcut,box=box)
        if measure:
            cpu(pid,case,'before-key')
        if expect_focus(pid,peer)!=box:
            raise RuntimeError('focus changed before opening')
        keys(w,shortcut)
        result=None
        if label=='before':
            baseline(pid,w,case,peer,shortcut,box)
        else:
            labels,items=inspect(pid,w,case,'open',peer)
            first=items[0]['box']
            if measure:
                cpu(pid,case,'open',8)
            for key,stage in [('Down','down'),(shortcut,'repeat'),('Down','down2'),('Up','up')]:
                keys(w,key)
                _,current=inspect(pid,w,case,stage,peer,labels)
                if [x['box'] for x in current]!=[x['box'] for x in items]:
                    raise RuntimeError('menu geometry changed')
            dismiss(pid,w,case,'closed',peer,box)
            keys(w,shortcut)
            _,again=inspect(pid,w,case,'reopen',peer,labels)
            if again[0]['box']!=first:
                raise RuntimeError('first action moved on reopening')
            dismiss(pid,w,case,'closed-again',peer,box)
            result=dict(peer=peer,focus=box,first=first,labels=labels,arrows=appearance(case,items))
        if measure:
            cpu(pid,case,'after-key')
        if expect_focus(pid,peer)!=box:
            raise RuntimeError('focus changed during idle')
        neighbor='Saved Messages' if peer==ALICE else 'Lab Group'
        keys(w,'Tab')
        expect_focus(pid,neighbor)
        keys(w,'shift+Tab')
        expect_focus(pid,peer)
        record('traversal',case=case,next=neighbor,back=peer)
        return result

def main_menu(base,case):
    with client(base,case) as (pid,w):
        keys(w,*['shift+Tab']*3)
        box=expect_focus(pid,'Main Menu')
        keys(w,'Menu')
        wait(lambda:popup(scan(pid)), 'no Main Menu')
        time.sleep(.5)
        names=[n['name'].casefold() for n in popup(scan(pid))]
        shot(w,case+'-open')
        if not {'new story','new group','new channel'}.issubset(names) or 'select chats' in names:
            raise RuntimeError('wrong Main Menu')
        record('auxiliary',case=case,items=names)
        dismiss(pid,w,case,'closed','Main Menu',box)

def compare(results):
    for peer in (ALICE,CHANNEL):
        a,b=(results[(peer,key)] for key in ('Menu','shift+F10'))
        if a['labels']!=b['labels'] or a['first']!=b['first']:
            raise RuntimeError('shortcuts disagree for '+peer)
    a,b=results[ALICE,'Menu'],results[CHANNEL,'Menu']
    def middle(box):
        return box[1]+box[3]*.5
    offset=middle(a['focus'])-middle(b['focus'])
    observed=middle(a['first'])-middle(b['first'])
    record('placement',focused_row_delta=offset,menu_first_row_delta=observed)
    if offset<=0 or abs(observed-offset)>2:
        raise RuntimeError('first action did not follow row movement')
    if not all(r['arrows'] for r in results.values()):
        raise RuntimeError('review highlighted rows in keyboard screenshots')

def verify():
    bad={}
    results={}
    with tempfile.TemporaryDirectory() as h:
        base=Path(h)
        prepare(base)
        a11y(True)
        Atspi.init()
        try:
            for peer,tabs in [(ALICE,5),(CHANNEL,7),('Main Menu',None)]:
                for key in (('Menu','shift+F10') if tabs else ('Menu',)):
                    case=peer.split()[0].lower()+'-'+key.replace('+','-')
                    try:
                        if tabs:
                            results[peer,key]=exercise(base,case,peer,tabs,key)
                        else:
                            main_menu(base,case)
                        record('ok',case=case)
                    except Exception as e:
                        bad[case]=str(e) if isinstance(e,RuntimeError) else type(e).__name__
                        record('failure',case=case,reason=bad[case])
            if label=='after' and len(results)==4:
                try:
                    compare(results)
                except RuntimeError as e:
                    bad['comparison']=str(e)
        finally:
            Atspi.exit()
            a11y(False)
    record('summary',build=label,cases=len(results),failures=bad)
    return int(bool(bad))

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
