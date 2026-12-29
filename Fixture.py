#!/usr/bin/env python3
"""Reversible test inputs for Telegram fe170385 in a disposable Linux checkout.

    python3 Fixture.py apply CHECKOUT
    python3 Fixture.py seed CHECKOUT NEW_SEED_DIR   # optional with Header.py
    python3 Fixture.py undo CHECKOUT

Build with --sample-account. Use launcher.isolated(..., 0), count >= 6,
an empty isolated profile and a disconnected network namespace per run.
TG_SAMPLE_HEADERS=topic,tabs uses peer 8597704992. saved,search use 7770001.
saved waits for Ctrl+F. search calls the installed search button handler once.
The script does not build, start the app or change any ChatHeaderPanels code.
"""
import argparse
import hashlib
import runpy
from pathlib import Path


UI = Path("packages/ChatUI/Sources/ChatUI")
STRESS = Path("packages/TelegramHelpers/Sources/TelegramHelpers/OfflineAccountStress.swift")
CHAT = UI / "ChatController.swift"
HEADER = UI / "ChatController+Header.swift"
HASHES = {
    STRESS: "6fb7e015f7e5c0347a77f6dcb2728162b19fd63f404b196ad0cb435bfdf4fa75",
    CHAT: "60a2a24025b5357778f583c2ae5c09109ec5045224eaeda4f7474f6af0e7045a",
    HEADER: "2714338525a3cbb6065bd18aab0acbdba65b2748d21adef1255c252c92467d1c",
}


def edits():
    # One shared opt-in gate in the sample-only module. Never select by title.
    anchor = "extension OfflineAccountSeed {\n"
    yield STRESS, anchor, anchor + """    public static func sampleHeader(_ account: PeerId, _ peer: PeerId) -> String? {
        let env = ProcessInfo.processInfo.environment
        guard account == selfId, ProcessInfo.processInfo.arguments.contains("--sample"),
              env["TG_ISOLATED_PROFILE"]?.isEmpty == false,
              env["TG_OFFLINE_SEED_STRESS_RATE"] == "0",
              (Int(env["TG_OFFLINE_SEED_STRESS"] ?? "0") ?? 0) >= 6,
              env["TG_OFFLINE_SEED_STRESS_PEER"] == String(peer.toInt64()),
              let route = env["TG_HEADER_FIXTURE"] ?? env["TG_SAMPLE_HEADERS"] else { return nil }
        switch route {
        case "topic", "tabs": return peer.toInt64() == 8_597_704_992 ? route : nil
        case "saved", "search": return peer == selfId ? route : nil
        default: return nil
        }
    }

"""
    # Same Postbox layout as ChatForumTopicEditTests. All three threads have
    # messages, including the actual origin of Guidance at Cloud message 2.
    anchor = "        func populate(_ transaction: Transaction) {\n"
    yield STRESS, anchor, """        private struct HeaderTopics: Codable {
            let validIndexBoundary: StoredPeerThreadCombinedState.Index?
        }

        private func headerMessages(_ peer: PeerId) -> [StoreMessage] {
            let saved = peer == selfId
            return (1 ... count).map { n in
                let id = MessageId(peerId: peer, namespace: Namespaces.Message.Cloud, id: Int32(n))
                let thread: Int64? = saved ? nil : Int64(1 + (n - 1) % 3)
                return StoreMessage(id: id, customStableId: nil, globallyUniqueId: nil, groupingKey: nil,
                    threadId: thread, timestamp: epoch - Int32(count - n), flags: saved ? [] : [.Incoming],
                    tags: [], globalTags: [], localTags: [], forwardInfo: nil, authorId: saved ? selfId : authors[1],
                    text: "Orbit sample \\(n)", attributes: [], media: [])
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
    anchor = "                let messages = (1 ... count).map { message(peer, number: $0, tick: 0) }"
    yield STRESS, anchor, """                if forum && group {
                    let edge = StoredPeerThreadCombinedState.Index(timestamp: 0, threadId: 0, messageId: 1)
                    if let data = CodableEntry(HeaderTopics(validIndexBoundary: edge)) {
                        transaction.setPeerThreadCombinedState(peerId: peer, state: StoredPeerThreadCombinedState(data: data, validIndexBoundary: edge))
                    }
                }
                let messages = forum && group ? headerMessages(peer) : (1 ... count).map { message(peer, number: $0, tick: 0) }"""
    anchor = "                    transaction.closeHistoryRange(peerId: peer, threadId: nil, namespace: Namespaces.Message.Cloud, space: tag.map { .tag($0) } ?? .everywhere, range: 1 ... Int32.max)"
    yield STRESS, anchor, anchor + """
                    if forum && group {
                        transaction.closeHistoryRange(peerId: peer, threadId: 2, namespace: Namespaces.Message.Cloud, space: tag.map { .tag($0) } ?? .everywhere, range: 1 ... Int32.max)
                    }"""
    yield STRESS, "            topicsAndStories(transaction)\n", "            topicsAndStories(transaction, customTopic: forum)\n"
    yield STRESS, "func topicsAndStories(_ transaction: Transaction)", "func topicsAndStories(_ transaction: Transaction, customTopic: Bool)"
    yield STRESS, "info: .init(title: title, icon: nil, iconColor:", 'info: .init(title: customTopic && i == 0 ? "General" : title, icon: customTopic && i == 1 ? 8_820_001 : nil, iconColor:'

    anchor = "struct ChatDismissedPins: Equatable {"
    yield HEADER, anchor, """#if SAMPLE_ACCOUNT
import enum TelegramHelpers.OfflineAccountSeed

func sampleHeaderRoute(_ account: PeerId, _ peer: PeerId) -> String? {
    OfflineAccountSeed.sampleHeader(account, peer)
}
#endif

""" + anchor
    # The CLI only accepts a peer. Supply a native forum location and mode,
    # leaving the regular thread lookup, title, playback and history intact.
    anchor = "        return { page in\n            let chat = ChatController(page: page, context: context, chatLocation: location, mode: mode, focusTarget: args.native(\"focus\"),"
    yield CHAT, anchor, """        return { page in
            #if SAMPLE_ACCOUNT
            var location = location, mode = mode
            if sampleHeaderRoute(context.peerId, location.peerId) == "topic", case let .peer(id) = location {
                let origin = MessageId(peerId: id, namespace: Namespaces.Message.Cloud, id: 2)
                location = .thread(.init(peerId: id, threadId: 2, channelMessageId: nil,
                    isChannelPost: false, isForumPost: true, isMonoforumPost: false,
                    maxMessage: nil, maxReadIncomingMessageId: nil, maxReadOutgoingMessageId: nil,
                    unreadCount: 0, initialFilledHoles: IndexSet(), initialAnchor: .automatic, isNotAvailable: false))
                mode = .thread(mode: .topic(origin: origin))
                NSLog("HeaderFixture: topic 2")
            }
            #endif
            let chat = ChatController(page: page, context: context, chatLocation: location, mode: mode, focusTarget: args.native("focus"),"""
    # On a real forum the tab choice also depends on server flags and the
    # split layout. Override only the requested source and saved preference.
    anchor = "            $0.header.savedTopicLayout = FastSettings.monoforumState(peerId, account: context.peerId)"
    yield HEADER, anchor, anchor + """
            #if SAMPLE_ACCOUNT
            if sampleHeaderRoute(context.peerId, peerId) == "tabs" { $0.header.savedTopicLayout = .horizontal }
            #endif"""
    anchor = "        return combineLatest(peerView.get(), layout) |> map { view, layout in"
    yield HEADER, anchor, """        #if SAMPLE_ACCOUNT
        if sampleHeaderRoute(context.peerId, peerId) == "tabs" {
            return list(.forum(peerId: peerId)) |> map { items -> [EngineChatList.Item]? in
                NSLog("HeaderFixture: forum items=%d", items.count)
                return items
            }
        }
        #endif
""" + anchor
    # Saved tag stats normally arrive from account data. Resolve the file
    # through the real local sticker store before delivering the sample tag.
    anchor = "        let counts = engine.data.subscribe(TelegramEngine.EngineData.Item.Messages.SavedMessageTagStats(peerId: peerId, threadId: threadId)) |> distinctUntilChanged"
    yield HEADER, anchor, """        #if SAMPLE_ACCOUNT
        if sampleHeaderRoute(peerId, chatInteraction.peerId) != nil {
            let id: Int64 = 8_820_001
            return engine.stickers.resolveInlineStickersLocal(fileIds: [id]) |> map { files -> SavedMessageTagsValue in
                NSLog("HeaderFixture: saved files=%d", files.count)
                let tag = SavedMessageTags.Tag(reaction: .custom(id), title: "Orbit QA", count: 3)
                return .init(tags: [tag], files: files)
            }
        }
        #endif
""" + anchor
    anchor = "            show(genericView.inputView.ready.get() |> filter { $0 } |> take(1)) { chat, _ in chat.page?.readyOnce() }"
    yield CHAT, anchor, anchor + """
            #if SAMPLE_ACCOUNT
            if let page, sampleHeaderRoute(context.peerId, chatInteraction.peerId) == "search" {
                show(page.viewOnStage |> filter { $0 } |> take(1)) { chat, _ in
                    if !chat.chatInteraction.presentation.searchMode.inSearch {
                        chat.genericView.bubblesView.searchHandler?()
                    }
                }
            }
            #endif"""


def patch(root, undo, dry_run):
    source = {}
    for name in HASHES:
        path = root / name
        if path.resolve() != path or path.stat().st_nlink != 1:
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
            raise SystemExit(f"Expected fe170385 input: {name}")
    for name, data in result.items():
        if not dry_run:
            (root / name).write_bytes(data.encode())
        print("checked" if dry_run else "restored" if undo else "patched", name)


def seed(root, out):
    generator = root / "tools/stress-chat/fixtures.py"
    if hashlib.sha256(generator.read_bytes()).hexdigest() != "09628d3abdb22ae555f2ef132022796be39c85bf831dcd8bd3f82bbe089253a7":
        raise SystemExit("Expected fe170385 stress generator")
    fixtures = runpy.run_path(str(generator))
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
