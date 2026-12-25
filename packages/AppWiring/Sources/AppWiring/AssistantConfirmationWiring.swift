import AIAssistantUI
import Foundation
import InputDataUI
import LocalAgent
import LockdownDialogs
import LockdownMode
import PlatformServices
import TelegramContext
import TelegramUtils

public func confirmAssistantAction(_ context: any AccountContextProtocol, _ confirmation: LocalAgentConfirmation, window: @escaping () -> PlatformWindow, raise: @escaping (PlatformWindow) -> Void = { $0.orderFrontRegardless() }, mainChat: () -> AIAssistantChatContents?, completion: @escaping (LocalAgentPendingConfirmation.Outcome) -> Void) {
    let isAuthorized = LocalAgentPasscodeGate.shared.authorizationCheck()
    guard isAuthorized() else {
        completion(.declined)
        return
    }
    var answered = false
    let answer: (LocalAgentPendingConfirmation.Outcome) -> Void = { value in
        guard !answered else { return }
        answered = true
        guard value == .approved else {
            completion(value)
            return
        }
        let allowed = isAuthorized() && LockdownMode.effectiveRule(for: .assistant) != .never && confirmation.lockdownCategory.map { LockdownMode.effectiveRule(for: $0, scope: .extended) != .never } != false
        completion(allowed ? .approved : .declined)
    }
    let categories: [(LockdownMode.Category, LockdownMode.Scope)] = [(.assistant, .baseline)] + (confirmation.lockdownCategory.map { [($0, .extended)] } ?? [])
    if let (category, scope) = categories.first(where: { LockdownMode.effectiveRule(for: $0.0, scope: $0.1) == .never }) ?? categories.first(where: { LockdownMode.effectiveRule(for: $0.0, scope: $0.1) == .ask }) {
        if confirmation.handsOff {
            answer(.declined)
            return
        }
        Platform.current.application.activate(ignoringOtherApps: true)
        confirmLockdownCategory(for: context.hostWindow, category: category, scope: scope, title: confirmation.title, information: confirmation.text, action: confirmation.actionTitle, blockedInformation: L.lockdown.blockedAssistantAction, useLoomCaption: true, completion: { answer($0 ? .approved : .declined) })
        return
    }
    if !confirmation.botWebsite, AIAssistantChats.shared(context: context).confirm(confirmation, mainChat: mainChat, completion: answer) {
        return
    }
    LocalAgentRemoteConfirmation.prompt(LocalAgentPendingConfirmation(confirmation, timeout: 170), show: { decide in
        Platform.current.application.activate(ignoringOtherApps: true)
        let info = [confirmation.text, confirmation.oneTime?.text, confirmation.reset?.text].compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: "\n\n")
        var data = ModalAlertData(title: confirmation.title, info: info, ok: confirmation.actionTitle, mode: .confirm(text: L.alert.cancel, isThird: false))
        if confirmation.reset != nil { data.richInfo = assistantResetInfo(info) }
        if let always = confirmation.always { data.options = [ModalAlertData.Option(string: always.label, isSelected: false)] }
        let target = window()
        if confirmation.draft != nil { raise(target) }
        return showDismissableModalAlert(for: target, data: data, completion: { result in
            decide(true, confirmation.always != nil && result.selected[0] == true)
        }, cancel: {
            decide(false, false)
        }, onDeinit: {
            decide(false, false)
        })
    }, completion: answer)
}

private func assistantResetInfo(_ info: String) -> ModalAlertData.RichText {
    let target = "dictator-telegram-permissions"
    let text = info + "\n\n[" + L.aiAssistant.setupStageOpenDictator + "](" + target + ")"
    return ModalAlertData.RichText(markdown: text, emphasis: "semibold", link: { contents in
        guard contents == target else { return nil }
        return LinkHooks.shared.callbackLink(target, { _ in AIAssistantService.openHarness(section: "telegram") })
    })
}
