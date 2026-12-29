import Localization
import TelegramCore
import XCTest
@testable import ChatModeTypes

final class TodoServiceTextTests: XCTestCase {
    private func apply(_ strings: [String: String]) {
        MessageTextTestFixtures.applyStrings(strings.map { .string(key: $0.key, value: $0.value) })
    }

    override func tearDown() {
        apply([:])
        super.tearDown()
    }

    private func preview(items: [TelegramMediaTodo.Item] = [], byAccount: Bool = false) -> ServiceTextContext {
        let peerId = EnginePeer.Id(namespace: Namespaces.Peer.CloudUser, id: ._internalFromInt64Value(1))
        let peer = MessageTextTestFixtures.user(peerId: peerId, firstName: "Ada")
        func message(_ id: Int32, attributes: [EngineMessage.Attribute] = [], media: [EngineRawMedia] = [], associated: [EngineRawMessage] = []) -> EngineRawMessage {
            MessageTextTestFixtures.message(peerId: peerId, id: id, flags: [.Incoming], author: peer, attributes: attributes, media: media, associated: associated)
        }
        let todo = message(1, media: [TelegramMediaTodo(flags: [], text: "Shopping list", textEntities: [], items: items, completions: [])])
        let reply = ReplyMessageAttribute(messageId: todo.id, threadMessageId: nil, quote: nil, isQuote: false, innerSubject: nil)
        return ServiceTextContext(message: message(2, attributes: [reply], associated: [todo]), peer: peer, accountPeerId: byAccount ? peerId : EnginePeer.Id(namespace: Namespaces.Peer.CloudUser, id: ._internalFromInt64Value(2)), authorId: peerId, authorName: "Ada", isReplied: false)
    }

    func testAddedTaskEntitiesStayOnTheirTaskInUTF16() {
        apply(["Chat.Service.Todo.Added.Multi": "{author} added new tasks {values} to {task}."])
        let context = preview()

        let (text, entities) = context.todoText(.todoAppendTasks([
            .init(text: "\u{1F34E}", entities: [], id: 1),
            .init(text: "\u{1F3B2}", entities: [.init(range: 0..<2, type: .Bold)], id: 2)
        ]))

        XCTAssertEqual(text, "Ada added new tasks '\u{1F34E}', '\u{1F3B2}' to 'Shopping list'.")
        XCTAssertEqual(entities.map { (text as NSString).substring(with: NSRange(location: $0.range.lowerBound, length: $0.range.count)) }, ["\u{1F3B2}"])
    }

    func testCompletedAndReopenedTasksKeepTheirOrderAndFormatting() {
        apply(["Chat.Service.Todo.Marked.Done": "{author} checked {values}.",
               "Chat.Service.Todo.Marked.Undone.You": "You reopened {values}."])
        let items: [TelegramMediaTodo.Item] = [
            .init(text: "🌙", entities: [], id: 8),
            .init(text: "Skip", entities: [.init(range: 0..<4, type: .Italic)], id: 4),
            .init(text: "Read", entities: [.init(range: 0..<4, type: .Bold)], id: 2)
        ]
        let done = preview(items: items).todoText(.todoCompletions(completed: [2, 8, 2], incompleted: [4]))
        XCTAssertEqual(done.0, "Ada checked '🌙', 'Read'.")
        let start = "Ada checked '🌙', '".utf16.count
        XCTAssertEqual(done.1, [.init(range: start..<(start + 4), type: .Bold)])
        let reopened = preview(items: items, byAccount: true).todoText(.todoCompletions(completed: [], incompleted: [4]))
        XCTAssertEqual(reopened.0, "You reopened 'Skip'.")
        XCTAssertEqual(reopened.1, [.init(range: 14..<18, type: .Italic)])
    }

    func testNoTaskEntitiesWhenTheTranslationOmitsTheList() {
        apply(["Chat.Service.Todo.Added": "{author} updated {task}."])
        let (text, entities) = preview().todoText(.todoAppendTasks([
            .init(text: "Read", entities: [.init(range: 0..<4, type: .Bold)], id: 1)
        ]))
        XCTAssertEqual(text, "Ada updated 'Shopping list'.")
        XCTAssertTrue(entities.isEmpty)
    }
}
