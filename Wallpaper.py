#!/usr/bin/python3
"""Exercise the bundled, unmodified Linux sample over AT-SPI and X11."""
from pathlib import Path
import argparse, contextlib, json, os, re, subprocess as sp, sys, tempfile, time
import Session as h

HEX = "#DB3B8A"
LINK = "Chat Wallpaper"
TILE = "Wallpaper 2,"
GRADIENT = TILE + " Gradient"

def start(spec,launcher):
    launcher.SEED=Path(spec["seed"])
    profile,home,peer,env=launcher.isolated(argparse.Namespace(channel=False,count=6,night=spec["night"],action="check"),0)
    env.update(LD_LIBRARY_PATH=str(Path(spec["app"]).parent), TG_RUST_UI_FALLBACK=str(Path.home()/"fallback.log"))
    cmd=launcher.desktop_command(spec["app"],home,profile,peer,spec["night"])
    i=cmd.index("chat.screen")
    cmd[i:i+3]=["settings.appearance"]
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
        if name or verbs or role=="entry": nodes.append((dict(role=role,name=name[:90],verbs=verbs,frame=bounds),node))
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


def matching(nodes, name, verbs=False):
    found=[]
    for d, ref in nodes:
        if not d["frame"] or (verbs and not d["verbs"]): continue
        x,y,w,t=d["frame"]
        if x+w<=0 or y+t<=0 or x>=h.SIZE[0] or y>=h.SIZE[1]: continue
        text=d["name"].casefold()
        if text==name.casefold() or (name==TILE and text.startswith(name.casefold())):
            found.append((d,ref))
    if name=="Hex Color" and not found and not verbs:
        # Some builds expose only the text value as the entry name.
        fields=[(d,r) for d,r in nodes if d["role"]=="entry" and d["frame"]
                and re.fullmatch(r"(?:#?[a-fA-F0-9]{6})?",d["name"])]
        if len(fields)==1 and swatches(nodes): return fields
    return found


def swatches(nodes):
    colors=[]
    for d,_ in nodes:
        if not d['frame']: continue
        match=re.fullmatch(r'Color,\s*(#[0-9a-f]{6})(?:,\s*Selected)?',d['name'],re.I)
        if match: colors.append((d['frame'][0],match[1].upper()))
    return [c for x,c in sorted(colors)]


class Driver:
    def __init__(self, child, cmd, out, result):
        self.child,self.cmd,self.out,self.result=child,cmd,out,result
        self.win=h.Window(child.pid)

    def verify(self):
        h.verify(self.child,self.cmd)
        h.check(h.command("xdotool","getwindowpid",self.win.wid)==str(self.child.pid),
                "Lost the sample window")

    def read(self):
        self.verify()
        try: return actions(self.child.pid)
        except h.GLib.Error: return []

    def decoder(self,key):
        if not self.result.get("extended"): return
        import psutil
        binary=Path(self.cmd[0]).resolve().with_name("ImageDecodeService")
        for proc in psutil.Process(self.child.pid).children():
            try:
                if proc.ppid()==self.child.pid and proc.cmdline()==[str(binary)] and proc.status()!=psutil.STATUS_ZOMBIE:
                    self.result.setdefault("decoder",[]).append(key)
                    return
            except (psutil.NoSuchProcess,psutil.AccessDenied):
                pass

    def turn(self,prefix):
        from PIL import Image,ImageChops
        self.press("Rotate")
        self.snapshot(prefix+"-rotated","Rotate","Color","Apply",absent=("Hex Color",))
        with Image.open(self.out/(prefix+"-full.png")) as a, Image.open(self.out/(prefix+"-rotated.png")) as b:
            box=(400,255,600,325)
            delta=ImageChops.difference(a.crop(box),b.crop(box))
            changed=sum(max(rgb)>2 for rgb in delta.getdata())
            self.result.setdefault("rotation",{})[prefix]=changed
            print("Rotate",prefix,changed,flush=True)
            if changed<=100: self.result["errors"].append(("rotation",prefix,"Rotation has no visible effect"))

    def patterns(self):
        self.press("Color")
        self.snapshot("20-closed-editor","Rotate","Color","Pattern",absent=("Hex Color",))
        self.press("Pattern")
        nodes=self.snapshot("21-patterns","Rotate","Pattern",absent=("Hex Color",),delay=2)
        def buttons(regex):
            return [d for d,_ in nodes if d["frame"] and d["verbs"] and re.fullmatch(regex,d["name"],re.I)]
        empty=buttons(r"None(?:,.*)?")
        patterns=buttons(r"Pattern [0-9]+(?:,.*)?")
        h.check(len(empty)==1,"No unique None item in Pattern")
        self.result["patterns"]={"choices":len(patterns),"none":empty[0]["name"]}
        if patterns:
            self.press(patterns[min(1,len(patterns)-1)]["name"])
            nodes=self.snapshot("22-pattern-selected","Pattern","Apply",delay=2)
            h.check(any("Pattern Intensity" in n["name"] for n,_ in nodes),"No strength for pattern")
            empty=buttons(r"None(?:,.*)?")
        self.press(empty[0]["name"])
        self.snapshot("23-no-pattern","Pattern","Apply")
        self.press("Pattern")
        self.snapshot("24-pattern-closed","Color","Rotate","Apply",absent=("Hex Color","None"))
        self.result["patterns"]["closed"]=True

    def store(self, key, nodes):
        self.verify()
        self.decoder(key)
        capture=self.out/(key+".png")
        self.win.snapshot(capture)
        if self.result.get("extended"):
            import hashlib
            from PIL import Image
            sha=lambda raw:hashlib.sha256(raw).hexdigest()
            with Image.open(capture) as image:
                h.check(image.size==(1000,860) and image.mode=="RGB","Unexpected screen format")
                box=(400,255,600,325)
                self.result.setdefault("captures",{})[key]=dict(size=image.size,png=sha(capture.read_bytes()),
                    rgb=sha(image.tobytes()),area=box,visible=sha(image.crop(box).tobytes()))
        data=[d for d,_ in nodes]
        (self.out/(key+".json")).write_text(json.dumps(data,ensure_ascii=False))
        self.result["screens"][key]=dict(elements=len(data),colors=swatches(nodes),
            tiles=[d["name"] for d,_ in matching(nodes,TILE)])
        if key=="01-settings":
            from PIL import Image, ImageStat
            with Image.open(self.out/(key+".png")) as image:
                self.result["meanLuma"]=round(ImageStat.Stat(image.convert("L")).mean[0],1)
                print("Settings luminance",self.result["meanLuma"],"night",self.result["night"],flush=True)
        print(key,self.result["screens"][key],flush=True)

    def snapshot(self,key,*required,absent=(),delay=1.1):
        time.sleep(delay)
        def ready():
            nodes=self.read()
            if all(matching(nodes,name) for name in required) and not any(matching(nodes,name) for name in absent):
                return nodes
        nodes=h.wait_until(ready,"Wrong panel "+key+" need "+str(required)+" without "+str(absent),18)
        self.store(key,nodes)
        return nodes

    def unique(self,name,actionable=True):
        def find():
            nodes=self.read()
            candidates=matching(nodes,name,actionable)
            if actionable and not candidates and name in ("Bubble Mode","Color","Add","Discard"):
                candidates=matching(nodes,name,False)
            if name=="Close" and len(candidates)>1:
                # The preview sits above a shorter picker. Its dismiss button is the uppermost.
                candidates.sort(key=lambda i:i[0]['frame'][1])
                if candidates[0][0]['frame'][1]+20<candidates[1][0]['frame'][1]:
                    return candidates[0]
            if len(candidates)==1: return candidates[0]
        return h.wait_until(find,"No unique control "+name,8)

    def press(self,name):
        data,ref=self.unique(name)
        for verb in ("click","press","activate","toggle","select"):
            if data['verbs'].count(verb)==1:
                self.verify()
                ok=h.Atspi.Action.do_action(ref.get_action_iface(),data['verbs'].index(verb))
                self.result["actions"].append(dict(name=data["name"],frame=data["frame"],verb=verb,ok=bool(ok)))
                print("AT-SPI",verb,data["name"],bool(ok),flush=True)
                h.check(ok,"Action rejected "+name)
                return
        if name in ("Bubble Mode","Color","Add","Discard"):
            self.click_center(data)
            self.result["actions"].append(dict(name=name,frame=data["frame"],verb="click measured center"))
            return
        raise RuntimeError("No activation action on "+name)

    def click_center(self,data):
        x,y,w,t=data["frame"]
        cx,cy=x+w//2,y+t//2
        h.check(0<cx<h.SIZE[0] and 0<cy<h.SIZE[1],"Control offscreen")
        self.verify()
        h.check(h.command("xdotool","getwindowfocus")==self.win.wid,"Unexpected input window")
        sp.run(["xdotool","mousemove","--window",self.win.wid,str(cx),str(cy),"click","1"],check=True,timeout=8)
        time.sleep(.4)

    def set_hex(self, expected):
        data,_=self.unique("Hex Color",False)
        self.click_center(data)
        def xdo(*args):
            self.verify()
            h.check(h.command("xdotool","getwindowfocus")==self.win.wid,"Unexpected input window")
            sp.run(["xdotool",*args],check=True,timeout=8)
            time.sleep(.35)
        # Paste one complete color in the private Xvfb session. If paste is unavailable,
        # type the same six digits. The editor adds the leading '#' automatically.
        for method in ("paste","type"):
            xdo("key","--clearmodifiers","ctrl+a")
            if method=="paste":
                sp.run(["xclip","-selection","clipboard","-t","UTF8_STRING","-i"],input=HEX.encode(),
                       stdout=sp.DEVNULL,stderr=sp.DEVNULL,check=True,timeout=8)
                xdo("key","--clearmodifiers","ctrl+v")
            else:
                xdo("type","--clearmodifiers","--delay","100",HEX[1:].lower())
            time.sleep(1)
            got=swatches(self.read())
            self.result["actions"].append(dict(name="Hex Color",frame=data["frame"],method=method,colors=got))
            print("Hex Color",method,got,flush=True)
            if got==expected: return
        raise RuntimeError("Edited swatches do not match "+str(expected))

    def edit(self,prefix,original):
        self.press(TILE)
        self.snapshot(prefix+"-preview","Apply","Close","Color","Pattern",absent=("Rotate","Play"))
        self.press("Color")
        nodes=self.snapshot(prefix+"-editor","Add","Hex Color")
        base=swatches(nodes)
        h.check(len(base)==1 and HEX not in base and (original is None or base==original),
                "Expected the original accent, observed "+str(base))
        self.press("Add")
        nodes=self.snapshot(prefix+"-duplicate","Rotate","Hex Color")
        h.check(swatches(nodes)==base*2,"Adding a color did not create an identical second stop")
        self.set_hex(base+[HEX])
        nodes=self.snapshot(prefix+"-gradient","Rotate","Apply","Hex Color")
        h.check(swatches(nodes)==base+[HEX],"Two distinct colors not shown")
        # Close only the color editor so the two previews share geometry.
        self.press("Color")
        self.snapshot(prefix+"-full","Rotate","Apply","Color",absent=("Hex Color",))
        self.preview_delta(prefix)
        if self.result.get("extended"): self.turn(prefix)
        return base

    def preview_delta(self,prefix):
        from PIL import Image, ImageChops
        with Image.open(self.out/(prefix+"-preview.png")) as a, Image.open(self.out/(prefix+"-full.png")) as b:
            # Inset region below the round buttons and well above the sample chat.
            cx,cy=h.SIZE[0]//2,h.SIZE[1]//2
            box=(cx-100,cy-175,cx+100,cy-105)
            delta=ImageChops.difference(a.crop(box).convert("RGB"),b.crop(box).convert("RGB"))
            count=sum(max(px)>8 for px in delta.getdata())
            self.result.setdefault("previewPixels",{})[prefix]=dict(box=box,changed=count)
            print("Visible preview pixels changed",count,flush=True)
            h.check(count>400,"No visible wallpaper change")

    def exercise(self):
        nodes=self.snapshot("01-settings","Bubble Mode",delay=3)
        if not matching(nodes,LINK):
            self.press("Bubble Mode")
            self.snapshot("02-bubbles",LINK)
        self.press(LINK)
        self.snapshot("03-gallery",TILE,"Select From File")
        before=self.unique(TILE)[0]["name"]
        h.check(not before.startswith(GRADIENT),"Fresh sample already contains a gradient")
        base=self.edit("04-cancel",None)
        self.press("Close")
        self.snapshot("05-confirm","Discard","Cancel")
        self.press("Discard")
        self.snapshot("06-discarded",TILE,absent=("Apply","Discard"))
        h.check(self.unique(TILE)[0]["name"]==before,"Cancel altered the picker label")
        self.edit("07-apply",base)
        self.press("Apply")
        self.snapshot("08-returned",LINK,absent=("Apply",TILE),delay=2.3)
        self.press(LINK)
        self.snapshot("09-saved",TILE)
        h.check(self.unique(TILE)[0]["name"].startswith(GRADIENT),"No saved gradient in gallery")
        self.press(TILE)
        self.snapshot("10-reopened","Apply","Rotate","Color")
        self.press("Color")
        nodes=self.snapshot("11-restored","Hex Color","Rotate","Apply")
        h.check(swatches(nodes)==base+[HEX],"Reopened wallpaper colors changed")
        self.result.update(original=before,saved=base+[HEX],reopened=True)
        if self.result.get('extended'): self.patterns()
        self.verify()


def live(env,cmd,out,result,route=Driver.exercise):
    log=Path.home()/"window.log"
    with h.process(["openbox","--sm-disable"]):
        h.wait_until(lambda:"window id #" in h.command("xprop","-root","_NET_SUPPORTING_WM_CHECK"),"missing WM")
        h.enable()
        with log.open("wb") as stream,h.process(cmd,env,stream) as child:
            ui=Driver(child,cmd,out,result)
            try:
                h.wait_until(lambda:b"OfflineAccountSeed: switched" in log.read_bytes(),"No synthetic account",65)
                route(ui)
            except Exception:
                with contextlib.suppress(Exception):
                    ui.store("failure",ui.read())
                raise
            finally:
                fallback=Path.home()/"fallback.log"
                result["fallbacks"]=len(fallback.read_bytes().splitlines()) if fallback.exists() else 0
                result["diagnostics"]={key:log.read_bytes().lower().count(key.encode()) for key in
                                        ("missing color","missing icon","assertion failed","fatal error")}


def accent(elements):
    for i,node in enumerate(elements):
        if node.get("id")!="accent" or not node.get("visible"): continue
        selected=False
        for child in elements[i+1:]:
            if child.get("depth",-1)<=node["depth"]: break
            if child.get("kind")=="image" and child.get("visible"): selected=True
        return dict(label=node.get("label",""),selected=selected)
    raise RuntimeError("No accent in picker tree")


def restart(env,cmd,out,result):
    # Same --root, fresh process. Match TelegramHost's ScreensTests selection test.
    cmd=cmd.copy()
    cmd[cmd.index("settings.appearance")]="wallpaper.picker"
    tree=out/"12-restart.json"
    cmd+=["--size","1000x860","--wait","10","--shot",str(out/"12-restart.png"),"--tree",str(tree)]
    proc=sp.run(cmd,env=env,capture_output=True,timeout=75)
    h.check(proc.returncode==0 and tree.is_file(),"No picker tree in a fresh process")
    item=accent(json.loads(tree.read_text()))
    print("Fresh process",item,flush=True)
    result["restart"]=item
    h.check(item["selected"] and item["label"].startswith(GRADIENT),"Saved gradient not selected after restart")


def diagnostic(env,cmd,out,result):
    # If the window check failed, preserve an independent element tree for diagnosis.
    args=cmd.copy()
    args[args.index("settings.appearance")]="wallpaper.picker"
    tree=out/"diagnostic-editor.json"
    args+=["--size","1000x860","--wait","10","--tap","accent","--wait","3",
           "--tap","toggle-color","--wait","3","--shot",str(out/"diagnostic-editor.png"),"--tree",str(tree)]
    proc=sp.run(args,env=env,capture_output=True,timeout=65)
    ids=[n["id"] for n in json.loads(tree.read_text()) if n.get("visible") and n.get("id")] if tree.exists() else []
    result["diagnostic"]=dict(status=proc.returncode,controls=[i for i in ids if i in
        ("apply","dismiss","toggle-color","toggle-pattern","rotate-colors","chat-preview","colors.hex","color-drawer")])
    print("Independent picker diagnostic",result["diagnostic"],flush=True)


def inspect_file(ui):
    # This fresh sample starts at the same picker. Never feed an image to a
    # substitute dialog or select anything outside the isolated Xvfb session.
    from PIL import Image, ImageChops, ImageDraw, ImageStat
    nodes=ui.snapshot("file-gallery","Select From File",TILE,delay=2.2)
    ui.result["gallery"]=[n["name"] for n,_ in nodes if n["name"].startswith("Wallpaper ")]
    photos=[n["name"] for n,_ in nodes if re.fullmatch(r"Wallpaper \d+, Photo",n["name"])]
    source=Path.home()/"WallpaperSample.png"
    img=Image.new("RGB",(900,1200),"#39bddf")
    draw=ImageDraw.Draw(img)
    for y in range(0,1200,24):
        for x in range((y//24%2)*24,900,48):
            draw.rectangle((x,y,x+23,y+23),fill="#70105b")
    img.save(source)
    def choose(key):
        ui.press("Select From File")
        time.sleep(.35)
        ui.store(key+"-pressed",ui.read())
        time.sleep(1.0)
        wid=h.command("xdotool","getwindowfocus")
        ui.result["focusRemainedOnClient"]=wid==ui.win.wid
        if wid==ui.win.wid:
            rows=ui.read()
            ui.store(key+"-response",rows)
            ui.result["newMessages"]=[n["name"] for n,_ in rows if n["name"] and
                n["name"] not in [old["name"] for old,_ in nodes]][:12]
            ui.result["pickerOpen"]=bool(matching(rows,TILE))
            with Image.open(ui.out/"file-gallery.png") as a, Image.open(ui.out/(key+"-pressed.png")) as b:
                ui.result["feedbackBox"]=ImageChops.difference(a,b).getbbox()
            h.check(ui.result["pickerOpen"],"File picker did not remain visible")
            return False
        pid=h.command("xdotool","getwindowpid",wid)
        h.check(pid.isdigit() and (Path("/proc")/pid).stat().st_uid==os.getuid(),"Unknown chooser process")
        h.offline(pid)
        buttons=[n["name"] for n,_ in actions(int(pid)) if n["verbs"]]
        h.check("Open" in buttons and "Cancel" in buttons,"Unrecognized file chooser")
        for keys in (("key","ctrl+l"),("type","--delay","22",str(source)),("key","Return")):
            h.check(h.command("xdotool","getwindowfocus")==wid,"Chooser lost focus")
            sp.run(["xdotool",*keys],check=True,timeout=8)
            time.sleep(.5)
        return True
    file_opened=choose("file-first")
    ui.result["fileSelected"]=file_opened
    if not file_opened and not photos:
        ui.result["outcome"]="no chooser or sample photos"
        print("File route unavailable in this client",ui.result,flush=True)
        return
    for attempt in ("first","reopened"):
        if not file_opened: ui.press(photos[0])
        elif attempt=="reopened": h.check(choose("file-second"),"File chooser did not reopen")
        ui.snapshot("file-"+attempt+"-plain","Blurred","Apply",delay=2.4)
        ui.press("Blurred")
        ui.snapshot("file-"+attempt+"-blur","Blurred","Apply",delay=2.4)
        with Image.open(ui.out/("file-"+attempt+"-plain.png")) as a, Image.open(ui.out/("file-"+attempt+"-blur.png")) as b:
            box=(400,255,600,325)
            v=[round(ImageStat.Stat(image.crop(box).convert("L")).stddev[0],2) for image in (a,b)]
            ui.result[attempt+"-contrast"]=v
            h.check(v[0]>v[1]+1,"No visible blur on the synthetic picture")
        ui.press("Close")
        ui.snapshot("file-"+attempt+"-confirm","Discard")
        ui.press("Discard")
        ui.snapshot("file-"+attempt+"-discard",TILE,absent=("Apply","Discard"))
    ui.result["outcome"]="blur and discard twice"


def one(spec):
    os.environ["STRESS_CHAT_CACHE"]=str(Path.home())
    launcher=h.load_tools(spec["source"])
    out=Path(spec["out"])
    out.mkdir()
    env,cmd=start(spec,launcher)
    result=dict(night=spec["night"],screens={},actions=[],errors=[],extended=spec.get("extended",False))
    if spec.get("file"):
        cmd[cmd.index("settings.appearance")]="wallpaper.picker"
        try:
            live(env,cmd,out,result,inspect_file)
        except Exception as error:
            print("Separate file probe",type(error).__name__,str(error)[:160],flush=True)
            result["errors"].append(("fileProbe",type(error).__name__,str(error)[:200]))
    else:
        for run in (live,restart):
            try: run(env,cmd,out,result)
            except Exception as error:
                print("Probe",run.__name__,type(error).__name__,str(error)[:160],flush=True)
                result['errors'].append((run.__name__,type(error).__name__,str(error)[:200]))
        if result["errors"]:
            with contextlib.suppress(Exception): diagnostic(env,cmd,out,result)
    (out/"observed.json").write_text(json.dumps(result,indent=2))
    (Path.home()/"sample.json").write_text(json.dumps(result))

def main():
    source,binary,dest=(Path(p).resolve() for p in sys.argv[1:4])
    launcher=h.load_tools(source)
    dest.mkdir(parents=True)
    failed=[]
    luminance={}
    with tempfile.TemporaryDirectory(prefix="app-sample-") as root:
        seed=Path(root)/"input"
        launcher.fixtures.prepare(seed,launcher.fixtures.history(6,only=("text",)))
        for name in ("day","night","file"):
            home=Path(root)/("run-"+name)
            home.mkdir(mode=0o700)
            spec=dict(night=name=="night",file=name=="file",source=str(source),app=str(binary),seed=str(seed),out=str(dest/name))
            h.SCRIPT=Path(__file__).resolve()
            try:
                result=h.run_one(home,spec)
                if result['errors']: failed.append((name,result['errors']))
                if "meanLuma" in result: luminance[name]=result["meanLuma"]
            except Exception as error: failed.append((name,str(error)[:240]))
    print("Window luminance",luminance,flush=True)
    if len(luminance)==2 and luminance["day"]-luminance["night"]<30:
        failed.append(("themes","Day and night are not visually distinct in Settings"))
    h.check(not failed,f"Review {failed}")

if __name__=="__main__":
    os.umask(0o077)
    h.offline()
    if sys.argv[1]=="--one": one(json.loads(sys.argv[2]))
    else: main()

