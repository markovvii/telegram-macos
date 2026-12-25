import AIAssistantUI
import ChatCore
import Foundation
import LocalAgent
import Postbox
import SwiftSignalKit
import TelegramCore
import TelegramHelpers
import TelegramUtils

public func assistantChatHooks() -> ChatAgentHooks {
    ChatAgentHooks(transformInAccount: { account, peerId, event, text in
        let hookEvent: LocalAgentAppHook.Event
        switch event {
        case .send: hookEvent = .beforeSend
        case .edit: hookEvent = .beforeEdit
        case .caption: hookEvent = .beforeCaption
        case .story: hookEvent = .beforeStoryPost
        }
        return agentTextTransform(peerId, hookEvent, text, account: account)
    }, observeInAccount: { account, peerId, title, event in
        if let peerId, isAgentExcludedPeer(peerId) { return }
        guard AIAssistantService.shared.hasAppHooks else { return }
        let chat = peerId?.toInt64() ?? 0
        let (hookEvent, payload): (LocalAgentAppHook.Event, [String: Any])
        switch event {
        case .chatOpened: (hookEvent, payload) = (.chatOpened, [:])
        case let .messageSent(text): (hookEvent, payload) = (.messageSent, ["from": "me", "text": String(text.prefix(2_000))])
        case let .linkOpened(url): (hookEvent, payload) = (.linkOpened, ["url": String(url.prefix(2_000))])
        }
        guard !AIAssistantService.shared.appHooks(hookEvent, chat: chat, account: account).isEmpty else { return }
        let kind: String
        switch peerId?.namespace {
        case Namespaces.Peer.CloudUser?: kind = "private"
        case Namespaces.Peer.CloudChannel?, Namespaces.Peer.CloudGroup?: kind = "group"
        default: kind = "app"
        }
        AIAssistantService.shared.postAppHookEvent(hookEvent, chat: chat, kind: kind, title: title.isEmpty ? "Telegram" : title, messages: [payload], account: account)
    }, messageShortcuts: { context, message in
        guard AIAssistantService.shared.currentConnection.isOnline, let peer = message.peers[message.id.peerId], !isAgentExcludedPeer(message.id.peerId) else { return nil }
        var text = message.text.trimmingCharacters(in: .whitespacesAndNewlines)
        if !message.media.isEmpty {
            text = text.isEmpty ? "[media]" : "\(text) [with media]"
        }
        let quote = AIAssistantRecord.Quote(peer: message.id.peerId.toInt64(), namespace: message.id.namespace, id: message.id.id, chat: peer.displayTitle, author: message.author?.displayTitle ?? peer.displayTitle, text: text)
        return AIFloatingAssistant.messageShortcuts(context: context, peer: peer, quote: quote)
    })
}

public func agentTextTransform(_ peerId: PeerId, _ event: LocalAgentAppHook.Event, _ text: String, account: Int64? = nil) -> Signal<String, NoError>? {
    guard !isAgentExcludedPeer(peerId) else { return nil }
    let chat = peerId.toInt64()
    guard !AIAssistantService.shared.appHooks(event, chat: chat, account: account).isEmpty else { return nil }
    return AIAssistantService.shared.runAppHooks(event, chat: chat, text: text, account: account)
        |> map { $0.text }
        |> `catch` { _ -> Signal<String, NoError> in .single(text) }
        |> timeout(Double(LocalAgentAppHook.timeout) - 1, queue: .concurrentDefaultQueue(), alternate: .single(text))
}

private func isAgentExcludedPeer(_ peerId: PeerId) -> Bool {
    peerId.namespace == Namespaces.Peer.SecretChat || (peerId.namespace == Namespaces.Peer.CloudUser && peerId.id._internalGetInt64Value() == 777000)
}
