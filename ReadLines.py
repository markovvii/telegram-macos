#!/usr/bin/env python3
"""Sample-only Telegram Linux driver at f124ef21. No build, download or account access.

    SpokenFixture.py apply SOURCE [--dry-run]
    SpokenFixture.py undo SOURCE [--dry-run]
    SpokenFixture.py run SOURCE BEFORE/Telegram AFTER/Telegram NEW_OUTPUT

Build both disposable bundles with --sample-account after apply. Run unprivileged
under unshare --net with Capture.py and PanelFocus.py alongside this script.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time

sys.dont_write_bytecode = True

STRESS = "packages/TelegramHelpers/Sources/TelegramHelpers/OfflineAccountStress.swift"
BLOBS = {
    STRESS: "eefeb45513f431558087e7a75721b58bc051f1e4",
}
TOOLS = {
    "fixtures.py": "8f9340d579ec535b5b672289c4cbd2c4f8ea849d",
    "launcher.py": "4a4aeaf396ba7bb4a3e525897a84e7f212c63c35",
    "history.json": "0a32411d3550b8ed1404716de863f10a34fc5677",
    "content.json": "53892536222f1131a8bea318ab6ccdbad08a4086",
}
# Different Int64 file IDs that coincide if converted to Double.
IDS = {2: 5300001164372958721, 4: 5300001164372958723}
TITLES = {2: "Задача Atlas 123456789ABCDE — launch 🚀", 3: "Обзор Vega 123456789ABCDEFG — rename 🚀"}
CASES = {"created": 2, "edited": 4, "rename": 3, "replies": 7, "literal": 8, "plain": 9}
AUTHOR = "Ива 🚀"


def check(ok, message):
    if not ok:
        raise RuntimeError(message)


# Install synthetic messages only for the chosen forum and private seed.
INPUT = r'''
        private var topicSample: Bool {
            let env = ProcessInfo.processInfo.environment
            return ProcessInfo.processInfo.arguments.contains("--sample")
                && env["TG_ISOLATED_PROFILE"]?.hasPrefix("stress-") == true
                && env["TG_TOPIC_FIXTURE"] == "f124ef21" && env["TG_OFFLINE_SEED_STRESS_PEER"] == "8597704992"
                && rate == 0 && [2, 3, 4, 7, 8, 9].contains(count) && label("topicQA") == "f124ef21"
        }

        private func topicMessages(_ transaction: EngineTestTransaction, _ peer: EnginePeer.Id) -> [EngineTestStoreMessage] {
            let first: Int64 = FIRST_ID
            let last: Int64 = LAST_ID
            for id in [first, last] {
                let file = TelegramMediaFile(fileId: EngineMedia.Id(namespace: Namespaces.Media.CloudFile, id: id),
                    partialReference: nil, resource: resource(items[6]), previewRepresentations: [], videoThumbnails: [],
                    immediateThumbnailData: nil, mimeType: "application/x-tgsticker", size: Int64(plan.sizes["sticker.tgs"] ?? 0),
                    attributes: [.CustomEmoji(isPremium: false, isSingleColor: false, alt: "🚀", packReference: .id(id: 8_800_002, accessHash: 1)),
                                 .ImageSize(size: PixelDimensions(width: 100, height: 100)), .FileName(fileName: "emoji.tgs")],
                    alternativeRepresentations: [])
                transaction.storeMediaIfNotPresent(media: file)
            }
            func key(_ n: Int) -> EngineMessage.Id {
                EngineMessage.Id(peerId: peer, namespace: Namespaces.Message.Cloud, id: Int32(n))
            }
            NSLog("TopicSampleSeed|\(count)|")
            return (1 ... count).map { n in
                var attrs: [EngineMessage.Attribute] = []
                var action: TelegramMediaActionType?
                var text = ""
                switch n {
                case 1: text = "General sample"
                case 2: action = .topicCreated(title: label("qaCreated"), iconColor: 0x6fb9f0, iconFileId: first)
                case 3: action = .topicEdited(components: [.title(label("qaRenamed")), .iconFileId(nil)])
                case 4: action = .topicEdited(components: [.iconFileId(last), .title("Ignored edit")])
                case 8:
                    text = "Keep ~~\(first)~~ and 🚀"
                    let length = text.utf16.count
                    attrs.append(TextEntitiesMessageAttribute(entities: [MessageTextEntity(range: length-2 ..< length,
                        type: .CustomEmoji(stickerPack: nil, fileId: first))]))
                case 9:
                    action = .topicCreated(title: "Topic ~~\(last)~~", iconColor: 0x6fb9f0, iconFileId: nil)
                default:
                    let target = n - 3
                    attrs.append(ReplyMessageAttribute(messageId: key(target), threadMessageId: nil,
                        quote: nil, isQuote: target == 2, innerSubject: nil))
                    text = "Reply sample \(target)"
                }
                return EngineTestStoreMessage(id: key(n), customStableId: nil, globallyUniqueId: nil, groupingKey: nil,
                    threadId: n == 1 ? 1 : 2, timestamp: epoch - Int32(count - n), flags: n == 3 ? [] : [.Incoming],
                    tags: [], globalTags: [], localTags: [], forwardInfo: nil, authorId: n == 3 ? selfId : authors[1],
                    text: text, attributes: attrs, media: action.map { [TelegramMediaAction(action: $0)] } ?? [])
            }
        }

'''.replace("FIRST_ID", str(IDS[2])).replace("LAST_ID", str(IDS[4]))

def edits():
    anchor = "        func populate(_ transaction: EngineTestTransaction) {\n"
    yield STRESS, anchor, INPUT + anchor
    anchor = "                let messages = (1 ... count).map { message(peer, number: $0, tick: 0) }"
    yield STRESS, anchor, anchor.replace("= (1", "= group && topicSample ? topicMessages(transaction, peer) : (1")
    anchor = "info: .init(title: title, icon: nil, iconColor: 0x6fb9f0)"
    yield STRESS, anchor, anchor.replace("icon: nil", f"icon: i == 1 && topicSample ? (count == 2 ? {IDS[2]} : {IDS[4]}) : nil")


def transform(source, undo):
    result = source.copy()
    steps = list(edits())
    for name, before, after in (reversed(steps) if undo else steps):
        old, new = (after, before) if undo else (before, after)
        check(result[name].count(old) == 1, f"Unexpected edit site in {name}")
        result[name] = result[name].replace(old, new, 1)
    for name, expected in BLOBS.items():
        data = (result if undo else source)[name].encode()
        check(hashlib.sha1(b"blob %d\0" % len(data)+data).hexdigest() == expected, f"Expected f124ef21 {name}")
    return result


def patch(root, undo, dry):
    source = {}
    for name in BLOBS:
        path = root/name
        check(path.resolve() == path and path.is_file() and path.stat().st_nlink == 1, "Expected isolated files")
        source[name] = path.read_bytes().decode()
    for name, text in transform(source, undo).items():
        if not dry:
            check(sys.platform == "linux", "Patch a disposable Linux source copy only")
            (root/name).write_bytes(text.encode())
        print("checked" if dry else "restored" if undo else "patched", name)


def visible(nodes):
    # Inspect only the PID selected by PanelFocus. Export just sample labels.
    if not p.toggle(nodes):
        return None
    rail = [n for r, n, b, _ in nodes if r == "push button" and b[0] < 30 and n.startswith("Stress Lab,")]
    head = [n for r, n, b, _ in nodes if r == "push button" and b[0] >= 300 and b[1] < 36
            and n.split(",")[0] == "Stress Lab"]
    if len(rail) != 1 or len(head) != 1:
        return None
    lines = [dict(bounds=b, label=n) for r, n, b, _ in nodes if r == "panel" and b[0] >= 300
             and b[1]+b[3] > 60 and b[1] < p.H-54 and any(word in n for word in
             ("Atlas", "Vega", "topic icon", "Reply sample", "General sample", "was created"))]
    return dict(rail=rail[0], history=lines)


import contextlib

@contextlib.contextmanager
def reader():
    root=Path.home()
    config=root/".local/share/orca"
    config.mkdir(parents=True,exist_ok=True)
    with (config/"orca-customizations.py").open("x") as f:
        f.write("from orca import settings\nsettings.enableMouseReview = True\n")
    log=root/"speech-debug"
    with cap.process(["/usr/bin/orca","--disable=speech,sound,braille","--debug-file",str(log)]) as proc:
        cap.wait_until(lambda: log.exists() and log.stat().st_size,"Screen reader did not start",15)
        time.sleep(2.5)
        check(proc.poll() is None,"Screen reader stopped")
        yield proc,log

def read_topic(audio,child,win,info,out):
    proc,log=audio
    def messages():
        return log.read_text(errors="replace").splitlines()
    def one_row(nodes):
        items=[n for n in nodes if n[0]=="push button" and n[1]==info["visible"]["rail"] and n[2][0]<30]
        return items[0] if len(items)==1 else None
    def sample(label):
        time.sleep(1.7)
        p.active(win)
        check(proc.poll() is None and child.poll() is None,"Reader or sample exited")
        lines=messages()
        text=[line.split("SPEECH OUTPUT: ",1)[1][:270] for line in lines[base:] if "SPEECH OUTPUT: " in line]
        readings.append(dict(method=label,lines=text))
        return any(word in " ".join(text) for word in ("changed topic icon","Atlas","Keep ~~","Topic ~~"))
    node=p.observe(child.pid,one_row,3)
    check(node is not None, "No unique chat row")
    bounds=node[2]
    p.active(win)
    def point(x,y):
        cap.command("xdotool","mousemove","--window",win.wid,str(x),str(y))
    point(520,305)
    time.sleep(.8)
    base=len(messages())
    readings=[]
    try:
        x,y,w,h=bounds
        point(x+int(.47*w),y+int(.58*h))
        if sample("pointer"):
            return
        # A screen reader can also traverse window contents by line without activating any rows.
        from Xlib import XK
        from Xlib.ext import xtest
        def press(name, combo=False):
            p.active(win)
            def send(symbol,down):
                key=win.d.keysym_to_keycode(XK.string_to_keysym(symbol) or (XK.string_to_keysym("KP_Prior") if symbol=="KP_Page_Up" else 0))
                check(key>0,"Key missing "+symbol)
                xtest.fake_input(win.d,win.x.KeyPress if down else win.x.KeyRelease,key)
                win.d.sync()
                time.sleep(.052)
            if combo: send("Insert",True)
            send(name,True)
            send(name,False)
            if combo: send("Insert",False)
            time.sleep(.33)
        info["layout"]=[line[:154] for line in cap.command("xset","-q").splitlines() if "Num Lock" in line]
        if "Num Lock:    on" in str(info["layout"]): press("Num_Lock")
        base=len(messages())
        press("KP_Home",True)
        for _ in range(14):
            if any("SPEECH OUTPUT:" in line and "Stress Lab," in line and any(v in line for v in ("changed topic icon","Atlas","Keep","was created")) for line in messages()[base:]):
                break
            press("KP_Page_Up")
        sample("flat review")
    finally:
        lines=messages()
        info["readings"]=readings
        info["speechCount"]=sum("SPEECH OUTPUT:" in line for line in lines)
        info["reader"]=cap.command("dpkg-query","-W","orca")
        filtered=[line[:322] for line in lines if any(s in line for s in ("MOUSE REVIEW","SPEECH OUTPUT","FOCUS MANAGER: Changing locus","ERROR","EXCEPTION","CUSTOMIZATION","FLAT REVIEW","KEYBOARD EVENT"))]
        (out/"reader.txt").write_text("\n".join(filtered[-132:]))

def one(spec):
    cache = Path.home()
    check(cache == Path.cwd() and cache.name.startswith("run-") and os.environ.get("DISPLAY"), "Private Xvfb required")
    os.environ["STRESS_CHAT_CACHE"] = str(cache)
    launcher = cap.load_tools(spec["source"])
    launcher.SEED = Path(spec["seed"])
    app, out, case = Path(spec["app"]), Path(spec["out"]), spec["case"]
    count = CASES[case]
    profile, home, peer, env = launcher.isolated(argparse.Namespace(channel=False, count=count, night=False, action="check"), 0)
    check(home.is_relative_to(cache) and peer == cap.PEER and profile.startswith("stress-"), "Unexpected sample profile")
    env.update(TG_TOPIC_FIXTURE="f124ef21", TG_RUST_ONLY="0", LD_LIBRARY_PATH=str(app.parent),
               TG_RUST_UI_FALLBACK=str(cache/"fallback.log"))
    cmd = launcher.desktop_command(app, home, profile, peer, False)
    check(cmd[1:] == ["--root", str(home/profile), "--sample", str(launcher.SEED), "--open",
                      "chat.screen", "--peer", str(cap.PEER), "--day"], "Unexpected sample command")
    log = cache/"app.log"
    out.mkdir()
    info = dict(case=case, errors=[])
    try:
        with cap.process(["openbox", "--sm-disable"]):
            cap.wait_until(lambda: "window id #" in cap.command("xprop", "-root", "_NET_SUPPORTING_WM_CHECK"),
                           "Window manager unavailable")
            p.enable()
            with reader() as audio, log.open("wb") as stream, cap.process(cmd, env, stream) as child:
                cap.verify(child, cmd)
                win = cap.Window(child.pid)
                try:
                    cap.wait_ready(child, log, lambda: launcher.opened(home/profile, peer), count, 0)
                    p.mapped(child.pid, app)
                    cap.wait_until(lambda: f"TopicSampleSeed|{count}|".encode() in log.read_bytes(), "Seed guard failed", 4)
                    cap.wait_until(lambda: p.observe(child.pid, visible, .45), "Row did not become visible", 10)
                    time.sleep(.65)
                    p.active(win)
                    info["visible"] = p.observe(child.pid, visible, 2)
                    win.snapshot(out/"window.png")
                    cap.verify(child, cmd)
                    p.mapped(child.pid, app)
                    check(info["visible"], "Stress Lab header, editor or list row missing")
                    read_topic(audio,child,win,info,out)
                    cap.verify(child,cmd)
                    if case == "replies":
                        check(any("Reply sample" in row["label"] for row in info["visible"]["history"]),
                              "No visible reply sample")
                except Exception:
                    if child.poll() is None and not (out/"window.png").is_file():
                        win.snapshot(out/"failed.png")
                    raise
    except Exception as exc:
        info["errors"].append(type(exc).__name__+" "+str(exc)[:155])
    if (cache/"fallback.log").exists():
        from collections import Counter
        reasons = Counter()
        for row in (cache/"fallback.log").read_text(errors="replace").splitlines():
            reason = row.partition("\t")[2].split(":")[0]
            key = reason if re.fullmatch(r"[a-zA-Z _-]{1,60}", reason) else "other"
            reasons[key] += 1
        info["fallback"] = dict(reasons)
    p.save(out/"result.json", info)
    p.save(cache/"sample.json", info)


def run(args):
    source, out = args.source.resolve(), args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    apps = dict(before=args.before.resolve(), after=args.after.resolve())
    builds = {}
    for label, app in apps.items():
        check(app.name == "Telegram" and os.access(app, os.X_OK), "Expected executable Telegram")
        builds[label] = dict(app=p.sha(app), loom=p.sha(app.parent/"libloom_gpui.so"))
    check(builds["before"]["app"] != builds["after"]["app"] and builds["before"]["loom"] == builds["after"]["loom"],
          "Expected distinct Telegram binaries and identical Loom")
    fixture = cap.load_tools(source).fixtures
    fixture.CONTENT["text"].update(author=AUTHOR, qaCreated=TITLES[2], qaRenamed=TITLES[3], topicQA="f124ef21")
    summary = dict(builds=builds, cases={}, errors=[])
    with tempfile.TemporaryDirectory(prefix="topic-sample-") as root:
        seed = Path(root)/"input"
        for case, count in CASES.items():
            if case not in ("created","edited","literal"): continue
            fixture.CONTENT["topics"] = ["General", TITLES[2 if count == 2 else 3]]
            fixture.prepare(seed, [dict(kind="text", author=1, reactions=1, text=f"Channel sample {i+1}")
                                  for i in range(count)])
            pair = summary["cases"][case] = dict(seed=p.sha(seed/"stress.json"), tgs=p.sha(seed/"sticker.tgs"))
            for label, app in apps.items():
                name = label+"-"+case
                home = Path(root)/("run-"+name)
                home.mkdir(mode=0o700)
                check(p.sha(seed/"stress.json") == pair["seed"] and p.sha(seed/"sticker.tgs") == pair["tgs"],
                      "Seed mutated between trials")
                try:
                    pair[label] = cap.run_one(home, dict(case=case, app=str(app), source=str(source),
                                                       seed=str(seed), out=str(out/name)))
                except Exception as exc:
                    pair[label] = dict(errors=[str(exc)[:112]])
                problems = pair[label]["errors"]
                summary["errors"].extend(name+" "+error for error in problems)
                print(name, problems or pair[label]["visible"]["rail"], flush=True)
            a, b = pair["before"], pair["after"]
            pair["equal"] = False
            if not (a["errors"] or b["errors"]):
                def label(data):
                    return re.sub(r", \d+:\d+(?:\s*[AP]M)?$", "", data["visible"]["rail"])
                raw, spoken = label(a), label(b)
                expected = raw
                if case in ("created", "edited"):
                    token = f"~~{IDS[count]}~~"
                    check(raw.count(token) == 1, "Missing reproduction: " + raw)
                    expected = raw.replace(token, "…", 1)
                if case == "literal":
                    check(f"Keep ~~{IDS[2]}~~ and 🚀" in raw, "Control with literal number or ordinary emoji not visible")
                if case == "plain":
                    check(f"Topic ~~{IDS[4]}~~" in raw, "Literal topic name not present")
                pair["equal"] = expected == spoken
                for side,record in [("before",a),("after",b)]:
                    body=" ".join(line for m in record["readings"] for line in m["lines"])
                    token=str(IDS[2 if case in ("created","literal") else 4])
                    desc={"created":"Atlas","edited":"changed topic icon","literal":"Keep","plain":"was created"}[case]
                    matching=" ".join(line for m in record["readings"] for line in m["lines"] if "Stress Lab," in line and desc in line)
                    record["confirmed"]=bool(matching) and ((token in matching) == (side=="before" or case in ("literal","plain")))
                    if not record["confirmed"]: summary["errors"].append(case+" "+side+" check reader output")
                    print(side,case,record["confirmed"],body[:240])
                print(case, raw, "->", spoken, flush=True)
            if not pair["equal"]:
                summary["errors"].append(case+" unexpected accessible name")
            p.save(out/"summary.json", summary)
    check(not summary["errors"], "Inspect the saved cases in summary.json")


def main():
    global p, cap
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="action", required=True)
    for action in ("apply", "undo"):
        command = commands.add_parser(action)
        command.add_argument("source", type=Path)
        command.add_argument("--dry-run", action="store_true")
    command = commands.add_parser("run")
    for arg in ("source", "before", "after", "output"):
        command.add_argument(arg, type=Path)
    if sys.argv[1:2] != ["--one"]:
        args = parser.parse_args()
        if args.action != "run":
            return patch(args.source.resolve(), args.action == "undo", args.dry_run)
    import PanelFocus as p
    cap = p.cap
    cap.SCRIPT, cap.TOOLS = Path(__file__).resolve(), TOOLS
    check(sys.platform == "linux" and os.getuid() != 0, "Unprivileged Linux only")
    cap.offline()
    if sys.argv[1:2] == ["--one"]:
        one(json.loads(sys.argv[2]))
    else:
        run(args)


if __name__ == "__main__":
    main()
