import Dispatch
import Foundation
import Localization
import TelegramCore
import XCTest
@testable import ChatModeTypes

final class PreviewRouteTimingTests: XCTestCase {
    func testRealMessages() {
        let author = MessageTextTestFixtures.user(id: 1, firstName: "Ada")
        let me = MessageTextTestFixtures.user(id: 2, firstName: "Tom").id
        let peer = author.id
        MessageTextTestFixtures.applyStrings([
            .string(key: "Chat.Service.Group.TopicCreated", value: "The topic \"%2$@\" was created"),
            .string(key: "Chat.Service.Group.TopicCreated.Icon", value: "The topic \"%2$@\" (%1$@) was created"),
            .string(key: "Chat.Service.Group.TopicEdited.Icon", value: "%1$@ 👋 %2$@"),
            .string(key: "Chat.Service.Todo.Marked.Done", value: "{author} checked {values}."),
            .string(key: "Chat.Service.Todo.Marked.Undone", value: "{author} reopened {values}."),
            .string(key: "Chat.Service.Todo.Added.Multi", value: "{author} added {values} to {task}.")
        ])
        defer { MessageTextTestFixtures.applyStrings([]) }

        func make(_ id: Int32, _ text: String, _ media: [EngineRawMedia], answer: EngineRawMessage? = nil) -> EngineRawMessage {
            let attrs: [EngineMessage.Attribute] = answer.map {
                [ReplyMessageAttribute(messageId: $0.id, threadMessageId: nil, quote: nil, isQuote: false, innerSubject: nil)]
            } ?? []
            return MessageTextTestFixtures.message(peerId: peer, id: id, flags: [.Incoming], author: author, text: text,
                attributes: attrs, media: media, peers: EngineSimpleDictionary([peer: author]), associated: answer.map { [$0] } ?? [])
        }
        let items: [TelegramMediaTodo.Item] = [
            .init(text: "🌙", entities: [], id: 8),
            .init(text: "Skip", entities: [], id: 4),
            .init(text: "Read", entities: [.init(range: 0..<4, type: .Bold)], id: 2)
        ]
        let todo = make(2, "", [TelegramMediaTodo(flags: [], text: "Shopping list", textEntities: [], items: items, completions: [])])
        let title = "April test 👩🏽‍💻"
        let topic = make(1, "", [TelegramMediaAction(action: .topicCreated(title: title, iconColor: 0, iconFileId: nil))])
        let checklist = make(3, "", [TelegramMediaAction(action: .todoCompletions(completed: [2, 8, 2], incompleted: [4]))], answer: todo)
        let add = make(102, "", [TelegramMediaAction(action: .todoAppendTasks(items))], answer: todo)
        let reopen = make(103, "", [TelegramMediaAction(action: .todoCompletions(completed: [], incompleted: [2, 8]))], answer: todo)
        let icon: Int64 = 5300000000000000007
        let created = make(104, "", [TelegramMediaAction(action: .topicCreated(title: title, iconColor: 0, iconFileId: icon))])
        let edited = make(105, "", [TelegramMediaAction(action: .topicEdited(components: [.iconFileId(icon)]))])
        let plain = (0..<98).map { make(Int32($0 + 4), "Message number \($0)", []) }
        let feed = plain + [topic, checklist]

        func preview(_ message: EngineRawMessage) -> ChatListPreviewText {
            chatListPreviewText(accountPeerId: me, for: message)
        }
        func icons(_ value: ChatListPreviewText) -> [ChatListPreviewText.Mark] {
            value.marks.filter { if case .emoji = $0.style { return true } else { return false } }
        }
        func checkIcon(_ message: EngineRawMessage, prefix: String, suffix: String) {
            let marker = "~~\(icon)~~"
            let at = prefix.utf16.count
            let service = serviceMessageText(message, accountPeerId: me)
            XCTAssertEqual(service.0, prefix + marker + suffix)
            XCTAssertEqual(service.1, [.init(range: at..<(at + marker.utf16.count), type: .CustomEmoji(stickerPack: nil, fileId: icon))])
            let shown = preview(message)
            XCTAssertEqual(shown.text, prefix + ChatListPreviewText.clown + suffix)
            XCTAssertEqual(icons(shown), [.init(location: at, length: 2, style: .emoji(fileId: icon, text: marker, file: nil))])
        }
        checkIcon(created, prefix: "The topic \"\(title)\" (", suffix: ") was created")
        checkIcon(edited, prefix: "Ada 👋 ", suffix: "")
        XCTAssertEqual(preview(topic).text, "The topic \"\(title)\" was created")
        XCTAssertEqual(preview(checklist).text, "Ada checked '🌙', 'Read'.")
        XCTAssertTrue(preview(add).text.contains("Shopping list") && preview(reopen).text.contains("Read"))

        let same = MessageTextTestFixtures.user(id: 3, firstName: "A**B")
        let collision = MessageTextTestFixtures.message(peerId: same.id, id: 106, flags: [.Incoming], author: same,
            media: [TelegramMediaAction(action: .topicEdited(components: [.iconFileId(7)]))], peers: EngineSimpleDictionary([same.id: same]))
        let service = serviceMessageText(collision, accountPeerId: me)
        let shown = preview(collision)
        XCTAssertEqual(service.0, "A**B 👋 ~~7~~")
        XCTAssertEqual(service.1.count, 1)
        XCTAssertEqual(icons(shown).count, 1)
        if let entity = service.1.first, let mark = icons(shown).first {
            XCTAssertEqual(entity.type, .CustomEmoji(stickerPack: nil, fileId: 7))
            if mark.location == 6 { XCTAssertEqual(mark.style, .emoji(fileId: 7, text: "~~7~~", file: nil)) }
            print("TOPIC_POSITION", entity.range.lowerBound, entity.range.upperBound, mark.location, mark.length, shown.text)
        }

        let sets: [(String, [EngineRawMessage])] = [
            ("plain", plain), ("mixed", feed), ("topic", [topic]), ("checklist", [checklist]),
            ("add", [add]), ("reopen", [reopen]), ("created", [created]), ("edited", [edited])
        ]
        @inline(never) func consume(_ list: [EngineRawMessage], _ n: Int) -> Int {
            var checksum = 0
            for i in 0..<n {
                checksum &+= preview(list[i % list.count]).text.utf16.count
            }
            return checksum
        }
        for (_, list) in sets { XCTAssertGreaterThan(consume(list, 100), 0) }
        for round in 0..<15 {
            for j in sets.indices {
                let (name, list) = sets[(j + round) % sets.count]
                let start = DispatchTime.now().uptimeNanoseconds
                let value = consume(list, 1000)
                let ns = DispatchTime.now().uptimeNanoseconds - start
                print("TIME_PREVIEW", name, round, ns, value)
            }
        }
    }
}
