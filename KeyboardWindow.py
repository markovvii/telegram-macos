#!/usr/bin/python3
import argparse, sys, os, subprocess, json, time, tempfile
from pathlib import Path
import ListEnd as base
from ListEnd import cap, check, panel
cap.SCRIPT=Path(__file__).resolve()

def experiment(child,cmd,win,out,info):
    start=time.monotonic()
    def shot(label,delay):
        time.sleep(delay)
        cap.verify(child,cmd)
        panel.active(win)
        nodes=[]
        try: nodes=base.tree(child.pid)
        except panel.GLib.Error: pass
        win.snapshot(out/(label+'.png'))
        d=base.inspect(nodes)
        panel.save(out/(label+'.json'),dict(data=d,nodes=nodes))
        info[label]={"n":len(nodes),"frames":d["frames"],"titles":d["titles"],"headers":d["headers"],
                     "band":d["band"],"clear":d["unobstructed"],"t":round(time.monotonic()-start,2)}
    shot('initial',3.3)
    for name,key in [('end','End'),('home','Home'),('again','End'),('opened','Return')]:
        cap.verify(child,cmd)
        panel.active(win)
        subprocess.run(["xdotool","key","--clearmodifiers",key],check=True,timeout=5)
        shot(name,1.8 if name!='opened' else 3.2)

def run():
    source,app,out=map(lambda a:Path(a).resolve(),sys.argv[1:4])
    fixtures=base.tools(source).fixtures
    out.mkdir()
    with tempfile.TemporaryDirectory(prefix="keys-") as root:
        seed=Path(root)/"input"
        fixtures.media(seed)
        cases={}
        for name,strict,reader in [('normal','0',False),('strict','1',False),('reader','0',True),('readerStrict','1',True)]:
            home=Path(root)/("run-"+name)
            home.mkdir(mode=0o700)
            try:
                result=cap.run_one(home,dict(case=name,app=str(app),source=str(source),seed=str(seed),
                    out=str(out/name),chats=100,strict=strict,reader=reader))
            except Exception as e:result=dict(errors=[str(e)[:160]])
            cases[name]=result
            panel.save(out/'summary.json',cases)
            print(name,result.get('errors'),[result.get(i,{}).get('n') for i in ['initial','end','opened']])
        check(any('opened' in v and not v['errors'] for v in cases.values()),'no working sequence')

if __name__=="__main__":
    os.umask(0o077)
    check(sys.platform=="linux" and os.getuid()!=0,'needs isolated runner')
    cap.offline()
    if sys.argv[1:2]==['--one']:
        spec=json.loads(sys.argv[2])
        base.experiment=experiment
        enable=panel.enable
        def reader_on():
            enable()
            from gi.repository import Gio,GLib
            bus=Gio.bus_get_sync(Gio.BusType.SESSION,None)
            bus.call_sync("org.a11y.Bus","/org/a11y/bus","org.freedesktop.DBus.Properties","Set",
                GLib.Variant("(ssv)",("org.a11y.Status","ScreenReaderEnabled",GLib.Variant("b",True))),
                None,0,3500,None)
        if spec['reader']:panel.enable=reader_on
        base.one(spec)
    else:run()
