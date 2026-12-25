import AIAssistantUI
import AppWiring
import ChatCore
import ChatModeTypes
import ChatUI
import InputDataUI
import LocalAgent
import LoomCore
import LoomUI
import PlatformServices
import Postbox
import TelegramContext
import TelegramCore

enum StartAssistant {
    static func install() {
        LocalAgentHooks.install(assistantHooks())
        ChatAgentHooks.install(assistantChatHooks())
        installAssistantAccountActions()
        installAssistantChatListActions()
        AppActions.register(.localAgentConfirm) { context, input in
            confirmAssistantAction(context, input.0, window: { context.hostWindow }, mainChat: {
                guard !LoomModals.has(in: context.hostWindow) else { return nil }
                return shown(context)?.mode.customChatContents as? AIAssistantChatContents
            }, completion: input.1)
        }
        AIAssistantChats.open = { context, contents, animated in open(context, contents, animated: animated) }
        AIAssistantChats.openWithDraft = { context, contents, text in
            open(context, contents, animated: true, action: .inputText(text: ChatTextInputState(inputText: text), behavior: .automatic))
        }
        AIAssistantChats.openSettings = { context, provider in
            let state: [String: Value] = provider.map { ["provider": .string($0), "providerEdited": .bool(true)] } ?? [:]
            LoomScreens.open("ai.settings", context: context, state: state, presentation: .push)
        }
        AIAssistantChats.openLockdownSettings = { LoomScreens.open("settings.lockdown", context: $0, presentation: .push) }
        AppActions.register(.chatListOpenAIAssistant) { open($0, AIAssistantChatContents.shared(context: $0), animated: $1) }
        AppActions.register(.chatListOpenedAIChat) { context, peerId in
            guard let contents = shown(context)?.mode.customChatContents as? AIAssistantChatContents, contents.avatarPeer?.id == peerId else { return nil }
            return contents.conversationId
        }
    }

    static func start(_ context: StartContext) {
        AIAssistantChats.activate(context: context)
        attachAssistantBackgroundAccounts(current: context) { [shared = context.sharedContext, environment = context.loomUI, weak window = context.hostWindow] account, initialData in
            window.map { StartContext(account, shared: shared, window: $0, environment: environment, isExternal: true, initialData: initialData) }
        }
        deliverAssistantMessages(context: context)
        AIAssistantService.shared.presentPairingRequest = { [weak context] in
            guard let context, LoomScreens.present("ai.connect", context: context) != nil else { return false }
            _ = Platform.current.application.requestUserAttention(.informational)
            return true
        }
        AIAssistantService.shared.start()
        observeAssistantChatUsage(context: context)
    }

    static func stop() { detachAssistantBackgroundAccounts() }

    private static func shown(_ context: any AccountContextProtocol) -> ChatController<StartContext>? { .binding(context.bindings.rootNavigation().controller) }

    private static func open(_ context: any AccountContextProtocol, _ contents: AIAssistantChatContents, animated: Bool, action: ChatInitialAction? = nil) {
        if let chat = shown(context), chat.mode.customChatContents === contents {
            if let action { chat.chatInteraction.invokeInitialAction(action: action) }
            return
        }
        let page = LoomScreens.controller("chat.screen", context: context, state: ["peerId": .int(Int(context.peerId.toInt64()))], native: ["contents": contents, "action": action as Any])
        if let page = page as? LoomScreenHost { context.bindings.rootNavigation().push(page, animated, clearStack: true) }
    }
}
