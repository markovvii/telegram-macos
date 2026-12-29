import LoomCore
import TelegramCore

extension ServiceTextContext {
    func todoText(_ action: TelegramMediaActionType) -> (String, [MessageTextEntity]) {
        var repliedTodo: TelegramMediaTodo? {
            guard let reply = message.replyAttribute else { return nil }
            return message.associatedMessages[reply.messageId]?.media.first as? TelegramMediaTodo
        }

        let items: [TelegramMediaTodo.Item]
        var facts: [String: Value]
        switch action {
        case let .todoCompletions(completed, incompleted):
            guard let todo = repliedTodo else { return ("", []) }
            items = todo.items
            facts = ["append": .bool(false), "completed": .list(completed.map { .int(Int($0)) }),
                     "incompleted": .list(incompleted.map { .int(Int($0)) })]
        case let .todoAppendTasks(tasks):
            guard let todo = repliedTodo else { return ("", []) }
            items = tasks
            facts = ["append": .bool(true), "title": .string(todo.text)]
        case let .pollOptionAppended(option):
            return (L.textUtils.pollOptionAppended(authorName, option.text), [])
        case let .pollOptionDeleted(option):
            return (L.textUtils.pollOptionDeleted(authorName, option.text), [])
        default:
            return ("", [])
        }

        facts["author"] = .string(authorName)
        facts["byAccount"] = .bool(authorId == accountPeerId)
        facts["items"] = .list(items.enumerated().map { index, item in
            .record(["index": .int(index), "id": .int(Int(item.id)), "text": .string(item.text)])
        })
        guard let plan = ChatServicePresentation.record("todo", facts),
              let text = plan["text"]?.asString else { return ("", []) }

        var entities: [MessageTextEntity] = []
        for value in plan["positions"]?.asList ?? [] {
            guard case let .record(position) = value, let index = position["index"]?.asInt, items.indices.contains(index),
                  let offset = position["offset"]?.asInt else { continue }
            for entity in items[index].entities {
                let range = (entity.range.lowerBound + offset)..<(entity.range.upperBound + offset)
                entities.append(MessageTextEntity(range: range, type: entity.type))
            }
        }
        return (text, entities)
    }
}
