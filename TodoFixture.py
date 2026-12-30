#!/usr/bin/env python3
"""Sample-only Telegram Linux driver at a27693284. No build, download or account access.

    TodoFixture.py apply SOURCE [--dry-run]
    TodoFixture.py undo SOURCE [--dry-run]
    TodoFixture.py run SOURCE BEFORE/Telegram AFTER/Telegram NEW_OUTPUT

Apply once, leaving ChatModeTypes untouched. Build both disposable bundles
with --sample-account. Run unprivileged under unshare --net with Capture.py
and PanelFocus.py alongside this script.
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
CASES = {"added": 2, "single": 3, "done": 4, "reopened": 5}
AUTHOR = "Ива 🚀"
TITLE = "План 🚀"


def check(ok, message):
    if not ok:
        raise RuntimeError(message)


# Four snapshots of one conversation. Only the last event becomes the list
# preview and the initial keyboard reply target. All emoji are in OfflineAccountSeed.
INPUT = r'''
        private var todoSample: Bool {
            let env = ProcessInfo.processInfo.environment
            return ProcessInfo.processInfo.arguments.contains("--sample")
                && env["TG_ISOLATED_PROFILE"]?.hasPrefix("stress-") == true
                && env["TG_TODO_FIXTURE"] == "a27693284" && env["TG_OFFLINE_SEED_STRESS_PEER"] == "8597704992"
                && rate == 0 && (2...5).contains(count) && label("todoQA") == "a27693284"
        }

        private func todoMessages(_ peer: EnginePeer.Id) -> [EngineTestStoreMessage] {
            func key(_ n: Int) -> EngineMessage.Id {
                EngineMessage.Id(peerId: peer, namespace: Namespaces.Message.Cloud, id: Int32(n))
            }
            func task(_ id: Int32, _ name: String, _ style: MessageTextEntityType,
                      _ emoji: String, _ fileId: Int64) -> TelegramMediaTodo.Item {
                let start = name.utf16.count + 1
                let value = name + " " + emoji
                return .init(text: value, entities: [
                    .init(range: 0..<name.utf16.count, type: style),
                    .init(range: start..<value.utf16.count, type: .CustomEmoji(stickerPack: nil, fileId: fileId))
                ], id: id)
            }
            let first = task(73, "Код 🚀", .Bold, "😀", 8_820_001)
            let middle = task(11, "UI", .Italic, "🎂", 8_820_002)
            let last = task(7, "Тест", .Strikethrough, "👍", 8_820_003)
            var tasks = [TelegramMediaTodo.Item(text: "Scope", entities: [], id: 41), first, middle]
            if count >= 3 { tasks.append(last) }
            let marked: [Int32] = [7, 73]
            let completed: [TelegramMediaTodo.Completion] = count == 4 ? marked.map {
                .init(id: $0, date: epoch, completedBy: authors[1])
            } : []
            let list = TelegramMediaTodo(flags: [.othersCanAppend, .othersCanComplete], text: label("qaTitle"),
                                         textEntities: [], items: tasks, completions: completed)
            let events: [TelegramMediaActionType] = [
                .todoAppendTasks([first, middle]),
                .todoAppendTasks([last]),
                .todoCompletions(completed: marked, incompleted: []),
                .todoCompletions(completed: [], incompleted: marked)
            ]
            NSLog("TodoSampleSeed|\(count)|")
            return (1...count).map { n in
                let mine = n == 3 || n == 5
                let data: EngineRawMedia
                var attributes: [EngineMessage.Attribute] = []
                if n == 1 {
                    data = list
                } else {
                    data = TelegramMediaAction(action: events[n - 2])
                    attributes.append(ReplyMessageAttribute(messageId: key(1), threadMessageId: nil,
                        quote: nil, isQuote: false, innerSubject: nil))
                }
                return EngineTestStoreMessage(id: key(n), customStableId: nil, globallyUniqueId: nil, groupingKey: nil,
                    threadId: 1, timestamp: epoch - Int32(count - n), flags: mine ? [] : [.Incoming],
                    tags: [], globalTags: [], localTags: [], forwardInfo: nil, authorId: mine ? selfId : authors[1],
                    text: "", attributes: attributes, media: [data])
            }
        }

'''

# Only custom emoji reach the actual preview marks. Also ask the public
# serviceMessageText API for the raw style entities on this same list message.
TRACE = r'''
#if SAMPLE_ACCOUNT && os(Linux)
public enum TodoSampleObserver {
    public static func accepts(_ message: EngineRawMessage?) -> Bool {
        guard let message, message.id.peerId.toInt64() == 8_597_704_992, (2...5).contains(message.id.id),
              message.replyAttribute?.messageId.id == 1, message.media.first is TelegramMediaAction else { return false }
        let env = ProcessInfo.processInfo.environment
        return ProcessInfo.processInfo.arguments.contains("--sample")
            && env["TG_ISOLATED_PROFILE"]?.hasPrefix("stress-") == true
            && env["TG_TODO_FIXTURE"] == "a27693284" && env["TG_OFFLINE_SEED_STRESS_RATE"] == "0"
    }

    public static func mark(_ kind: String, _ start: Int, _ length: Int, _ symbol: String = "") -> String {
        "\(kind),\(start),\(length),\(Data(symbol.utf8).base64EncodedString())"
    }

    public static func log(_ route: String, _ message: EngineRawMessage, _ text: String, _ marks: [String]) {
        let encoded = Data(text.utf8).base64EncodedString()
        NSLog("TodoSample|\(route)|\(message.id.id)|\(encoded)|\(marks.joined(separator: ";"))|")
    }

    public static func preview(_ route: String, _ message: EngineRawMessage, _ value: ChatListPreviewText) {
        log(route, message, value.text, value.marks.compactMap { item in
            guard case let .emoji(id, marker, _) = item.style else { return nil }
            return mark("emoji\(id)", item.location, item.length, marker)
        })
    }

    public static func raw(_ message: EngineRawMessage, _ context: any AccountContextProtocol) {
        let (text, entities, _) = serviceMessageText(message, context: context)
        log("raw", message, text, entities.map { item in
            let kind: String
            switch item.type {
            case .Bold: kind = "bold"
            case .Italic: kind = "italic"
            case .Strikethrough: kind = "strike"
            case let .CustomEmoji(_, id): kind = "emoji\(id)"
            default: kind = "unexpected"
            }
            return mark(kind, item.range.lowerBound, item.range.count)
        })
    }
}
#endif

'''


def edits():
    anchor = "        func populate(_ transaction: EngineTestTransaction) {\n"
    yield STRESS, anchor, INPUT + anchor
    anchor = "                let messages = (1 ... count).map { message(peer, number: $0, tick: 0) }"
    yield STRESS, anchor, anchor.replace("= (1", "= group && todoSample ? todoMessages(peer) : (1")
    anchor = "public struct ChatReplyThumbnail {"
    yield REPLY, anchor, TRACE + anchor
    anchor = "                var preview = chatListPreviewText(context: context, for: message, isReplied: true, innerSubject: subject)"
    yield REPLY, anchor, anchor + r'''
                #if SAMPLE_ACCOUNT && os(Linux)
                if forceClassic, parent == nil, TodoSampleObserver.accepts(message) {
                    TodoSampleObserver.preview("reply", message, preview)
                }
                #endif'''
    # When the chat row shows forum chips it renders topicPreview's own call.
    anchor = "        let text = chatListPreviewText(context: context, for: message, draft: draft)"
    yield LIST, anchor, anchor + r'''
        #if SAMPLE_ACCOUNT && os(Linux)
        if TodoSampleObserver.accepts(message) {
            TodoSampleObserver.preview("list", message, text)
        }
        #endif'''
    anchor = "            let text = chatListPreviewText(context: context, for: message, album: messages, renderedPeer: renderedPeer, draft: draft)"
    yield LIST, anchor, anchor + r'''
            #if SAMPLE_ACCOUNT && os(Linux)
            if let message, TodoSampleObserver.accepts(message) {
                if !topics { TodoSampleObserver.preview("list", message, text) }
                TodoSampleObserver.raw(message, context)
            }
            #endif'''
    anchor = "        return ChatLoomHistoryServiceItem(size, entry: entry, interaction: interaction, presentation: presentation, message: message,\n"
    yield HISTORY, anchor, r'''        #if SAMPLE_ACCOUNT && os(Linux)
        if TodoSampleObserver.accepts(message) {
            TodoSampleObserver.log("history", message, spans.string, spans.emojis.map { emoji in
                let marker: String
                if case let .attribute(value) = emoji.sticker.source { marker = value.emoji } else { marker = "" }
                return TodoSampleObserver.mark("emoji\(emoji.fileId)", emoji.range.location, emoji.range.length, marker)
            })
        }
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
        check(hashlib.sha1(b"blob %d\0" % len(data)+data).hexdigest() == expected, f"Expected a27693284 {name}")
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
    pattern = rb"TodoSample\|(list|reply|raw|history)\|([2345])\|([^|\r\n]*)\|([^|\r\n]*)\|"
    for route, number, encoded, marks in sorted(set(re.findall(pattern, data))):
        item = dict(text=base64.b64decode(encoded, validate=True).decode(), marks=[])
        for raw in marks.split(b";") if marks else []:
            kind, start, length, marker = raw.split(b",")
            item["marks"].append(dict(kind=kind.decode(), start=int(start), length=int(length),
                                      original=base64.b64decode(marker, validate=True).decode()))
        if route != b"raw":
            item["marks"].sort(key=lambda m: m["start"])
            # Keep the actual layout placeholders as well as readable content.
            item["layout"] = item["text"]
            units = item["layout"].encode("utf-16-le")
            for m in reversed(item["marks"]):
                begin, size = 2*m["start"], 2*m["length"]
                units = units[:begin] + m["original"].encode("utf-16-le") + units[begin+size:]
            item["text"] = units.decode("utf-16-le")
        rows.setdefault(route.decode()+number.decode(), []).append(item)
    return rows


def utf16(text):
    return len(text.encode("utf-16-le")) // 2


def expected(n, raw):
    # Independent English oracle. The action IDs are [7, 73], whereas the
    # checklist order is [41, 73, 11, 7]. No other item belongs in the last two.
    other = AUTHOR + " 2"
    text = {
        2: f"{other} added new tasks 'Код 🚀 😀', 'UI 🎂' to '{TITLE}'.",
        3: f"You added a new task 'Тест 👍' to '{TITLE}'.",
        4: f"{other} marked 'Код 🚀 😀', 'Тест 👍' as done.",
        5: "You marked 'Код 🚀 😀', 'Тест 👍' as not done.",
    }[n]
    result = dict(text=text, marks=[])
    marks = result["marks"]
    for part, style, marker, file_id in (("Код 🚀", "bold", "😀", 8820001), ("UI", "italic", "🎂", 8820002),
                                         ("Тест", "strike", "👍", 8820003)):
        if marker not in text:
            continue
        if raw:
            marks.append(dict(kind=style, start=utf16(text[:text.index(part)]), length=utf16(part), original=""))
        marks.append(dict(kind=f"emoji{file_id}", start=utf16(text[:text.index(marker)]),
                          length=utf16(marker), original="" if raw else marker))
        if not raw:
            text = text.replace(marker, "🤡")
    if not raw:
        result["layout"] = text
    return result


def required(count):
    return {f"history{n}" for n in range(2, count+1)} | {f"list{count}", f"raw{count}"}


def validate(count, rows):
    targets = required(count) | {f"reply{count}"}
    check(rows.keys() == targets, "Unexpected or missing observations " + str(sorted(targets ^ rows.keys())))
    for key, records in rows.items():
        check(records == [expected(int(key[-1]), key.startswith("raw"))], f"Wrong text or UTF-16 ranges in {key}")


def visible(nodes):
    # PanelFocus inspects only the isolated process. Save sample-derived names only.
    if not p.toggle(nodes):
        return None
    rail = [n for r, n, b, _ in nodes if r == "push button" and b[0] < 30 and n.split(",")[0] == "Stress Lab"]
    head = [n for r, n, b, _ in nodes if r == "push button" and b[0] >= 300 and b[1] < 36
            and n.split(",")[0] == "Stress Lab"]
    if len(rail) != 1 or len(head) != 1:
        return None
    names = [n for r, n, b, _ in nodes if r == "push button" and b[0] >= 300 and b[1] > p.H//2]
    history = [dict(bounds=b, label=n) for r, n, b, _ in nodes if r == "panel" and b[0] >= 300
               and b[1]+b[3] > 60 and b[1] < p.H-54 and any(word in n for word in ("Код", "Тест", TITLE))]
    return dict(rail=rail[0], history=history, panel="Discard" in names,
                reply=[n for n in names if n.startswith("Reply to ")])


def reply_panel(nodes):
    view = visible(nodes)
    if view and view["panel"]:
        return view


def reply_target(child, win):
    # Ask the keyboard to reply to the newest service row, loaded with its
    # checklist. A nested stored reply would omit second-level associations.
    p.active(win)
    cap.command("xdotool", "key", "--clearmodifiers", "ctrl+Up")
    p.observe(child.pid, reply_panel, 5)
    time.sleep(.65)
    p.active(win)
    return p.observe(child.pid, reply_panel, 2)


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
    env.update(TG_TODO_FIXTURE="a27693284", TG_RUST_ONLY="0", LD_LIBRARY_PATH=str(app.parent),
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
                    cap.wait_until(lambda: f"TodoSampleSeed|{count}|".encode() in log.read_bytes(), "Seed guard failed", 4)
                    deadline = time.monotonic()+8
                    while time.monotonic() < deadline:
                        rows = observations(log.read_bytes())
                        if required(count) <= rows.keys() and p.observe(child.pid, visible, .45):
                            break
                        time.sleep(.15)
                    time.sleep(.65)
                    p.active(win)
                    info["visible"] = p.observe(child.pid, visible, 3)
                    win.snapshot(out/"window.png")
                    info["observations"] = observations(log.read_bytes())
                    check(info["visible"] and not info["visible"]["panel"], "Expected the plain Stress Lab window")
                    check(not any(k.startswith("reply") for k in info["observations"]), "Unexpected initial reply")
                    info["answer"] = reply_target(child, win)
                    win.snapshot(out/"reply.png")
                    cap.verify(child, cmd)
                    p.mapped(child.pid, app)
                    info["observations"] = observations(log.read_bytes())
                    validate(count, info["observations"])
                    check(info["answer"], "No visible reply accessory")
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
    fixture.CONTENT["text"].update(author=AUTHOR, qaTitle=TITLE, todoQA="a27693284")
    fixture.CONTENT["topics"] = ["General"]
    summary = dict(builds=builds, cases={}, errors=[])
    with tempfile.TemporaryDirectory(prefix="todo-sample-") as root:
        seed = Path(root)/"input"
        for case, count in CASES.items():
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
