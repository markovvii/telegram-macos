#!/usr/bin/env python3
"""Sample-only Telegram Linux driver at a2769328. No build, download or account access.

    TopicFixture.py apply SOURCE [--dry-run]
    TopicFixture.py undo SOURCE [--dry-run]
    TopicFixture.py run SOURCE BEFORE/Telegram AFTER/Telegram NEW_OUTPUT

Build both disposable bundles with --sample-account after apply. Run unprivileged
under unshare --net with Capture.py and PanelFocus.py alongside this script.
"""
import argparse
import base64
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
HISTORY = "packages/ChatUI/Sources/ChatUI/ChatLoomHistoryServiceItem.swift"
LIST = "packages/ChatListUI/Sources/ChatListUI/ChatListRowRecords.swift"
REPLY = "packages/ChatHistoryModel/Sources/ChatHistoryModel/ReplyModel.swift"
BLOBS = {
    STRESS: "e75de853300197d355a775999a34ec16ce447c68",
    HISTORY: "3dd122f7aeb44295a8597d44cc27049e3f010d3b",
    LIST: "c9fd54054b4b31d7503233c44b3458b62fcc9c45",
    REPLY: "8440c396c36d37b0ba947a81d6abf8466c1d3c4c",
}
TOOLS = {
    "fixtures.py": "b1d5be73be163c3ef758ce85adb23b6794dec267",
    "launcher.py": "4d2b1618956bd7a9639d0119c31b759b88075710",
    "history.json": "0a32411d3550b8ed1404716de863f10a34fc5677",
    "content.json": "53892536222f1131a8bea318ab6ccdbad08a4086",
}
# Different Int64 file IDs that coincide if converted to Double.
IDS = {2: 5300001164372958721, 4: 5300001164372958723}
TITLES = {2: "Задача Atlas 123456789ABCDE — launch 🚀", 3: "Обзор Vega 123456789ABCDEFG — rename 🚀"}
CASES = {"created": 2, "edited": 4, "replies": 7}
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
                && env["TG_TOPIC_FIXTURE"] == "a2769328" && env["TG_OFFLINE_SEED_STRESS_PEER"] == "8597704992"
                && rate == 0 && [2, 4, 7].contains(count) && label("topicQA") == "a2769328"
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

# Observe what reached the three consumers. The renderer and both formatters
# are unchanged. Keep both the placeholder range and its original marker.
TRACE = r'''
#if SAMPLE_ACCOUNT && os(Linux)
public enum TopicSampleObserver {
    public static func mark(_ id: Int64, _ start: Int, _ length: Int, _ marker: String) -> String {
        "\(id),\(start),\(length),\(Data(marker.utf8).base64EncodedString())"
    }

    public static func log(_ route: String, _ message: EngineRawMessage?, _ text: String, _ marks: [String]) {
        guard let message, message.id.peerId.toInt64() == 8_597_704_992, (2...4).contains(message.id.id),
              ProcessInfo.processInfo.arguments.contains("--sample"),
              ProcessInfo.processInfo.environment["TG_ISOLATED_PROFILE"]?.hasPrefix("stress-") == true,
              ProcessInfo.processInfo.environment["TG_TOPIC_FIXTURE"] == "a2769328" else { return }
        let encoded = Data(text.utf8).base64EncodedString()
        NSLog("TopicSample|\(route)|\(message.id.id)|\(encoded)|\(marks.joined(separator: ";"))|")
    }

    public static func preview(_ route: String, _ message: EngineRawMessage?, _ value: ChatListPreviewText) {
        log(route, message, value.text, value.marks.compactMap { item in
            guard case let .emoji(id, marker, _) = item.style else { return nil }
            return mark(id, item.location, item.length, marker)
        })
    }
}
#endif

'''


def edits():
    anchor = "        func populate(_ transaction: EngineTestTransaction) {\n"
    yield STRESS, anchor, INPUT + anchor
    anchor = "                let messages = (1 ... count).map { message(peer, number: $0, tick: 0) }"
    yield STRESS, anchor, anchor.replace("= (1", "= group && topicSample ? topicMessages(transaction, peer) : (1")
    anchor = "info: .init(title: title, icon: nil, iconColor: 0x6fb9f0)"
    yield STRESS, anchor, anchor.replace("icon: nil", f"icon: i == 1 && topicSample ? (count == 2 ? {IDS[2]} : {IDS[4]}) : nil")
    anchor = "public struct ChatReplyThumbnail {"
    yield REPLY, anchor, TRACE + anchor
    for name, anchor, label, value in (
        (REPLY, "                var preview = chatListPreviewText(context: context, for: message, isReplied: true, innerSubject: subject)", "reply", "preview"),
        (LIST, "            let text = chatListPreviewText(context: context, for: message, album: messages, renderedPeer: renderedPeer, draft: draft)", "list", "text"),
        (LIST, "        let text = chatListPreviewText(context: context, for: message, draft: draft)", "forum", "text"),
    ):
        indent = anchor[:len(anchor)-len(anchor.lstrip())]
        call = f'TopicSampleObserver.preview("{label}", message, {value})'
        yield name, anchor, anchor + "".join("\n"+indent+line for line in ("#if SAMPLE_ACCOUNT && os(Linux)", call, "#endif"))
    anchor = "        return ChatLoomHistoryServiceItem(size, entry: entry, interaction: interaction, presentation: presentation, message: message,\n"
    yield HISTORY, anchor, r'''        #if SAMPLE_ACCOUNT && os(Linux)
        TopicSampleObserver.log("history", message, spans.string, spans.emojis.map { emoji in
            let marker: String
            if case let .attribute(value) = emoji.sticker.source { marker = value.emoji } else { marker = "" }
            return TopicSampleObserver.mark(emoji.fileId, emoji.range.location, emoji.range.length, marker)
        })
        #endif
''' + anchor


def transform(source, undo):
    result = source.copy()
    steps = list(edits())
    for name, before, after in (reversed(steps) if undo else steps):
        old, new = (after, before) if undo else (before, after)
        check(result[name].count(old) == 1, f"Unexpected edit site in {name}")
        result[name] = result[name].replace(old, new, 1)
    for name, expected in BLOBS.items():
        data = (result if undo else source)[name].encode()
        check(hashlib.sha1(b"blob %d\0" % len(data)+data).hexdigest() == expected, f"Expected a2769328 {name}")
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


def observations(data):
    rows = {}
    pattern = rb"TopicSample\|(list|forum|reply|history)\|([234])\|([^|\r\n]*)\|([^|\r\n]*)\|"
    for route, number, encoded, icons in sorted(set(re.findall(pattern, data))):
        text = base64.b64decode(encoded, validate=True).decode()
        item = dict(text=text, emoji=[])
        for raw in icons.split(b";") if icons else []:
            file_id, start, length, marker = raw.split(b",")
            i, n = int(start), int(length)
            original = base64.b64decode(marker, validate=True).decode()
            units = text.encode("utf-16-le")
            item["emoji"].append(dict(id=file_id.decode(), start=i, displayed_length=n, original=original,
                                      original_length=len(original.encode("utf-16-le"))//2))
            item["text"] = units[:2*i].decode("utf-16-le") + original + units[2*(i+n):].decode("utf-16-le")
        rows.setdefault(route.decode()+number.decode(), []).append(item)
    return rows


def expected_rows(case):
    if case == "created":
        return {"history2", "list2"}
    base = {"history2", "history3", "history4"}
    return base | ({"list4"} if case == "edited" else {"reply2", "reply3", "reply4"})


def validate(case, rows):
    missing = expected_rows(case) - rows.keys()
    check(not missing, "Missing " + ", ".join(sorted(missing)))
    for key, records in rows.items():
        check(len(records) == 1, f"Conflicting outputs for {key}")
        n = int(key[-1])
        entry, = records
        text, marks = entry["text"], entry["emoji"]
        if n in IDS:
            marker = f"~~{IDS[n]}~~"
            check(text.count(marker) == 1 and len(marks) == 1, f"Missing custom emoji in {key}")
            start = len(text.split(marker)[0].encode("utf-16-le"))//2
            check(marks[0] == dict(id=str(IDS[n]), start=start, displayed_length=2,
                                   original=marker, original_length=len(marker)), f"Invalid emoji range or ID in {key}")
        if n in TITLES:
            title = TITLES[n][:27]+"..." if key.startswith("history") else TITLES[n]
            if n == 2:
                expected = f'{marker} "{title}" was created'
            else:
                check(not marks, "A second edit changed the title-only result")
                expected = f'You changed topic name to "{title}"'
            check(text == expected, f"Unexpected wording or title length in {key}")
        else:
            check(AUTHOR in text and text.endswith(" changed topic icon to "+marker)
                  and start > text.index(marker), f"Missing Unicode author or wrong first edit in {key}")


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
    env.update(TG_TOPIC_FIXTURE="a2769328", TG_RUST_ONLY="0", LD_LIBRARY_PATH=str(app.parent),
               TG_RUST_UI_FALLBACK=str(cache/"fallback.log"))
    cmd = launcher.desktop_command(app, home, profile, peer, False)
    check(cmd[1:] == ["--root", str(home/profile), "--sample", str(launcher.SEED), "--open",
                      "chat.screen", "--peer", str(cap.PEER), "--day"], "Unexpected sample command")
    log = cache/"app.log"
    out.mkdir()
    info = dict(case=case, observations={}, errors=[])
    try:
        with cap.process(["openbox", "--sm-disable"]):
            cap.wait_until(lambda: "window id #" in cap.command("xprop", "-root", "_NET_SUPPORTING_WM_CHECK"),
                           "Window manager unavailable")
            p.enable()
            with log.open("wb") as stream, cap.process(cmd, env, stream) as child:
                cap.verify(child, cmd)
                win = cap.Window(child.pid)
                try:
                    cap.wait_ready(child, log, lambda: launcher.opened(home/profile, peer), count, 0)
                    p.mapped(child.pid, app)
                    cap.wait_until(lambda: f"TopicSampleSeed|{count}|".encode() in log.read_bytes(), "Seed guard failed", 4)
                    deadline = time.monotonic()+9
                    while time.monotonic() < deadline:
                        rows = observations(log.read_bytes())
                        if expected_rows(case) <= rows.keys() and p.observe(child.pid, visible, .45):
                            break
                        time.sleep(.15)
                    time.sleep(.65)
                    p.active(win)
                    info["visible"] = p.observe(child.pid, visible, 2)
                    win.snapshot(out/"window.png")
                    cap.verify(child, cmd)
                    p.mapped(child.pid, app)
                    info["observations"] = observations(log.read_bytes())
                    validate(case, info["observations"])
                    check(info["visible"], "Stress Lab header, editor or list row missing")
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
        info["fallback_lines"] = len((cache/"fallback.log").read_bytes().splitlines())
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
    fixture.CONTENT["text"].update(author=AUTHOR, qaCreated=TITLES[2], qaRenamed=TITLES[3], topicQA="a2769328")
    summary = dict(builds=builds, cases={}, errors=[])
    with tempfile.TemporaryDirectory(prefix="topic-sample-") as root:
        seed = Path(root)/"input"
        for case, count in CASES.items():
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
                    pair[label] = dict(errors=[str(exc)[:112]], observations={})
                problems = pair[label]["errors"]
                summary["errors"].extend(name+" "+error for error in problems)
                print(name, problems or sorted(pair[label]["observations"]), flush=True)
            a, b = pair["before"], pair["after"]
            pair["equal"] = not (a["errors"] or b["errors"]) and a["observations"] == b["observations"]
            if not pair["equal"]:
                summary["errors"].append(case+" missing or unequal observations")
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
