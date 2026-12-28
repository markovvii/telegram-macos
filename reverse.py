"""Measure Tab and Shift+Tab after sidebar search finishes opening, using only --sample."""
import json, os, plistlib, signal, subprocess as sp, sys, tempfile, time
from pathlib import Path
import gi
gi.require_version('Atspi', '2.0')
from gi.repository import Atspi, Gio, GLib

exe, out = (Path(arg).resolve(strict=True) for arg in sys.argv[1:])
events = out/'events.jsonl'

def log(event, **details):
    row = json.dumps(dict(event=event, time=time.time(), **details))
    with events.open('a') as f:
        print(row, file=f)
    print(row, flush=True)

def run(*args, optional=False):
    p = sp.run(args, timeout=9, capture_output=True, text=True)
    if p.returncode and not optional:
        raise RuntimeError(args[0]+' failed')
    return p.stdout.strip()

def wait(check, why, timeout=9):
    stop = time.monotonic()+timeout
    while time.monotonic()<stop:
        for _ in range(32):
            if not GLib.MainContext.default().iteration(False):
                break
        try:
            if value := check():
                return value
        except GLib.Error:
            pass
        time.sleep(.095)
    raise RuntimeError(why)

def walk(node):
    yield node
    for i in range(node.get_child_count()):
        if child := node.get_child_at_index(i):
            yield from walk(child)

def tree(pid):
    d = Atspi.get_desktop(0)
    for i in range(d.get_child_count()):
        app = d.get_child_at_index(i)
        if not app or app.get_process_id()!=pid:
            continue
        app.clear_cache()
        for n in walk(app):
            role = n.get_role_name()
            if role not in ('entry','radio button','page tab list','push button'):
                continue
            n.clear_cache()
            states = n.get_state_set()
            component = n.get_component_iface()
            rect = component.get_extents(Atspi.CoordType.WINDOW) if component else None
            yield dict(name=n.get_name() or '', role=role,
                       focus=states.contains(Atspi.StateType.FOCUSED),
                       checked=states.contains(Atspi.StateType.CHECKED),
                       selected=states.contains(Atspi.StateType.SELECTED),
                       box=[rect.x,rect.y,rect.width,rect.height] if rect else [0]*4)
        return

def window(pid):
    ids=run('xdotool','search','--onlyvisible','--name','^Telegram',optional=True).split()
    if len(ids)==1 and run('xdotool','getwindowpid',ids[0],optional=True) in ('',str(pid)):
        return ids[0]

def press(w,key):
    if run('xdotool','getactivewindow')!=w:
        raise RuntimeError('sample window lost focus')
    log('key',key=key)
    run('xdotool','key','--delay','80',key)

def observe(pid,w,label,previous=None):
    """Wait for a changed, stable radio selection. Never infer it from focus or key order."""
    current, since, latest = None, 0, []
    def read():
        nonlocal current, since, latest
        latest=list(tree(pid))
        group=[n for n in latest if n['role']=='page tab list' and n['name']=='Search Filters']
        fields=[n for n in latest if n['role']=='entry' and n['focus'] and n['name'].startswith('Search')]
        buttons=[n for n in latest if n['role']=='radio button']
        # The list includes clipped radio buttons. Keep them to test wrap-around.
        order=[n['name'] for n in buttons]
        active=[n for n in buttons if n['checked'] or n['selected']]
        if len(group)!=1 or len(fields)!=1 or len(order)<3 or len(active)!=1 or len(set(order))!=len(order):
            current=None
            return
        selected=active[0]['name']
        if (order,selected)!=current:
            current,since=(order,selected),time.monotonic()
        elif selected!=previous and time.monotonic()-since>.50 and min(active[0]['box'][2:])>0:
            return current
    try:
        order,selected=wait(read,'no stable checked search filter at '+label)
    finally:
        (out/(label+'.json')).write_text(json.dumps(latest,indent=2))
        run('import','-silent','-window',w,str(out/(label+'.png')))
    log('filter',label=label,selected=selected,index=order.index(selected),order=order)
    return order,selected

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
    log('idle',case=case,stage=stage,seconds=round(elapsed,3),ticks=final-ticks,hz=hz,
           pct_one_core=round(100*(final-ticks)/hz/elapsed,3),rss_mib=round(rss/2**20,2))

def measure(pid,w):
    stage=os.environ['PHASE']
    assert stage in ('before','after')
    wait(lambda:any(n['name'].startswith('Lab Channel,') for n in tree(pid)),'missing sample chat list',15)
    press(w,'Tab')  # Enter Search once, then let its own keyboard handlers attach.
    order,current=observe(pid,w,'opened')
    if order[0]!=current or current!='Chats' or order[-1]!='Files':
        raise RuntimeError('unexpected sample filters')
    cpu(pid,stage,'initial',10)
    moves=[]
    for i,key in enumerate(('Tab','shift+Tab','shift+Tab','Tab')):
        press(w,key)
        names,actual=observe(pid,w,str(i)+'-'+key,current)
        if names!=order:
            raise RuntimeError('filter list changed during observation')
        delta=(order.index(actual)-order.index(current))%len(order)
        direction={1:'forward',len(order)-1:'backward'}.get(delta,'other')
        log('transition',key=key,source=current,actual=actual,direction=direction)
        current=actual
        moves.append(direction)
    expected=['forward','forward','forward','forward'] if stage=='before' else ['forward','backward','backward','forward']
    log('result',phase=stage,expected=expected,actual=moves,match=moves==expected)
    cpu(pid,stage,'settled',10)
    if moves!=expected: raise RuntimeError('unexpected key direction')
    if stage=='after' and current!='Chats': raise RuntimeError('did not wrap back to Chats')

def sample(root):
    (root/'sample').mkdir()
    env={k:v for k,v in os.environ.items() if not k.startswith(('TG_','LOOM_'))}
    env.update(HOME=str(root),TG_ISOLATED_PROFILE='filter-tab',TG_OFFLINE_SEED_MESSAGES='1',
               TG_OFFLINE_SEED_ONLINE='1',LC_ALL='C.UTF-8',XDG_CONFIG_HOME=str(root/'.config'),
               XDG_CACHE_HOME=str(root/'.cache'),XDG_DATA_HOME=str(root/'.local/share'),
               LD_LIBRARY_PATH=str(exe.parent)+(':'+env['LD_LIBRARY_PATH'] if env.get('LD_LIBRARY_PATH') else ''))
    args=[str(exe),'--sample',str(root/'sample'),'--root',str(root/'data'),'--day','--size','1160,800']
    sp.run(args+['--open','settings.skins','--wait','8','--tap','tdesktop','--wait','6',
                 '--tree',str(root/'setup.json'),'--shot',str(root/'setup.png')],
           env=env,stdout=sp.DEVNULL,stderr=sp.DEVNULL,check=True,timeout=100)
    if not any(k.endswith('.selected') and 'Skins.' in k and v=='tdesktop'
               for p in (root/'.config').glob('*.plist') for k,v in plistlib.loads(p.read_bytes()).items()):
        raise RuntimeError('Desktop skin unavailable')
    bus=Gio.bus_get_sync(Gio.BusType.SESSION)
    for key,value in [('ScreenReaderEnabled',False),('IsEnabled',True)]:
        bus.call_sync('org.a11y.Bus','/org/a11y/bus','org.freedesktop.DBus.Properties','Set',
                      GLib.Variant('(ssv)',('org.a11y.Status',key,GLib.Variant('b',value))),None,0,-1,None)
    Atspi.init()
    sink=root/'app.log'
    with sink.open('wb') as f:
        proc=sp.Popen(args,env=env,stdout=f,stderr=f,start_new_session=True)
    try:
        w=wait(lambda:window(proc.pid),'missing Telegram window',55)
        run('xdotool','windowactivate','--sync',w)
        ready=wait(lambda:next((s for s in sink.read_text(errors='replace').splitlines() if 'Loom user prelude:' in s),None),
                   'warm-up did not finish',110)
        log('ready',skin='tdesktop',summary=ready.split('Loom user prelude:')[-1])
        time.sleep(1)
        measure(proc.pid,w)
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid,signal.SIGTERM)
            try:
                proc.wait(4)
            except sp.TimeoutExpired:
                os.killpg(proc.pid,signal.SIGKILL)
                proc.wait()
        Atspi.exit()

if __name__=='__main__':
    wm=sp.Popen(['openbox','--sm-disable'],stdout=sp.DEVNULL,stderr=sp.DEVNULL)
    try:
        with tempfile.TemporaryDirectory() as h:
            sample(Path(h))
    finally:
        wm.terminate()
        wm.wait(5)
