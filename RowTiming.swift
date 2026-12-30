import ChatModeTypes
import Dispatch
import Foundation
import Glibc
import LoomCore
import TelegramCore
import XCTest
@testable import ChatListUI

final class RowTimingTests: ChatListTestCase {
    private struct Row {
        let entry: UIChatListEntry
        let key: String
        let icon: Int64?
    }

    private func cpuTime() -> UInt64 {
        var t = timespec()
        precondition(clock_gettime(CLOCK_THREAD_CPUTIME_ID, &t) == 0)
        return UInt64(t.tv_sec) * 1_000_000_000 + UInt64(t.tv_nsec)
    }

    func testSpokenRows() throws {
        installChatListActions()
        let strings = macEnglishStrings()
        XCTAssertNotNil(strings["Chat.Service.Group.TopicCreated.Icon"])
        XCTAssertNotNil(strings["Chat.Service.Group.TopicEdited.Icon"])
        applyMacEnglishStrings(strings)
        let patched = ProcessInfo.processInfo.environment["ROW_VERSION"] == "patched"
        let context = DownloadsContext()
        let dates = ChatListLoomRows.DateCache()
        let items = ChatListLoomBench.sampleItems(ChatListLoomBench.sampleUsers(32), base: 1_700_000_000)
        let ascii = ChatListLoomBench.sampleTexts + ["Keep ~~42~~ as typed"]
        let unicode = ["更新の予定です", "Добрый день 👩🏽‍💻", "مرحبا بالعالم", "Cafe\u{301}", "  Место встречи  ", "第 1 行\n第 2 行", String(repeating: "消息 ", count: 100)]
        var plain: [Row] = [], international: [Row] = [], mixed: [Row] = [], icons: [Row] = []
        for (i, item) in items.enumerated() {
            let original = try XCTUnwrap(item.messages.first?._asMessage())
            func row(_ message: EngineRawMessage, icon: Int64? = nil) -> Row {
                let updated = item.withUpdatedCommunitySummary(messages: [EngineMessage(message)], readCounters: item.readCounters)
                let entry = ChatListLoomBench.sampleEntry(updated, index: i, mix: "")
                return Row(entry: entry, key: ChatListLoomRows.key(entry.stableId), icon: icon)
            }
            plain.append(row(original.withUpdatedText(ascii[i % ascii.count])))
            international.append(row(original.withUpdatedText(unicode[i % unicode.count])))
            let id = 5_300_001_164_372_958_721 + Int64(i)
            let action: TelegramMediaActionType = i.isMultiple(of: 2)
                ? .topicCreated(title: "April 🚀 ~~\(id)~~", iconColor: 0, iconFileId: id)
                : .topicEdited(components: [.iconFileId(id), .title("Ignored edit")])
            let service = original.withUpdatedText("").withUpdatedAuthor(original.peers[original.id.peerId])
                .withUpdatedMedia([TelegramMediaAction(action: action)])
            icons.append(row(service, icon: id))
            switch i {
            case 14, 31:
                mixed.append(icons[i])
            case 4, 17:
                let emoji = MessageTextEntity(range: 0..<2, type: .CustomEmoji(stickerPack: nil, fileId: id))
                mixed.append(row(original.withUpdatedText("🚀 Ready ~~42~~").withUpdatedAttributes([TextEntitiesMessageAttribute(entities: [emoji])])))
            default:
                mixed.append(i.isMultiple(of: 3) ? international[i] : plain[i])
            }
        }

        func record(_ row: Row) -> LoomRecord {
            guard case let .record(fields)? = ChatListLoomRows.record(row.entry, key: row.key, groupId: .root, context: context, width: 360, dates: dates) else {
                preconditionFailure("Missing chat row")
            }
            return fields
        }
        @inline(never) func consume(_ rows: [Row], passes: Int) -> Int {
            var total = 0
            for _ in 0..<passes {
                for row in rows {
                    guard case let .string(spoken)? = record(row)["spoken"] else { preconditionFailure("Missing spoken value") }
                    total &+= spoken.utf8.count
                }
            }
            return total
        }
        let sets = [("plain", plain), ("unicode", international), ("mixed", mixed), ("icons", icons)]
        for (name, rows) in sets {
            var total = 0
            for row in rows {
                let fields = record(row)
                let preview = try XCTUnwrap(fields["text"])
                let displayed = LoomSpans.plainText(preview)
                var expected = displayed.trimmingCharacters(in: .whitespacesAndNewlines)
                XCTAssertFalse(expected.isEmpty)
                if let id = row.icon {
                    let mark = try XCTUnwrap(LoomSpans.parse(preview).emojis.first)
                    XCTAssertEqual(mark.id, String(id))
                    let marker = "~~\(id)~~"
                    let range = try XCTUnwrap(expected.range(of: marker))
                    if patched { expected.replaceSubrange(range, with: "…") }
                }
                XCTAssertEqual(fields["spoken"], .string(expected))
                total += expected.utf8.count
            }
            XCTAssertEqual(consume(rows, passes: 2), 2 * total)
            print("ROW_CHECK \(name) \(rows.count) \(total)")
        }

        let passes = 8
        for round in 0..<20 {
            for i in sets.indices {
                let (name, rows) = sets[(i + round) % sets.count]
                let start = DispatchTime.now().uptimeNanoseconds
                let cpu = cpuTime()
                let sum = consume(rows, passes: passes)
                let cpuNS = cpuTime() - cpu
                let wallNS = DispatchTime.now().uptimeNanoseconds - start
                print("ROW_TIME \(name) \(round) \(passes * rows.count) \(wallNS) \(cpuNS) \(sum)")
            }
        }
    }
}
