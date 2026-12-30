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
            .string(key: "Chat.Service.Todo.Marked.Done", value: "{author} checked {values}."),
            .string(key: "Chat.Service.Todo.Marked.Undone", value: "{author} reopened {values}."),
            .string(key: "Chat.Service.Todo.Added.Multi", value: "{author} added {values} to {task}.")
        ])
        defer { MessageTextTestFixtures.applyStrings([]) }
        let items: [TelegramMediaTodo.Item] = [
            .init(text: "🌙", entities: [], id: 8),
            .init(text: "Skip", entities: [], id: 4),
            .init(text: "Read", entities: [.init(range: 0..<4, type: .Bold)], id: 2)
        ]
        let all: [EngineRawMedia] = [TelegramMediaTodo(flags: [], text: "Shopping list", textEntities: [], items: items, completions: [])]
        func make(_ id: Int32, _ text: String, _ media: [EngineRawMedia], answer: EngineRawMessage? = nil) -> EngineRawMessage {
            let attrs: [EngineMessage.Attribute] = answer.map { [ReplyMessageAttribute(messageId: $0.id, threadMessageId: nil, quote: nil, isQuote: false, innerSubject: nil)] } ?? []
            return MessageTextTestFixtures.message(peerId: peer, id: id, flags: [.Incoming], author: author, text: text,
                attributes: attrs, media: media, peers: EngineSimpleDictionary([peer: author]), associated: answer.map { [$0] } ?? [])
        }
        let topic = make(1, "", [TelegramMediaAction(action: .topicCreated(title: "April test 👩🏽‍💻", iconColor: 0, iconFileId: nil))])
        let checklist = make(3, "", [TelegramMediaAction(action: .todoCompletions(completed: [2, 8, 2], incompleted: [4]))], answer: make(2, "", all))
        let add = make(6, "", [TelegramMediaAction(action: .todoAppendTasks(items))], answer: make(2, "", all))
        let reopen = make(7, "", [TelegramMediaAction(action: .todoCompletions(completed: [], incompleted: [2,8]))], answer: make(2, "", all))
        let plain = (0..<98).map { make(Int32($0+4), "Message number \($0)", []) }
        let feed = plain + [topic, checklist]
        func preview(_ m: EngineRawMessage) -> String { chatListPreviewText(accountPeerId: me, for: m).text }
        let a = preview(topic), b = preview(checklist)
        print("ROUTES", a, b)
        XCTAssertTrue(a.contains("April test") && b.contains("Read") && b.contains("🌙") && !b.contains("Skip"))
        XCTAssertTrue(preview(add).contains("Shopping list") && preview(reopen).contains("Read"))
        let sets: [(String,[EngineRawMessage])] = [("plain", plain), ("mixed",feed), ("topic",[topic]), ("checklist",[checklist]), ("add",[add]), ("reopen",[reopen])]
        @inline(never) func consume(_ list: [EngineRawMessage], _ n: Int) -> Int {
            var checksum = 0
            for i in 0..<n {
                checksum &+= preview(list[i % list.count]).utf16.count
            }
            return checksum
        }
        for (_, list) in sets { XCTAssertGreaterThan(consume(list, 100), 0) }
        for round in 0..<15 {
            for j in sets.indices {
                let (name, list) = sets[(j+round) % sets.count]
                let start = DispatchTime.now().uptimeNanoseconds
                let value = consume(list, 1000)
                let ns = DispatchTime.now().uptimeNanoseconds - start
                print("TIME_PREVIEW", name, round, ns, value)
            }
        }
    }
}
