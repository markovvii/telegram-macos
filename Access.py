#!/usr/bin/python3
"""Use the named AT-SPI actions of the disposable process or the app's documented element IDs."""
from pathlib import Path
import argparse,json,os,subprocess as sp,sys,tempfile,time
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


SIZE=(1000,860)
SCRIPT=Path(__file__).resolve()

def base(spec,cache):
    h.check(cache==Path.home() and cache.name.startswith("run-"),"isolated test HOME required")
    os.environ["STRESS_CHAT_CACHE"]=str(cache)
    return start(spec,h.load_tools(spec["source"]))


def enable():
    if not hasattr(h,"Atspi"):
        h.enable()


class Controls:
    roles={"push button","radio button","toggle button","page tab","button","tab","menu item","check menu item"}

    def __init__(self,child,cmd,win,report):
        self.child,self.cmd,self.win,self.report=child,cmd,win,report
        self.verify()

    def verify(self):
        h.verify(self.child,self.cmd)
        h.check(h.command("xdotool","getwindowpid",self.win.wid)==str(self.child.pid),"unexpected X11 owner")

    def inspect(self):
        self.verify()
        try:
            return actions(self.child.pid)
        except h.GLib.Error:
            return []

    def find(self,name,width,action=False,timeout=18):
        def locate():
            candidates=[]
            for data,ref in self.inspect():
                if data["name"].casefold()!=name.casefold():
                    continue
                if action and (data["role"] not in self.roles or not data["verbs"]):
                    continue
                if data["frame"] and data["frame"][2]>=width:
                    candidates.append((data,ref))
            return candidates[0] if len(candidates)==1 else None
        return h.wait_until(locate,"missing unique AT-SPI control "+name,timeout)

    def press(self,name,width):
        data,ref=self.find(name,width,True)
        for verb in ("click","press","activate","toggle","select"):
            if data["verbs"].count(verb)==1:
                self.verify()
                ok=h.Atspi.Action.do_action(ref.get_action_iface(),data["verbs"].index(verb))
                self.report.setdefault("actions",[]).append(dict(name=name,role=data["role"],action=verb,
                                                                 frame=data["frame"],accepted=bool(ok)))
                h.check(ok,"action failed "+name)
                return
        raise RuntimeError("no named action "+name)

    def scroll_to_button(self):
        # Some Linux backends expose ScrollTo, others only permit scrolling through the native CLI.
        event=self.report.setdefault("scroll",{})
        try:
            data,ref=self.find("Browse Gifts",50,False,4)
            event["before"]=data["frame"]
            self.verify()
            event["accepted"]=bool(ref.get_component_iface().scroll_to(h.Atspi.ScrollType.ANYWHERE))
            time.sleep(2)
            data,_=self.find("Browse Gifts",50,False,4)
            event["after"]=data["frame"]
            return event["accepted"] and event["before"]!=event["after"]
        except (h.GLib.Error,AttributeError,RuntimeError,TypeError) as err:
            event["unavailable"]=type(err).__name__
            return False


def tree(spec, cache, out, steps, name):
    env, cmd = base(spec, cache)
    shot, elements = out / (name + ".png"), cache / (name + ".json")
    done = sp.run(cmd + ["--size", f"{SIZE[0]}x{SIZE[1]}"] + steps + ["--shot", str(shot), "--tree", str(elements)], env=env, capture_output=True, text=True, timeout=120)
    items = json.loads(elements.read_text()) if elements.exists() else []
    print(name, "exit", done.returncode, "elements", len(items), flush=True)
    if not items:
        print("\n".join(l[:200] for l in done.stderr.splitlines()[-8:]))
    h.check(done.returncode==0 and items,"empty or failed tree "+name)
    return items


def main():
    source, binary, dest = (Path(p).resolve() for p in sys.argv[1:4])
    launcher = h.load_tools(source)
    dest.mkdir(parents=True)
    failed = []
    with tempfile.TemporaryDirectory(prefix="qr-sample-") as root:
        seed = Path(root) / "input"
        launcher.fixtures.prepare(seed, launcher.fixtures.history(6, only=("text",)))
        for i, name in enumerate(sys.argv[4:]):
            home = Path(root) / f"run-{i}"
            home.mkdir(mode=0o700)
            spec = dict(night="night" in name, source=str(source), app=str(binary), seed=str(seed), out=str(dest / name))
            h.SCRIPT = SCRIPT
            try:
                print(name, h.run_one(home, spec), flush=True)
            except Exception as error:
                print(name, "failed", error, flush=True)
                failed.append(name)
    h.check(not failed, f"Failed {failed}")


