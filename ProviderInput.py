#!/usr/bin/env python3
"""Sample-only inputs for Telegram d0659e225 in a disposable Linux source copy.

    python3 Fixture30.py apply CHECKOUT [--dry-run]
    python3 Fixture30.py seed CHECKOUT NEW_SEED_DIR
    python3 Fixture30.py undo CHECKOUT [--dry-run]

Use the same inputs for both builds with --sample-account and the bundled
frame provider. Use a fresh profile in an offline namespace for each run,
launcher.isolated(..., 0), count >= 6 and the standard desktop_command.
TG_SAMPLE_HEADERS=topic or tabs uses 8597704992. For saved or search, set
both TG_OFFLINE_SEED_STRESS_PEER and --peer to 7770001. The saved route
uses Ctrl+F. The search route invokes its installed handler once. Day/night
comes from the launcher. TG_SAMPLE_TINT=1 marks just sample emoji 8820001
as single-color. Set TG_HEADER_ROLE only to probe a plain topic and the absence of a shared provider.
"""
import argparse
import hashlib
from pathlib import Path
import runpy


HELPERS = Path("packages/TelegramHelpers/Sources/TelegramHelpers")
STRESS = HELPERS / "OfflineAccountStress.swift"
SEED = HELPERS / "OfflineAccountSeed.swift"
CHAT = Path("packages/ChatUI/Sources/ChatUI/ChatController.swift")
HASHES = {
    STRESS: "b43fe984843721da1759436bcce4e71934d4976cde508c6759cfa8c83eeac21c",
    SEED: "9c25b586ef46340597d59f2a3a591c194cdf0f3a16e79d91f0d8fa725589b9cd",
    CHAT: "c3bbc733ddf6815443a6016e3d7ee5d8bc025e023151e54a5b73ef3279a2fb66",
}
# Git blob IDs for Capture.load_tools and the independent seed command.
TOOLS = {
    "fixtures.py": "3a55e1e8f2e6459093577bf83c17a06c99c2feab",
    "launcher.py": "4a4aeaf396ba7bb4a3e525897a84e7f212c63c35",
    "history.json": "0a32411d3550b8ed1404716de863f10a34fc5677",
    "content.json": "53892536222f1131a8bea318ab6ccdbad08a4086",
}


def edits():
    anchor = "extension OfflineAccountSeed {\n"
    yield STRESS, anchor, anchor + r'''    public static func sampleHeader(_ account: EnginePeer.Id, _ peer: EnginePeer.Id) -> String? {
        let env = ProcessInfo.processInfo.environment
        guard account == selfId, let profile = env["TG_ISOLATED_PROFILE"], profile.hasPrefix("stress-"),
              let root = env["TG_OFFLINE_SEED_STRESS_ROOT"], let seed = env["TG_OFFLINE_SEED"],
              env["TG_OFFLINE_SEED_STRESS_RATE"] == "0",
              (Int(env["TG_OFFLINE_SEED_STRESS"] ?? "0") ?? 0) >= 6,
              let target = env["TG_OFFLINE_SEED_STRESS_PEER"], target == String(peer.toInt64()),
              let route = env["TG_HEADER_FIXTURE"] ?? env["TG_SAMPLE_HEADERS"] else { return nil }
        let theme = env["TG_OFFLINE_SEED_STRESS_THEME"] == "night" ? "--night" : "--day"
        let args = ["--root", "\(root)/\(profile)", "--sample", seed, "--open", "chat.screen", "--peer", target, theme]
        guard ProcessInfo.processInfo.arguments.dropFirst().elementsEqual(args) else { return nil }
        switch route {
        case "topic", "tabs", "pinned": return peer.toInt64() == 8_597_704_992 ? route : nil
        case "saved", "search": return peer == selfId ? route : nil
        default: return nil
        }
    }

    static func sampleSingleColor(_ id: Int64) -> Bool {
        guard id == 8_820_001, ProcessInfo.processInfo.environment["TG_SAMPLE_TINT"] == "1" else { return false }
        return sampleHeader(selfId, selfId) != nil || sampleHeader(selfId, EnginePeer.Id(Int64(8_597_704_992))) != nil
    }

'''
    anchor = ".CustomEmoji(isPremium: false, isSingleColor: false, alt: alt,"
    yield SEED, anchor, anchor.replace("isSingleColor: false", "isSingleColor: sampleSingleColor(id)")
    # Same Postbox layout as ChatForumTopicEditTests. All three threads have
    # messages, including the actual origin of Guidance at Cloud message 2.
    anchor = "        func populate(_ transaction: EngineTestTransaction) {\n"
    yield STRESS, anchor, """        private struct HeaderTopics: Codable {
            let validIndexBoundary: EngineTestStoredPeerThreadCombinedState.Index?
        }

        private func headerMessages(_ peer: EnginePeer.Id) -> [EngineTestStoreMessage] {
            let saved = peer == selfId, pinned = OfflineAccountSeed.sampleHeader(selfId, peer) == "pinned"
            return (1 ... count).map { n in
                let mark = pinned && n == 2
                let id = EngineMessage.Id(peerId: peer, namespace: Namespaces.Message.Cloud, id: Int32(n))
                let thread: Int64? = saved ? nil : Int64(1 + (n - 1) % 3)
                return EngineTestStoreMessage(id: id, customStableId: nil, globallyUniqueId: nil, groupingKey: nil,
                    threadId: thread, timestamp: epoch - Int32(count - n), flags: saved ? [] : [.Incoming],
                    tags: mark ? .pinned : [], globalTags: [], localTags: [], forwardInfo: nil, authorId: saved ? selfId : authors[1],
                    text: mark ? "Orbit \\u{1F600} pinned" : "Orbit sample \\(n)", attributes: mark ? [TextEntitiesMessageAttribute(entities: [MessageTextEntity(range: 6 ..< 8, type: .CustomEmoji(stickerPack: nil, fileId: 8_820_001))])] : [], media: [])
            }
        }

""" + anchor + """            let forum = OfflineAccountSeed.sampleHeader(selfId, peers[0]) != nil
            if OfflineAccountSeed.sampleHeader(selfId, selfId) != nil {
                transaction.updatePeerChatListInclusion(selfId, inclusion: .ifHasMessagesOrOneOf(groupId: .root, pinningIndex: nil, minTimestamp: nil))
                _ = transaction.addMessages(headerMessages(selfId), location: .UpperHistoryBlock)
                transaction.closeHistoryRange(peerId: selfId, threadId: nil, namespace: Namespaces.Message.Cloud, space: .everywhere, range: 1 ... Int32.max)
                transaction.closeHistoryRange(peerId: selfId, threadId: nil, namespace: Namespaces.Message.Cloud, space: .tag(.pinned), range: 1 ... Int32.max)
            }
"""
    anchor = "id: Int32($0 + 1)) }\n                transaction.updatePeerCachedData(peerIds: [peer])"
    yield STRESS, anchor, anchor.replace(") }\n", ") } ?? (OfflineAccountSeed.sampleHeader(selfId, peer) == \"pinned\" ? EngineMessage.Id(peerId: peer, namespace: Namespaces.Message.Cloud, id: 2) : nil)\n")
    anchor = "                let messages = (1 ... count).map { message(peer, number: $0, tick: 0) }"
    yield STRESS, anchor, """                if forum && group {
                    let edge = EngineTestStoredPeerThreadCombinedState.Index(timestamp: 0, threadId: 0, messageId: 1)
                    if let data = EngineCodableEntry(HeaderTopics(validIndexBoundary: edge)) {
                        transaction.setPeerThreadCombinedState(peerId: peer, state: EngineTestStoredPeerThreadCombinedState(data: data, validIndexBoundary: edge))
                    }
                }
                let messages = forum && group ? headerMessages(peer) : (1 ... count).map { message(peer, number: $0, tick: 0) }"""
    anchor = "                    transaction.closeHistoryRange(peerId: peer, threadId: nil, namespace: Namespaces.Message.Cloud, space: tag.map { .tag($0) } ?? .everywhere, range: 1 ... Int32.max)"
    yield STRESS, anchor, anchor + """
                    if forum && group {
                        transaction.closeHistoryRange(peerId: peer, threadId: 2, namespace: Namespaces.Message.Cloud, space: tag.map { .tag($0) } ?? .everywhere, range: 1 ... Int32.max)
                    }"""
    yield STRESS, "            topicsAndStories(transaction)\n", "            topicsAndStories(transaction, customTopic: forum)\n"
    yield STRESS, "func topicsAndStories(_ transaction: EngineTestTransaction)", "func topicsAndStories(_ transaction: EngineTestTransaction, customTopic: Bool)"
    yield STRESS, "info: .init(title: title, icon: nil, iconColor:", 'info: .init(title: customTopic && i == 0 ? "General" : title, icon: customTopic && i == 1 && ProcessInfo.processInfo.environment["TG_HEADER_ROLE"] != "plain" ? 8_820_001 : nil, iconColor:'

    anchor = "import DocumentXPC\n"
    yield CHAT, anchor, anchor + """#if SAMPLE_ACCOUNT && os(Linux)
import enum TelegramHelpers.OfflineAccountSeed
#endif
"""
    # The CLI only accepts a peer. Supply a native forum location and mode,
    # leaving the regular thread lookup, title, playback and history intact.
    anchor = "        return { page in\n            let chat = ChatController(page: page, context: context, chatLocation: location, mode: mode, focusTarget: args.native(\"focus\"),"
    yield CHAT, anchor, """        return { page in
            #if SAMPLE_ACCOUNT && os(Linux)
            var location = location, mode = mode
            if OfflineAccountSeed.sampleHeader(context.peerId, location.peerId) == "topic", case let .peer(id) = location {
                let origin = EngineMessage.Id(peerId: id, namespace: Namespaces.Message.Cloud, id: 2)
                location = .thread(.init(peerId: id, threadId: 2, channelMessageId: nil,
                    isChannelPost: false, isForumPost: true, isMonoforumPost: false,
                    maxMessage: nil, maxReadIncomingMessageId: nil, maxReadOutgoingMessageId: nil,
                    unreadCount: 0, initialFilledHoles: IndexSet(), initialAnchor: .automatic, isNotAvailable: false))
                mode = .thread(mode: .topic(origin: origin))
                NSLog("HeaderFixture: topic 2")
            }
            #endif
            let chat = ChatController(page: page, context: context, chatLocation: location, mode: mode, focusTarget: args.native("focus"),"""
    # After the initial account state has resolved, provide the same forum
    # list and local saved tag as the earlier fixture. The regular header
    # subscriptions, panel sources, documents and playback stay intact.
    anchor = "            show(genericView.inputView.ready.get() |> filter { $0 } |> take(1)) { chat, _ in ChatHistoryTrace.mark(\"Loom chat ready\"); chat.page?.readyOnce() }"
    yield CHAT, anchor, anchor + r'''
            #if SAMPLE_ACCOUNT && os(Linux)
            if let route = OfflineAccountSeed.sampleHeader(context.peerId, chatInteraction.peerId) {
                if route == "tabs" {
                    let role = ProcessInfo.processInfo.environment["TG_HEADER_ROLE"] ?? ""
                    if role == "missing" { FrameSource.install(nil) }
                    if role == "plain" || role == "missing" {
                        NSLog("HeaderFixture: input=%@ provider=%d", role, FrameSource.shared == nil ? 0 : 1)
                    }
                    let source = chatListViewForLocation(chatListLocation: .forum(peerId: chatInteraction.peerId),
                                                         location: .Initial(0, nil), filter: nil, account: context.account)
                    show(source) { chat, view in
                        let items = Array(view.list.items.reversed())
                        NSLog("HeaderFixture: forum items=%d", items.count)
                        chat.mutateState {
                            $0.header.savedTopicLayout = .horizontal
                            $0.header.topics = items
                        }
                    }
                } else if route == "saved" || route == "search" {
                    let id: Int64 = 8_820_001
                    show(context.engine.stickers.resolveInlineStickersLocal(fileIds: [id]) |> take(1)) { chat, files in
                        NSLog("HeaderFixture: saved files=%d", files.count)
                        guard files[id] != nil else { return }
                        let tag = SavedMessageTags.Tag(reaction: .custom(id), title: "Orbit QA", count: 3)
                        chat.mutateState { $0.header.savedTags = .init(tags: [tag], files: files) }
                        if route == "search", let page = chat.page {
                            chat.show(page.viewOnStage |> filter { $0 } |> take(1)) { chat, _ in
                                if !chat.chatInteraction.presentation.searchMode.inSearch {
                                    chat.genericView.bubblesView.searchHandler?()
                                }
                            }
                        }
                    }
                }
            }
            #endif'''


def patch(root, undo, dry_run):
    source = {}
    for name in HASHES:
        path = root / name
        if path.resolve() != path or not path.is_file() or path.stat().st_nlink != 1:
            raise SystemExit(f"Expected isolated regular file: {name}")
        source[name] = path.read_bytes().decode("utf-8")
    result = source.copy()
    steps = list(edits())
    for name, old, new in (reversed(steps) if undo else steps):
        if undo:
            old, new = new, old
        if result[name].count(old) != 1:
            raise SystemExit(f"Expected one edit site in {name}")
        result[name] = result[name].replace(old, new, 1)
    for name, sha in HASHES.items():
        original = (result if undo else source)[name]
        if hashlib.sha256(original.encode()).hexdigest() != sha:
            raise SystemExit(f"Expected d0659e225 input: {name}")
    for name, data in result.items():
        if not dry_run:
            (root / name).write_bytes(data.encode())
        print("checked" if dry_run else "restored" if undo else "patched", name)


def seed(root, out):
    folder = root / "tools/stress-chat"
    for name, blob in TOOLS.items():
        path = folder / name
        if path.resolve() != path or not path.is_file():
            raise SystemExit(f"Expected isolated input: {name}")
        data = path.read_bytes()
        if hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest() != blob:
            raise SystemExit(f"Expected d0659e225 stress input: {name}")
    fixtures = runpy.run_path(str(folder / "fixtures.py"))
    if fixtures["CONTENT"]["topics"] != ["Orbit", "Guidance", "Telemetry"]:
        raise SystemExit("Unexpected sample topics")
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    rows = [dict(kind="text", author=1, reactions=1, text=f"Orbit sample {i}") for i in range(1, 7)]
    fixtures["prepare"](out, rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="action", required=True)
    for action in ("apply", "undo", "seed"):
        command = commands.add_parser(action)
        command.add_argument("checkout", type=Path)
        if action == "seed":
            command.add_argument("output", type=Path)
        else:
            command.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if args.action == "seed":
        seed(args.checkout.resolve(), args.output)
    else:
        patch(args.checkout.resolve(), args.action == "undo", args.dry_run)


if __name__ == "__main__":
    main()
