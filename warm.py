"""Replay a warmed Desktop channel menu with no AT-SPI during measurements."""
import contextlib, json, os, plistlib, signal, subprocess as sp, sys, tempfile, time
from pathlib import Path

import re
from collections import Counter

CHANNEL = "Lab Channel"
night = os.environ.get('THEME')=='night'

def record(event,**values):
    row=dict(at=time.time_ns()//1000, event=event, **values)
    with events.open('a') as f:print(json.dumps(row),file=f)
    print(json.dumps(row)[:680],flush=True)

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
    env.update(HOME=str(base), TG_ISOLATED_PROFILE='menu-warm',
               TG_OFFLINE_SEED_MESSAGES='1', TG_OFFLINE_SEED_ONLINE='1', LC_ALL='C.UTF-8',
               LD_LIBRARY_PATH=str(exe.parent)+(':'+env['LD_LIBRARY_PATH'] if env.get('LD_LIBRARY_PATH') else ''),
               XDG_CONFIG_HOME=str(base/'.config'), XDG_CACHE_HOME=str(base/'.cache'),
               XDG_DATA_HOME=str(base/'.local/share'))
    if case == "pin":
        env["TG_QA_MENU_EVENT"]="1"
    return env

def params(base):
    return [str(exe), '--sample', str(base/'sample'), '--root', str(base/'root'), '--night' if night else '--day', '--size', '1160,800']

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

TARGETS = ('open in window','archive','pin','mute','mark as unread','select chats','leave channel')
ROUTE = ('archive','pin','pin','archive','pin','mark as unread','select chats','mark as unread','select chats','mark as unread')
WARM = re.compile(r'Loom user prelude: (\d+) screens in ([0-9.]+) s .*?(\d+) failed,')
WIDTH, HEIGHT = 1160, 800

def active(w):
    if run('xdotool','getactivewindow') != w:
        raise RuntimeError('sample window lost focus')

def inject(w,sequence,delay=80):
    active(w)
    run('xdotool','key','--delay',str(delay),*sequence)

def wait_warm(proc,log):
    def logged():
        if proc.poll() is not None:
            raise RuntimeError('sample quit while warming')
        return WARM.search(log.read_text(errors='replace'))
    m=wait(logged,'missing Loom user prelude summary in '+log.name,110)
    record('warm',log=log.name,screens=int(m[1]),elapsed=float(m[2]),failed=int(m[3]))
    if int(m[1]) < 100 or int(m[3]):
        raise RuntimeError('incomplete skin warm-up')

def markers(log,plain):
    lines=log.read_text(errors='replace').splitlines()
    host=[v for v in lines if v.startswith(('QA-KEY ','QA-ROW ','QA-TAP '))]
    stages=[v for v in lines if v.startswith('QA-STAGE ')]
    record('markers',log=log.name,host=host,stage=stages)
    if plain and (not stages or any(not v.endswith('a11y=false') for v in stages)):
        raise RuntimeError('no verified accessibility-free sample')
    if case=='pin':
        if host!=['QA-KEY stage=true event=true host=true','QA-ROW secondary=true current=true']:
            raise RuntimeError('diagnostic event trace mismatch')
    elif host:
        raise RuntimeError('unexpected keyboard hooks in packaged build')

@contextlib.contextmanager
def client(base,mode):
    env=start_env(base)
    if mode=='plain':
        env.update(NO_AT_BRIDGE='1',LOOM_GPUI_DAMAGE='1',TG_MENU_COUNT='1')
        env.pop('AT_SPI_BUS_ADDRESS',None)
    log=out/(mode+'.txt')
    with log.open('wb') as f:
        proc=sp.Popen(params(base),env=env,stdout=f,stderr=sp.STDOUT,start_new_session=True)
    w=None
    try:
        w=wait(lambda:find_window(proc.pid),'no unique visible sample window',55)
        run('xdotool','windowactivate','--sync',w)
        run('xdotool','mousemove','--window',w,'1010','640')
        wait_warm(proc,log)
        time.sleep(1)
        active(w)
        record('window',mode=mode,geometry=run('xdotool','getwindowgeometry','--shell',w))
        yield proc.pid,w,log
    except Exception:
        if w and proc.poll() is None:
            with contextlib.suppress(Exception):
                shot(w,mode+'-failure')
        raise
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid,signal.SIGTERM)
            try:
                proc.wait(4)
            except sp.TimeoutExpired:
                os.killpg(proc.pid,signal.SIGKILL)
                proc.wait()
        record('exit',mode=mode,status=proc.returncode)

def labels_for(items):
    labels=[item['name'].strip().casefold().rstrip('….') for item in items]
    if labels != list(TARGETS):
        raise RuntimeError('missing or wrong channel menu rows '+repr(labels))
    boxes=[item['box'] for item in items]
    for x,y,w,h in boxes:
        if w<156 or h!=34 or x<0 or y<0 or x+w>WIDTH or y+h>HEIGHT:
            raise RuntimeError('expected warmed Desktop menu geometry '+repr(boxes))
    if any(b[1]!=a[1]+a[3] for a,b in zip(boxes[1:],boxes[2:])):
        raise RuntimeError('unskinned menu row gaps '+repr(boxes))
    return dict(zip(labels,items))

def rgb(w,name):
    shot(w,name)
    buf=sp.check_output(['convert',str(out/(name+'.png')),'-depth','8','rgb:-'],timeout=9)
    if len(buf)!=WIDTH*HEIGHT*3:
        raise RuntimeError('unexpected screenshot dimensions')
    return buf

def text_masks(buf,labels):
    # Restrict to the action titles. The left 49px contain moving Lottie artwork.
    masks={}
    for name,row in labels.items():
        x,y,w,h=row['box']
        masks[name]={k for j in range(y+5,y+h-5) for k in range(j*WIDTH+x+49,j*WIDTH+x+w-13)
                     if (max(buf[k*3],buf[k*3+1])>108 if night else buf[k*3+1]<155)}
    return masks

def similarities(masks,reference):
    return {name:round(2*len(pixels & masks[name])/max(1,len(pixels)+len(masks[name])),3)
            for name,pixels in reference.items()}

def hover_level(buf,row):
    # Modal background in the left gutter. Show Redraws tints white green
    # (224,248,234) or red (255,227,233). A selected row is about 13 darker.
    x,y,w,h=row['box']
    colors=Counter(tuple(buf[k:k+3]) for j in range(y+5,y+h-5)
                   for k in range(3*(j*WIDTH+x+4),3*(j*WIDTH+x+10),3))
    (r,g,b),_=colors.most_common(1)[0]
    return (b if night else (g+7 if g>r+8 else max(r,g,b)))

def confirm(w,name,labels,reference,expected=None,closed=False):
    deadline=time.monotonic()+4.5
    streak=0
    tries=0
    while True:
        buf=rgb(w,name)
        tries+=1
        scores=similarities(text_masks(buf,labels),reference)
        levels={k:hover_level(buf,v) for k,v in labels.items()}
        hot=([k for k,l in levels.items() if l>sorted(levels.values())[3]+7] if night else [k for k,l in levels.items() if l<249])
        valid=max(scores.values())<.64 if closed else (
            min(scores.values())>=.75 and (expected is None or hot==[expected]))
        streak=streak+1 if valid else 0
        if streak>=2 or time.monotonic()>deadline:
            ok=streak>=2
            record('visual',name=name,expected=expected,ok=ok,tries=tries,scores=scores,levels=levels,hot=hot)
            if not ok:
                raise RuntimeError('window did not reach expected visual state at '+name)
            return
        time.sleep(.095)

def calibrate(base):
    # A slow per-key scan can leave the asynchronous Search editor active.
    # Send the series at one cadence. Never press Menu on an unconfirmed row.
    for attempt,(seq,delay) in enumerate([(['shift+Tab']*7,45),(['shift+Tab']*7,12),
                                           (['Tab']*4+['shift+Tab'],55),(['shift+Tab']*7,80)]):
        mode='calibration-'+str(attempt)
        with client(base,mode) as (pid,w,log):
            wait(lambda:any(is_row(n,CHANNEL) for n in scan(pid)),'missing Lab Channel row',15)
            inject(w,seq,delay)
            time.sleep(.6)
            nodes=scan(pid)
            hit=focused(nodes,CHANNEL)
            record('navigation',mode=mode,sequence=seq,delay=delay,hit=hit,
                   focus=[n['name'] for n in nodes if n['focus']])
            shot(w,mode+'-focus')
            if not hit or focused(scan(pid),CHANNEL)!=hit:
                continue
            record('open-menu',mode=mode)
            inject(w,['Menu'])
            wait(lambda:popup(scan(pid)),'no channel menu in calibration',6)
            time.sleep(.7)
            rows=popup(scan(pid))
            record('popup',mode=mode,rows=rows)
            labels=labels_for(rows)
            if popup(scan(pid))!=rows:
                raise RuntimeError('unstable menu rows')
            masks=text_masks(rgb(w,'reference'),labels)
            if min(map(len,masks.values()))<10:
                raise RuntimeError('missing reference text '+str({n:len(v) for n,v in masks.items()}))
            markers(log,False)
            inject(w,['Escape'])
            wait(lambda:focused(scan(pid),CHANNEL)==hit,'channel focus not restored')
            record('targets',sequence=seq,delay=delay,labels=labels,peer=CHANNEL)
            return seq,delay,labels,masks
    raise RuntimeError('no confirmed Lab Channel focus, refusing to open another menu')

def replay(base,seq,delay,labels,masks):
    with client(base,'plain') as (pid,w,log):
        inject(w,seq,delay)
        time.sleep(.6)
        shot(w,'plain-focus')
        record('open-menu',mode='plain',sequence=seq,delay=delay)
        inject(w,['Menu'])
        time.sleep(.7)
        confirm(w,'plain-opened',labels,masks)
        markers(log,True)
        time.sleep(.6)
        record('settled',mode='plain')
        time.sleep(1.3)
        for i,name in enumerate(ROUTE):
            x,y,width,height=labels[name]['box']
            pos=[x+width//2+(12 if i and ROUTE[i-1]==name else 0),y+height//2]
            active(w)
            record('move',index=i,name=name,box=labels[name]['box'],point=pos)
            run('xdotool','mousemove','--window',w,*map(str,pos))
            # Use a fixed window without polling AT-SPI or capturing screenshots.
            time.sleep(.95)
            record('stop',index=i)
            confirm(w,'plain-'+str(i),labels,masks,name)
            time.sleep(.15)
        markers(log,True)
        inject(w,['Escape'])
        confirm(w,'plain-closed',labels,masks,closed=True)
        if os.environ.get('QA_STEP')=='before':
            preview(base,pid,w,log)

def preview(base,pid,w,log):
    import hashlib
    archive=exe.parent/'OfficialSkins'/'tdesktop.tgskin'
    old=archive.read_bytes()
    target=Path('app/skins/tdesktop/components/MenuRowFrame.loom')
    assert target.exists() and not target.is_symlink()
    original=target.read_text()
    key='"menu_select_messages": "select",'
    assert original.count(key)==1 and 'menu_select_multiple' not in original
    target.write_text(original.replace(key,key+' "menu_select_multiple": "select",'))
    fresh=wait(lambda: (v if (v:=archive.read_bytes())!=old else None),'skin packer did not publish the change',12)
    record('watch',before=hashlib.sha256(old).hexdigest(),after=hashlib.sha256(fresh).hexdigest(),pid=pid)
    time.sleep(3.0)
    active(w)
    inject(w,['Menu'])
    time.sleep(.8)
    shot(w,'preview')
    inject(w,['Escape'])
    record('preview',failures=[l[:180] for l in log.read_text(errors='replace').splitlines() if 'Loom skin preview' in l][:4])


def main():
    with tempfile.TemporaryDirectory() as h:
        base=Path(h)
        prepare(base)
        a11y(True)
        Atspi.init()
        try:
            targets=calibrate(base)
        finally:
            Atspi.exit()
            a11y(False)
        time.sleep(1.3)
        replay(base,*targets)
    record('complete',case=case,transitions=len(ROUTE))

if __name__=='__main__':
    import gi
    gi.require_version('Atspi','2.0')
    from gi.repository import Atspi, Gio, GLib
    exe=Path(sys.argv[1]).resolve(strict=True)
    out=Path(sys.argv[2]).resolve()
    case=sys.argv[3]
    if case not in ('pin','parent','merged') or exe.name!='Telegram':
        raise ValueError('usage: warm.py /path/Telegram output pin|parent|merged')
    out.mkdir(parents=True,exist_ok=True)
    events=out/'events.jsonl'
    if events.exists():
        raise RuntimeError('output directory already used')
    bus=Gio.bus_get_sync(Gio.BusType.SESSION)
    record('bundle',case=case,keyboard_hook=case=='pin',sample=True)
    wm=sp.Popen(['openbox','--sm-disable'],stdout=sp.DEVNULL,stderr=sp.DEVNULL)
    try:
        main()
    except Exception as e:
        record('failure',reason=str(e)[:460])
        raise
    finally:
        wm.terminate()
        wm.wait(5)
