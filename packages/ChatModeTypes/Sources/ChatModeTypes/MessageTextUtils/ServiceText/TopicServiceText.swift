import LoomCore
import TelegramCore

func forumTopicServiceText(
    _ action: TelegramMediaActionType, authorName: String, authoredByAccount: Bool
) -> (text: String, entities: [MessageTextEntity]) {
    var facts: [String: Value]
    switch action {
    case let .topicCreated(title, _, icon):
        facts = ["created": .bool(true), "title": .string(title), "icon": icon.map { .string(String($0)) } ?? .null]
    case let .topicEdited(components):
        let change: Value
        switch components.first {
        case let .title(title)?: change = .record(["kind": .string("title"), "value": .string(title)])
        case let .iconFileId(icon)?: change = .record(["kind": .string("icon"), "value": icon.map { .string(String($0)) } ?? .null])
        case let .isClosed(closed)?: change = .record(["kind": .string("closed"), "value": .bool(closed)])
        case let .isHidden(hidden)?: change = .record(["kind": .string("hidden"), "value": .bool(hidden)])
        case nil: change = .record(["kind": .string("title"), "value": .string("")])
        }
        facts = ["created": .bool(false), "changes": .list([change]), "author": .string(authorName), "byAccount": .bool(authoredByAccount)]
    default:
        return ("", [])
    }

    facts["preview"] = .bool(true)
    guard let plan = ChatServicePresentation.record("topic", facts),
          let text = plan["text"]?.asString else { return ("", []) }
    guard let icon = plan["icon"]?.asString.flatMap(Int64.init),
          let start = plan["iconStart"]?.asInt, let length = plan["iconLength"]?.asInt else { return (text, []) }
    return (text, [.init(range: start..<(start + length), type: .CustomEmoji(stickerPack: nil, fileId: icon))])
}
