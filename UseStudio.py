#!/usr/bin/python3
from pathlib import Path
import argparse,contextlib,hashlib,json,os,signal,subprocess as sp,sys,tempfile,time
import Session as h

def start(spec,launcher):
    launcher.SEED=Path(spec["seed"])
    profile,home,peer,env=launcher.isolated(argparse.Namespace(channel=False,count=6,night=spec["night"],action="check"),0)
    env.update(LD_LIBRARY_PATH=str(Path(spec["app"]).parent), TG_RUST_UI_FALLBACK=str(Path.home()/"fallback.log"))
    cmd=launcher.desktop_command(spec["app"],home,profile,peer,spec["night"])
    i=cmd.index("chat.screen")
    cmd[i:i+3]=["settings.root"]
    h.check("--sample" in cmd and env["TG_OFFLINE_SEED_STRESS_RATE"]=="0","not an offline sample")
    return env,cmd

def actions(pid):
    for _ in range(64):
        if not h.GLib.MainContext.default().iteration(False): break
    nodes=[]
    def visit(node,depth=0):
        if depth>40 or len(nodes)>2400: raise ValueError("unexpected tree size")
        name,role=(node.get_name() or "").strip(),node.get_role_name()
        action=node.get_action_iface()
        verbs=[h.Atspi.Action.get_action_name(action,j) for j in range(h.Atspi.Action.get_n_actions(action))] if action else []
        comp=node.get_component_iface()
        bounds=None
        if comp:
            rect=comp.get_extents(h.Atspi.CoordType.WINDOW)
            if rect.width>0 and rect.height>0:
                bounds=[rect.x,rect.y,rect.width,rect.height]
        if name or verbs: nodes.append((dict(role=role,name=name[:90],verbs=verbs,frame=bounds),node))
        for i in range(node.get_child_count()):
            child=node.get_child_at_index(i)
            if child: visit(child,depth+1)
    root=h.Atspi.get_desktop(0)
    for i in range(root.get_child_count()):
        app=root.get_child_at_index(i)
        if app and app.get_process_id()==pid:
            app.clear_cache()
            visit(app)
    return nodes

def live(spec,launcher,out,result):
    env,cmd=start(spec,launcher)
    log=Path.home()/"window.log"
    with h.process(["openbox","--sm-disable"]):
        h.wait_until(lambda:"window id #" in h.command("xprop","-root","_NET_SUPPORTING_WM_CHECK"),"missing WM")
        h.enable()
        with log.open("wb") as stream,h.process(cmd,env,stream) as child:
            win=h.Window(child.pid)
            def verify():
                h.verify(child,cmd)
                h.check(h.command('xdotool','getwindowpid',win.wid)==str(child.pid),"unexpected X11 owner")
            def inspect():
                verify()
                try: return actions(child.pid)
                except h.GLib.Error: return []
            def snapshot(label,delay=1.6):
                time.sleep(delay)
                def rendered():
                    nodes=inspect()
                    def visible(name,width):
                        return any(n['name']==name and n['frame'] and n['frame'][2]>=width for n,_ in nodes)
                    if label in ('card','ready'):
                        return nodes if visible('Color',30) and visible('Share',40) and visible('Close',40) else []
                    if label in ('color','emoji','gift'):
                        return nodes if visible('QR Code',250) and visible('Color',44) and visible('Close',40) else []
                    if label in ('settings','returned'):return nodes if visible('QR Code',28) else []
                    return nodes or [(dict(name='no named controls'),None)]
                nodes=h.wait_until(rendered,'incomplete panel '+label,24)
                if label in ('card','ready','color','gift','emoji'):
                    time.sleep(1.3)
                    nodes=inspect()
                verify()
                win.snapshot(out/(label+".png"))
                data=[n for n,_ in nodes]
                (out/(label+".json")).write_text(json.dumps(data,ensure_ascii=False))
                result["screens"][label]=dict(elements=len(data),qr=[x["name"] for x in data if x["name"] in ("Gift","Emoji","Color","Browse Gifts","No gifts yet","QR Code","Close","Share","Colors","COLORS")])
                print(label,result["screens"][label],flush=True)
                return nodes
            def button(name):
                def locate():
                    candidates=[]
                    for data,ref in inspect():
                        if data['name'].casefold()!=name.casefold() or data['role'] not in ("push button","radio button","toggle button","page tab","button","tab","menu item","check menu item"): continue
                        if data['frame'] and data['verbs']: candidates.append((data,ref))
                    return candidates[0] if len(candidates)==1 else None
                data,ref=h.wait_until(locate,'missing unique AT-SPI button '+name,7)
                for verb in ("click","press","activate","toggle","select"):
                    if data['verbs'].count(verb)==1:
                        verify()
                        ok=h.Atspi.Action.do_action(ref.get_action_iface(),data['verbs'].index(verb))
                        result["actions"].append(dict(name=name,role=data["role"],action=verb,accepted=bool(ok)))
                        h.check(ok,"action failed "+name)
                        return
                raise RuntimeError("no named action "+name)
            h.wait_until(lambda: b"OfflineAccountSeed: switched" in log.read_bytes(),"sample account",65)
            try:
                snapshot("settings",3)
                button("QR Code")
                nodes=snapshot("card",3.1)
                h.check(all(any(d['name']==n for d,_ in nodes) for n in ('Emoji','Gift','Color')),"missing card tabs")
                def focus_names():
                    return [d['name'] for d,obj in inspect() if obj.get_state_set().contains(h.Atspi.StateType.FOCUSED)]
                def key(name):
                    verify()
                    h.check(h.command('xdotool','getwindowfocus')==str(win.wid),"expected test window")
                    h.command("xdotool","key","--clearmodifiers",name)
                    time.sleep(.5)
                matches=[obj for d,obj in nodes if d["name"]=="Share" and d['verbs']]
                h.check(len(matches)==1,"share missing")
                tried=[focus_names()]
                try: grabbed=matches[0].get_component_iface().grab_focus()
                except Exception as e: grabbed=str(e)
                time.sleep(.5)
                tried.append(focus_names())
                for step in range(14):
                    if tried[-1]==["Share"]:break
                    key("Tab")
                    tried.append(focus_names())
                result['focus']=dict(grab=str(grabbed),order=tried)
                print("Focus attempt",result['focus'],flush=True)
                if tried[-1]!=['Share']:
                    snapshot("unfocused",.1)
                    raise RuntimeError("Share never received focus")
                snapshot('focused',.1)
                key('Return' if spec['night'] else 'space')
                menu=snapshot("menu",1.3)
                print("Menu",[(d['name'],d['role'],d['verbs']) for d,_ in menu][:21],flush=True)
                print('Sample windows',h.command('xdotool','search','--onlyvisible','--pid',str(child.pid)),flush=True)
                h.check(set(["Copy Image","Share","Copy Link","Save Image"])<={d['name'] for d,_ in menu},'missing choice in share menu')
                old=sp.run(["xclip","-selection","clipboard","-t","TARGETS","-o"],capture_output=True,timeout=4)
                h.check(b"image/png" not in old.stdout,"unexpected image before copying")
                button("Copy Image")
                time.sleep(8)
                pick=sp.run(["xclip","-selection","clipboard","-t","TARGETS","-o"],capture_output=True,timeout=4)
                result["copy"]=pick.stdout.decode(errors="replace").splitlines()
                print("Selection types",result["copy"],flush=True)
                if 'image/png' in result['copy']:
                    data=sp.run(['xclip','-selection','clipboard','-t','image/png','-o'],capture_output=True,check=True,timeout=8).stdout
                    h.check(data.startswith(bytes.fromhex('89504e470d0a1a0a')), 'expected png data')
                    (out/'copied.png').write_bytes(data)
                    result['imageSHA']=hashlib.sha256(data).hexdigest()
                snapshot("selected",.2)
                verify()
                side=Path(spec['out']).parent.name
                h.check(side in ('before','after'),"unexpected side")
                h.check((side=='before')==('image/png' in result['copy']), 'copied placeholder should be possible only before the guard')
                for name in ('Color','Emoji','Gift'):
                    button(name)
                    nodes=snapshot(name.lower(),3)
                    h.check(any(d["name"]==name and d["role"] in ("radio button","push button","toggle button","tab","page tab") for d,_ in nodes),"tab failed "+name)
                    if name=="Gift": h.check(any(d["name"]=="Browse Gifts" for d,_ in nodes),"missing empty state")
                button("Close")
                nodes=snapshot("returned",2)
                h.check(any(d["name"]=="QR Code" for d,_ in nodes),"settings did not return")
                verify()
            except Exception:
                with contextlib.suppress(Exception): snapshot("failure",.1)
                raise
            finally:
                fallback=Path.home()/"fallback.log"
                result["fallbacks"]=len(fallback.read_bytes().splitlines()) if fallback.exists() else 0
                result["logs"]={s:log.read_bytes().lower().count(s.encode()) for s in ("missing color", "missing icon","assertion failed", "fatal error","qr.studio")}

def built_in(spec,launcher,out,result):
    for key,steps in (("settings",()),("card",("account-qr-code",))):
        env,cmd=start(spec,launcher)
        target=out/("tree-"+key+".json")
        cmd+=["--size","1000x860","--wait","9"]
        for name in steps: cmd+=["--tap",name,"--wait","5"]
        cmd+=["--shot",str(out/("tree-"+key+".png")),"--tree",str(target)]
        resultfile=sp.run(cmd,env=env,capture_output=True,timeout=85)
        nodes=json.loads(target.read_text()) if target.exists() else []
        ids=[n.get("id") for n in nodes if n.get("id")]
        entry=dict(returncode=resultfile.returncode,count=len(nodes),controls=[i for i in ids if i.startswith(('account-qr','tab-','sheet','share','card','browse-gifts','gifts-empty','colors-tab','emoji-picker','code','stage','toast'))])
        result["trees"][key]=entry
        print("CLI",key,entry,flush=True)
        h.check(resultfile.returncode==0 and "account-qr-code" in ids,"missing settings tree")
        if key=="card": h.check(all(i in ids for i in ["card","tab-color","tab-emoji","tab-gift","share","close"]),"missing card controls")

def one(spec):
    os.environ["STRESS_CHAT_CACHE"]=str(Path.home())
    launcher=h.load_tools(spec["source"])
    out=Path(spec["out"])
    out.mkdir()
    result=dict(night=spec["night"],screens={},actions=[],trees={},errors=[])
    for run in (built_in,live):
        try: run(spec,launcher,out,result)
        except Exception as error:
            print("Probe",run.__name__,type(error).__name__,str(error)[:160],flush=True)
            result['errors'].append((run.__name__,type(error).__name__,str(error)[:200]))
    (out/"observed.json").write_text(json.dumps(result,indent=2))
    (Path.home()/"sample.json").write_text(json.dumps(result))

def main():
    source,binary,dest=(Path(p).resolve() for p in sys.argv[1:4])
    launcher=h.load_tools(source)
    dest.mkdir(parents=True)
    failed=[]
    with tempfile.TemporaryDirectory(prefix="app-sample-") as root:
        seed=Path(root)/"input"
        launcher.fixtures.prepare(seed,launcher.fixtures.history(6,only=("text",)))
        for name in ("day","night"):
            home=Path(root)/("run-"+name)
            home.mkdir(mode=0o700)
            spec=dict(night=name=="night",source=str(source),app=str(binary),seed=str(seed),out=str(dest/name))
            h.SCRIPT=Path(__file__).resolve()
            try:
                result=h.run_one(home,spec)
                if result['errors']: failed.append((name,result['errors']))
            except Exception as error: failed.append((name,str(error)[:240]))
    h.check(not failed,f"Review {failed}")

if __name__=="__main__":
    os.umask(0o077)
    h.offline()
    if sys.argv[1]=="--one": one(json.loads(sys.argv[2]))
    else: main()

