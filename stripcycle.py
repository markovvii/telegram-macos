"""Test both search filter cycles in a real, isolated Linux Telegram --sample window."""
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
            n.clear_cache()
            role = n.get_role_name()
            states = n.get_state_set()
            if role not in ('entry','radio button','page tab list','push button') and not states.contains(Atspi.StateType.FOCUSED):
                continue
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

ORDER = ['Chats', 'Channels', 'Apps', 'Posts', 'Photos', 'Videos',
         'Links', 'Music', 'Voice', 'GIFs', 'Files']

def expected_cycle(stage,key):
    # The unmodified pager visits three hashtag pages absent from this strip.
    # None describes the radio buttons, and does not infer a hidden page ID.
    order = ORDER + ([None]*3 if stage=='before' else [])
    direction = -1 if stage=='after' and key=='shift+Tab' else 1
    start = order.index('Channels')
    return [order[(start+step*direction)%len(order)] for step in range(1,len(order)+1)]

def sample_state(nodes):
    groups=[n for n in nodes if n['role']=='page tab list' and n['name']=='Search Filters']
    entries=[n for n in nodes if n['role']=='entry']
    focused=[[n['role'],n['name']] for n in nodes if n['focus']]
    search=[n for n in entries if n['name'].startswith('Search')]
    focus=(len(search)==1 and search[0]['focus'] and sum(n['focus'] for n in entries)==1)
    # The fresh profile now also contains theme choices and a separate bottom tab bar.
    # Take the entire contiguous control group following Search Filters, including offscreen tabs.
    buttons=[]
    if len(groups)==1:
        for node in nodes[nodes.index(groups[0])+1:]:
            if node['role']!='radio button': break
            buttons.append(node)
    order=[n['name'] for n in buttons]
    active=[n for n in buttons if n['checked'] or n['selected']]
    valid=len(groups)==1 and order==ORDER and len(active)<=1
    checked=[n['name'] for n in active]
    return dict(valid=valid,group=groups[0]['box'] if len(groups)==1 else None,
                order=order,checked=checked,box=active[0]['box'] if len(active)==1 else None,
                entries=[[n['name'],n['focus']] for n in entries],focused=focused,focus=focus)

def observe(pid,w,label):
    started=time.monotonic()
    current,since,count=None,started,0
    reads,latest=[],[]

    def read():
        nonlocal current,since,count,latest
        try:
            latest=list(tree(pid))
            state=sample_state(latest)
        except GLib.Error:
            state=dict(valid=False,focus=False,unavailable=True)
        now=time.monotonic()
        reads.append(dict(ms=round(1000*(now-started)),**state))
        if not state['valid'] or not state['focus']:
            current,count=None,0
            return
        if state!=current:
            current,since,count=state,now,1
        else:
            count+=1
        # The entry can briefly disappear while the AT-SPI tree is rebuilt.
        # Save every read. Only a fresh uninterrupted run establishes focus.
        if count>=4 and now-since>=.65 and now-started>=(.85 if state['checked'] else 1.10):
            return state,round(1000*(now-since))

    try:
        state,stable_ms=wait(read,'no stable Search focus and filter strip at '+label,
                             10 if label=='opened' else 5)
    finally:
        (out/(label+'.json')).write_text(json.dumps(latest,indent=2))
        (out/(label+'.reads.json')).write_text(json.dumps(reads,indent=2))
        if window(pid)==w and run('xdotool','getactivewindow',optional=True)==w:
            run('import','-silent','-window',w,str(out/(label+'.png')))
    if window(pid)!=w or run('xdotool','getactivewindow')!=w:
        raise RuntimeError('sample window lost foreground at '+label)
    selected=next(iter(state['checked']),None)
    box=state['box']
    if label in ('0-Tab','1-shift+Tab'):
        # Public detail includes only the search field and its filter strip.
        x,y,width,height=state['group']
        if x!=0 or min(y,width,height)<=0 or width>600 or y+height>200:
            raise RuntimeError('unexpected search strip bounds')
        (out/'public').mkdir(exist_ok=True)
        run('convert',str(out/(label+'.png')),'-crop',f'{width}x{y+height}+0+0',
            '+repage','-strip',str(out/'public'/(label+'.png')))
    row=dict(label=label, selected=selected, order=state['order'],focus=state['focus'],
             box=box, visible=box is not None and min(box[2:])>0,
             stable_ms=stable_ms, stable_reads=count, samples=len(reads),
             no_focus_read_ms=[r['ms'] for r in reads if not r['focus']],
             incomplete_read_ms=[r['ms'] for r in reads if not r['valid']])
    log('filter',**row)
    return row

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
    if stage not in ('before','after'):
        raise RuntimeError('PHASE must be before or after')
    wait(lambda:any(n['name'].startswith('Lab Channel,') for n in tree(pid)),'missing sample chat list',15)
    press(w,'Tab')
    first=observe(pid,w,'opened')
    if first['selected']!='Chats' or not first['visible']:
        raise RuntimeError('expected Chats at open')
    press(w,'Tab')
    cpu(pid,stage,'initial',10)
    anchor=observe(pid,w,'0-Tab')
    if anchor['selected']!='Channels' or not anchor['visible']:
        raise RuntimeError('expected Channels after Tab')

    # Start and finish both cycles on Channels. The very first Shift+Tab now
    # directly compares Apps on the original client with Chats on the fix.
    results=[]
    previous='Channels'
    for key in ('shift+Tab','Tab'):
        expected=expected_cycle(stage,key)
        sequence=[]
        for i in range(1,len(expected)+1):
            label=f'{i}-shift+Tab' if key=='shift+Tab' else f'tab-{i:02}'
            press(w,key)
            step=observe(pid,w,label)
            log('transition',key=key,source=previous,actual=step['selected'],label=label)
            previous=step['selected']
            sequence.append(step)
        actual=[r['selected'] for r in sequence]
        clipped=[r['label'] for r in sequence if r['selected'] and not r['visible']]
        result=dict(phase=stage,key=key,anchor='Channels',expected=expected,actual=actual,
                    no_checked=[r['label'] for r in sequence if r['selected'] is None],
                    transient_focus_reads={r['label']:r['no_focus_read_ms'] for r in sequence if r['no_focus_read_ms']},
                    settled_focus=all(r['focus'] for r in sequence),checked_offscreen=clipped,
                    match=actual==expected and all(r['focus'] for r in sequence) and not clipped)
        log('cycle',**result)
        results.append(result)
        (out/'cycles.json').write_text(json.dumps(results,indent=2))
    passed=all(r['match'] for r in results)
    if previous=='Channels':
        cpu(pid,stage,'settled',10)
    log('result',phase=stage,match=passed,steps=sum(len(r['actual']) for r in results))
    if not passed:
        raise RuntimeError('unexpected search filter cycle. See cycles.json')

def sample(root):
    (root/'sample').mkdir()
    env={k:v for k,v in os.environ.items() if not k.startswith(('TG_','LOOM_'))}
    env.update(HOME=str(root),TG_ISOLATED_PROFILE='filter-tab',TG_OFFLINE_SEED_MESSAGES='1',
               TG_OFFLINE_SEED_ONLINE='1',LC_ALL='C.UTF-8',XDG_CONFIG_HOME=str(root/'.config'),
               XDG_CACHE_HOME=str(root/'.cache'),XDG_DATA_HOME=str(root/'.local/share'),
               LD_LIBRARY_PATH=str(exe.parent)+(':'+env['LD_LIBRARY_PATH'] if env.get('LD_LIBRARY_PATH') else ''))
    args=[str(exe),'--sample',str(root/'sample'),'--root',str(root/'data'),'--day','--size','1160,800']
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
        wait(lambda:any(n['name'].startswith('Lab Channel,') and n['box'][2]>0 for n in tree(proc.pid)), 'sample chat list did not finish loading', 70)
        log('ready',skin='fresh profile default',bootstrap='visible Lab Channel')
        run('import','-silent','-window',w,str(out/'seed.png'))
        time.sleep(1)
        measure(proc.pid,w)
    except Exception as error:
        log('failure',error=str(error))
        if proc.poll() is None and (active:=window(proc.pid)):
            run('import','-silent','-window',active,str(out/'failure.png'),optional=True)
            (out/'failure.json').write_text(json.dumps(list(tree(proc.pid))))
        raise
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
