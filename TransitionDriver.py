#!/usr/bin/python3
"""Prove the state transition in the release sample, with no network or access to the regular desktop."""
from pathlib import Path
import json,os,re,shutil,struct,subprocess as sp,sys,time

sys.dont_write_bytecode=True
import Session as H
import Access as Q
import TransitionPage as T
import LargeCode
Q.SCRIPT=Path(__file__).resolve()


def pause(when):
    time.sleep(max(0,when-time.monotonic()))


def sample_text():
    # The window is a newly created Xvfb for this exact offline test. Never read a desktop outside the isolated sample.
    H.offline()
    if not os.environ.get("DISPLAY","").startswith(":"):
        raise ValueError("No disposable test display")
    try:
        job=sp.run(["xclip","-selection","clipboard","-o"],capture_output=True,timeout=0.35)
        if job.returncode==0:
            text=job.stdout.decode("ascii").strip()
            if text == T.ARRIVED:
                return "arrived"
            if text == "https://t.me/"+"a"*3000:
                return "unencodable"
            fields=text.split()
            if len(fields)==7 and fields[0]=="qr-large" and all(re.fullmatch(r"[0-9]{1,7}([.]0+)?",f) for f in fields[1:]):
                return [int(float(f)) for f in fields[1:]]
            if len(fields)==5 and fields[0]=="qr-source" and all(re.fullmatch(r"[0-9]{1,3}([.]0+)?",f) for f in fields[1:]):
                return [int(float(f)) for f in fields[1:]]
    except (ValueError,OSError,sp.SubprocessError):
        pass
    return None


def sample_png(out,deadline):
    # Never inspect another user's clipboard. This Xvfb is created anew for our synthetic run.
    H.offline()
    if not os.environ.get("DISPLAY","").startswith(":"):
        raise ValueError("No disposable test display")
    while deadline-time.monotonic()>0.05:
        try:
            job=sp.run(["xclip","-selection","clipboard","-target","image/png","-o"],
                       capture_output=True,timeout=min(0.35,max(0.05,deadline-time.monotonic())))
            data=job.stdout
            if job.returncode==0 and 24<len(data)<9*1024*1024 and data.startswith(b"\x89PNG\r\n\x1a\n"):
                if struct.unpack(">II",data[16:24])!=(1080,1920):
                    return "unexpected image size"
                (out/"clipboard.png").write_bytes(data)
                return "copied"
        except (OSError,sp.SubprocessError):
            pass
        time.sleep(0.03)
    return "no PNG from Xvfb"


def counts(log,kept):
    data=log.read_bytes()
    return dict(deliveries=data.count(b"ExportFixture: kept"),failures=data.count(b"ExportFixture: failed"),
                automaticCopies=data.count(b"ExportFixture: copyImage"),automaticShares=data.count(b"ExportFixture: share"),
                files=sorted(p.name for p in kept.iterdir()))


def record(win,log,kept,out,action,report):
    H.wait_until(lambda:b"ExportFixture: shown" in log.read_bytes(),"QR Studio was not shown",25)
    opened=time.monotonic()
    pause(opened+4)
    win.snapshot(out/"initial.png")
    if action in LargeCode.CASES:
        LargeCode.record(win,log,kept,out,report,opened,pause,counts,sample_text,sample_png)
        return
    for i,phase in enumerate(T.STATES):
        # The saved Swift harness sends its next input at 6, 12, 18 and 24s.
        # Its existing copy runs at +3s for the first three. Its share at 27s must never affect these checks.
        at=opened+6+6*i
        row=dict(phase=phase,label=T.PHASE_NAMES[phase])
        pause(at+0.98)
        row["marker"]=sample_text()
        row["elapsed"]=round(time.monotonic()-at,3)
        row["before"]=counts(log,kept)
        win.snapshot(out/f"{phase}.png")
        pause(at+2.12)
        if action=="copyLink":
            row["clipboard"]=sample_text()
        if action=="copyImage" and phase=="ready":
            row["clipboardPNG"]=sample_png(out,at+2.61)
        win.snapshot(out/f"{phase}-attempt.png")
        if phase!="ready":
            pause(at+4.4)
            row["afterClipboard"]=sample_text()
        else:
            pause(at+2.58)
        row["after"]=counts(log,kept)
        row["afterSeconds"]=round(time.monotonic()-at,3)
        report["stages"].append(row)


def one(spec):
    cache=Path.home()
    out=Path(spec["out"])
    out.mkdir()
    action=out.name.split("-")[-1]
    assert action in T.ACTIONS
    env,cmd=Q.base(spec,cache)
    kept=cache/"exports"
    kept.mkdir()
    env["TG_QR_EXPORT"]=str(kept)
    log=cache/"app.log"
    report=dict(action=action,label=T.ACTION_NAMES[action],night=spec["night"],stages=[])
    try:
        with H.process(["openbox","--sm-disable"]):
            H.wait_until(lambda:"window id #" in H.command("xprop","-root","_NET_SUPPORTING_WM_CHECK"),"WM start")
            Q.enable()
            with log.open("wb") as stream,H.process(cmd,env,stream) as child:
                H.offline(child.pid)
                win=H.Window(child.pid)
                controls=Q.Controls(child,cmd,win,report)
                H.wait_until(lambda:b"OfflineAccountSeed: switched" in log.read_bytes(),"sample account",60)
                time.sleep(4)
                controls.press("QR Code",28)
                record(win,log,kept,out,action,report)
                controls.verify()
    finally:
        for path in kept.iterdir():
            shutil.copyfile(path,out/path.name)
        lines=log.read_text(errors="replace").splitlines() if log.exists() else []
        report["log"]=[row[-180:] for row in lines if "ExportFixture:" in row]
        report["issues"]=[row[-220:] for row in lines if "fatal error" in row.lower() or "qr.studio" in row and "error" in row.lower()][:12]
        (out/"result.json").write_text(json.dumps(report,indent=2))
        (cache/"sample.json").write_text(json.dumps(dict(action=action,night=spec["night"],stages=len(report["stages"]),events=report["log"])))


if __name__=="__main__":
    os.umask(0o077)
    H.offline()
    if sys.argv[1]=="--one":
        one(json.loads(sys.argv[2]))
    else:
        Q.main()
