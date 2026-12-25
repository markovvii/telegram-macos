import AIAssistantUI
import Foundation
import LocalAgent
import Postbox
import SwiftSignalKit
import TelegramContext
import TelegramCore
import TelegramUtils

private let backgroundAccounts = MetaDisposable()
private var backgroundContexts: [Int64: any AccountContextProtocol] = [:]
private var pendingAccounts: [Int64: AccountRecordId] = [:]
private var knownAccounts = Set<Int64>()

public func attachAssistantBackgroundAccounts(current: any AccountContextProtocol, open: @escaping (Account, AccountContextInitialData) -> (any AccountContextProtocol)?) {
    let service = LocalAgentActionService.shared
    let currentId = current.peerId.toInt64()
    pendingAccounts.removeValue(forKey: currentId)
    if let previous = backgroundContexts.removeValue(forKey: currentId) {
        service.detach(background: String(previous.peerId.toInt64()))
        AIAssistantChats.detachBackground(account: previous.peerId.toInt64())
    }
    let attached = service.backgroundAccounts
    for (id, context) in backgroundContexts where !attached.contains(String(id)) {
        service.attach(background: context)
    }
    backgroundAccounts.set((current.sharedContext.activeAccounts |> deliverOnMainQueue).startStrict(next: { [weak current] accounts in
        guard current != nil else { return }
        let active = Set(accounts.accounts.map { $0.1.peerId.toInt64() })
        let removed = knownAccounts.subtracting(active)
        knownAccounts = active
        if !removed.isEmpty {
            LocalAgentAccountLifecycle.accountsRemoved(removed)
        }
        let others = accounts.accounts.map(\.1).filter { $0.peerId.toInt64() != currentId }
        let keep = Set(others.map { $0.peerId.toInt64() })
        for (id, _) in pendingAccounts where !keep.contains(id) {
            pendingAccounts.removeValue(forKey: id)
        }
        for (id, _) in backgroundContexts where !keep.contains(id) {
            backgroundContexts.removeValue(forKey: id)
            service.detach(background: String(id))
            AIAssistantChats.detachBackground(account: id)
        }
        for account in others where backgroundContexts[account.peerId.toInt64()]?.account.id != account.id && pendingAccounts[account.peerId.toInt64()] != account.id {
            let id = account.peerId.toInt64()
            pendingAccounts[id] = account.id
            _ = (account.postbox.transaction { transaction -> AccountContextInitialData in
                return AccountContextInitialData.read(transaction, peerId: account.peerId)
            } |> deliverOnMainQueue).startStandalone(next: { initialData in
                guard pendingAccounts[id] == account.id else {
                    return
                }
                pendingAccounts.removeValue(forKey: id)
                guard let context = open(account, initialData) else { return }
                backgroundContexts[id] = context
                service.attach(background: context)
                AIAssistantChats.attachBackground(account: id, basePath: account.basePath)
            })
        }
    }))
}

public func detachAssistantBackgroundAccounts() {
    backgroundAccounts.set(nil)
    pendingAccounts.removeAll()
    for id in backgroundContexts.keys {
        LocalAgentActionService.shared.detach(background: String(id))
        AIAssistantChats.detachBackground(account: id)
    }
    backgroundContexts.removeAll()
}

private let chatUsage = MetaDisposable()

private func usageChatType(_ peer: Peer, accountPeerId: PeerId) -> LocalAgentUsageEvent.ChatType? {
    if peer.id == accountPeerId {
        return .saved
    }
    switch peer {
    case let user as TelegramUser:
        return user.botInfo != nil ? .bot : .private
    case is TelegramGroup:
        return .group
    case let channel as TelegramChannel:
        if case .broadcast = channel.info {
            return .channel
        }
        return .group
    default:
        return nil
    }
}

public func observeAssistantChatUsage(context: any AccountContextProtocol) {
    let accountPeerId = context.peerId
    let engine = context.engine
    let opened = context.globalPeerHandler.get()
        |> map { $0?.peerId }
        |> distinctUntilChanged
        |> mapToSignal { peerId -> Signal<Peer?, NoError> in
            guard let peerId, peerId != AIAssistantChatContents.peerId, peerId.namespace != Namespaces.Peer.SecretChat else {
                return .single(nil)
            }
            return engine.data.get(TelegramEngine.EngineData.Item.Peer.Peer(id: peerId)) |> map { $0?._asPeer() }
        }
    chatUsage.set((opened |> deliverOnMainQueue).start(next: { peer in
        guard let peer, let type = usageChatType(peer, accountPeerId: accountPeerId) else {
            return
        }
        let name = type == .saved ? "Saved Messages" : peer.displayTitle
        LocalAgentUsageCollector.shared.recordChat(name: name, type: type, account: accountPeerId.toInt64())
    }))
}

private func deliverToActiveAccount(_ context: any AccountContextProtocol, accountPeerId: Int64, _ deliver: @escaping (AccountRecordId, Account) -> Void) {
    _ = (context.sharedContext.activeAccounts |> take(1) |> deliverOnMainQueue).startStandalone(next: { accounts in
        if let (id, account, _) = accounts.accounts.first(where: { $0.1.peerId.toInt64() == accountPeerId }) {
            deliver(id, account)
        }
    })
}

public func deliverAssistantMessages(context: any AccountContextProtocol) {
    func routeConversation(_ context: (any AccountContextProtocol)?, chat: String?, onMain: Bool = true, _ handle: @escaping (any AccountContextProtocol, (account: Int64, conversation: Int32)?) -> Void) {
        let run = { [weak context] in
            guard let context else { return }
            handle(context, chat.flatMap(AIAssistantConversation.parse))
        }
        if onMain { Queue.mainQueue().async(run) } else { run() }
    }
    LocalAgentActionService.shared.onAssistantMessage = { [weak context] text, widget, file, chat, about in
        routeConversation(context, chat: chat) { context, key in
            if let about, key == nil || key?.account == context.peerId.toInt64(), let own = AIAssistantChats.shared(context: context).store.conversation(peer: about) {
                AIAssistantChats.shared(context: context).receive(text, widget: widget, file: file, conversation: own.id)
                return
            }
            guard let receiver = AIAssistantChats.receiver(of: chat) else { return }
            guard let key, key.account != context.peerId.toInt64() else {
                AIAssistantChats.shared(context: context).receive(text, widget: widget, file: file, conversation: receiver)
                return
            }
            deliverToActiveAccount(context, accountPeerId: key.account) { id, account in
                AIAssistantChatContents.deliver(text, widget: widget, file: file, account: id, peer: key.account, basePath: account.basePath, conversation: receiver)
            }
        }
    }
    LocalAgentActionService.shared.onAgentMessage = { [weak context] message in
        routeConversation(context, chat: message.chat) { context, key in
            guard let key, key.account != context.peerId.toInt64() else {
                AIAssistantChats.shared(context: context).receive(message)
                return
            }
            deliverToActiveAccount(context, accountPeerId: key.account) { id, account in
                AIAssistantChatContents.deliver(message, account: id, peer: key.account, basePath: account.basePath)
            }
        }
    }
    LocalAgentActionService.shared.onAgentAction = { [weak context] chat, action, params in
        routeConversation(context, chat: chat, onMain: false) { context, key in
            guard let key, key.account == context.peerId.toInt64() else { return }
            AIAssistantChats.shared(context: context).agentDidPerform(action, params: params, conversation: key.conversation)
        }
    }
    LocalAgentActionService.shared.onGoalProgress = { [weak context] params in
        routeConversation(context, chat: params["chat"] as? String) { context, key in
            guard let key, key.account == context.peerId.toInt64(), let receiver = AIAssistantChats.receiver(of: params["chat"] as? String, isProgress: true) else { return }
            AIAssistantChats.shared(context: context).goalProgress(params, conversation: receiver)
        }
    }
    LocalAgentActionService.shared.onTaskProgress = { [weak context] params in
        routeConversation(context, chat: params["chat"] as? String) { context, key in
            guard let receiver = AIAssistantChats.receiver(of: params["chat"] as? String, isProgress: true) else { return }
            if let key, key.account != context.peerId.toInt64() {
                if let owner = backgroundContexts[key.account] {
                    AIAssistantChats.taskProgress(params, account: owner.account.id, conversation: receiver)
                }
                return
            }
            AIAssistantChats.shared(context: context).taskProgress(params, conversation: receiver)
        }
    }
}
