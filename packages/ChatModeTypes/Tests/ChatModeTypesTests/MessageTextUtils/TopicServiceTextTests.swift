import Localization
import TelegramCore
import XCTest
@testable import ChatModeTypes

final class TopicServiceTextTests: XCTestCase {
    func testPreviewsKeepTheFullTitleAndUseTheFirstEdit() {
        MessageTextTestFixtures.applyStrings([
            .string(key: "Chat.Service.Group.TopicCreated", value: "The topic \"%2$@\" was created"),
            .string(key: "Chat.Service.Group.TopicCreated.Icon", value: "%2$@ 👋 %1$@"),
            .string(key: "Chat.Service.Group.TopicEdited.You.Title", value: "You: %1$@"),
            .string(key: "Chat.Service.Group.TopicEdited.Icon", value: "%2$@ by %1$@")
        ])
        defer { MessageTextTestFixtures.applyStrings([]) }
        let title = "12345678901234567890123456👩🏽‍💻wxyz"
        let plain = forumTopicServiceText(.topicCreated(title: title, iconColor: 0, iconFileId: nil), authorName: "Ada", authoredByAccount: false)
        XCTAssertEqual(plain.text, "The topic \"\(title)\" was created")
        XCTAssertTrue(plain.entities.isEmpty)
        let created = forumTopicServiceText(.topicCreated(title: title, iconColor: 0, iconFileId: Int64.max), authorName: "Ada", authoredByAccount: false)
        XCTAssertEqual(created.text, "\(title) 👋 ~~9223372036854775807~~")
        let start = "\(title) 👋 ".utf16.count
        XCTAssertEqual(created.entities, [.init(range: start..<(start + 23), type: .CustomEmoji(stickerPack: nil, fileId: Int64.max))])
        let renamed = forumTopicServiceText(.topicEdited(components: [.title(title), .iconFileId(7)]), authorName: "Ada", authoredByAccount: true)
        XCTAssertEqual(renamed.text, "You: \(title)")
        XCTAssertTrue(renamed.entities.isEmpty)
        let changed = forumTopicServiceText(.topicEdited(components: [.iconFileId(7)]), authorName: "👩‍💻", authoredByAccount: false)
        XCTAssertEqual(changed.text, "~~7~~ by 👩‍💻")
        XCTAssertEqual(changed.entities, [.init(range: 0..<5, type: .CustomEmoji(stickerPack: nil, fileId: 7))])
    }
}
