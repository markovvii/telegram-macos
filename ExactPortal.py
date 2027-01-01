#!/usr/bin/python3
"""A path picker for a new offline test bus only. The client itself must encode and write every JPEG."""
from pathlib import Path
import contextlib, json, os, re, sys, time
import Session as h

NAME="org.freedesktop.portal.Desktop"
OBJECT="/org/freedesktop/portal/desktop"
CHOOSER="org.freedesktop.portal.FileChooser"
XML='''<node>
  <interface name="org.freedesktop.portal.FileChooser">
    <method name="SaveFile">
       <arg direction="in" type="s" name="parent_window"/>
       <arg direction="in" type="s" name="title"/>
       <arg direction="in" type="a{sv}" name="options"/>
       <arg direction="out" type="o" name="handle"/>
    </method>
  </interface>
</node>'''

def handle(caller,token):
    h.check(re.fullmatch(r":[0-9]+\.[0-9]+",caller) is not None,"unexpected D-Bus sender")
    h.check(re.fullmatch(r"loom_dlg_[0-9]+",token) is not None,"unexpected dialog token")
    return OBJECT+"/request/"+caller[1:].replace(".","_")+"/"+token

def isolated():
    h.offline()
    home=Path.home()
    h.check(home.name.startswith("run-") and home.parent.name.startswith("qr-sample-"),"temporary sample required")
    h.check(home==Path(os.environ["XDG_RUNTIME_DIR"])==Path.cwd(),"isolated home required")
    h.check(re.fullmatch(r":[0-9]+(?:\.[0-9]+)?",os.environ["DISPLAY"]),"Xvfb required")
    h.check(os.environ["DBUS_SESSION_BUS_ADDRESS"].startswith("unix:"),"private bus required")
    return home/"picker"

@contextlib.contextmanager
def start(enabled):
    if not enabled:
        yield None
        return
    root=isolated()
    root.mkdir(mode=0o700)
    with (root/"service.log").open("wb") as stream,h.process([sys.executable,"-Bu",str(Path(__file__).resolve())],output=stream) as child:
        h.wait_until(lambda:(root/"ready").exists() or child.poll() is not None,"private file picker did not start",6)
        h.check(child.poll() is None,"private file picker unavailable")
        yield root
        h.check(child.poll() is None and not (root/"error").exists(),"file picker stopped or unexpected save request")

def serve():
    from gi.repository import Gio,GLib
    root=isolated()
    connection=Gio.bus_get_sync(Gio.BusType.SESSION)
    def call(method,signature,values):
        return connection.call_sync("org.freedesktop.DBus","/org/freedesktop/DBus","org.freedesktop.DBus",
            method,GLib.Variant(signature,values),None,Gio.DBusCallFlags.NONE,4000,None).unpack()[0]
    def save(bus,sender,path,iface,method,args,invocation):
        try:
            h.check((path,iface,method)==(OBJECT,CHOOSER,"SaveFile"),"only SaveFile allowed")
            pid=call("GetConnectionUnixProcessID","(s)",(sender,))
            h.check(pid==int((root/"client.pid").read_text()),"not the isolated sample client")
            h.offline(pid)
            opts=args.unpack()[2]
            name=opts.get("current_name","")
            h.check(name.lower() in ("qr-code","qr-code.jpg","qr-code.jpeg"),"unexpected filename")
            request=handle(sender,opts["handle_token"])
            index=len(list(root.glob("request-*.json")))
            h.check(index<4,"unexpected number of save calls")
            target=root/("image-"+str(index)+".jpg")
            h.check(not target.exists(),"refusing to overwrite an existing image")
            info=dict(name=name,index=index,method=method,at=time.monotonic())
            (root/("request-"+str(index)+".json")).write_text(json.dumps(info))
            invocation.return_value(GLib.Variant("(o)",(request,)))
            def select_path():
                answers={"uris":GLib.Variant("as",[target.as_uri()])}
                bus.emit_signal(sender,request,"org.freedesktop.portal.Request","Response",GLib.Variant("(ua{sv})",(0,answers)))
                bus.flush_sync(None)
                return False
            GLib.timeout_add(85,select_path)
        except Exception as exc:
            (root/"error").write_text(type(exc).__name__+": "+str(exc)[:180])
            invocation.return_dbus_error("org.freedesktop.portal.Error.Failed","Unexpected synthetic save request")
    info=Gio.DBusNodeInfo.new_for_xml(XML)
    reg=connection.register_object(OBJECT,info.interfaces[0],save,None,None)
    h.check(reg and call("RequestName","(su)",(NAME,4))==1,"private name already owned")
    (root/"ready").touch()
    GLib.MainLoop().run()

if __name__=="__main__":
    os.umask(0o077)
    serve()
