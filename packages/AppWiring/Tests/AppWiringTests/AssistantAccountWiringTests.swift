import AIAssistantUI
import AppWiring
import ChatListUI
import Foundation
import InAppSettings
import LocalAgent
import LoomUI
import SharedCore
import TelegramContext
import TelegramTheme
import XCTest

final class AssistantAccountWiringTests: XCTestCase {
    func testTheAssistantReachesAnAccount() {
        installAssistantAccountActions()
        XCTAssertTrue(AppActions.isRegistered(.localAgentSendFile))
        XCTAssertTrue(AppActions.isRegistered(.aiAssistantForwardFile))
        XCTAssertTrue(AppActions.isRegistered(.localAgentForumTopics))
        XCTAssertTrue(AppActions.isRegistered(.localAgentSetAppAppearance))
        XCTAssertTrue(AppActions.isRegistered(.localAgentSetNightSchedule))
        XCTAssertTrue(AppActions.isRegistered(.localAgentChatTranslation))
        XCTAssertTrue(AppActions.isRegistered(.localAgentSetChatTranslation))
        XCTAssertTrue(AppActions.isRegistered(.localAgentAutoDownload))
        XCTAssertTrue(AppActions.isRegistered(.localAgentSetAutoDownload))
        XCTAssertTrue(AppActions.isRegistered(.localAgentActiveDownloads))
        XCTAssertTrue(AppActions.isRegistered(.localAgentDownloadControl))
        XCTAssertTrue(AppActions.isRegistered(.localAgentStartDownload))
        XCTAssertTrue(AppActions.isRegistered(.localAgentRevealDownload))
        XCTAssertTrue(AppActions.isRegistered(.localAgentRecognizeText))
        XCTAssertTrue(AppActions.isRegistered(.localAgentDoNotTranslateRead))
        XCTAssertTrue(AppActions.isRegistered(.localAgentDoNotTranslateWrite))
        XCTAssertTrue(AppActions.isRegistered(.localAgentSetPhoto))
        XCTAssertTrue(AppActions.isRegistered(.localAgentSetContactPhoto))
        XCTAssertTrue(AppActions.isRegistered(.localAgentShortcuts))
        XCTAssertTrue(AppActions.isRegistered(.localAgentShortcutScreen))
        XCTAssertTrue(AppActions.isRegistered(.localAgentRunShortcut))
        XCTAssertTrue(AppActions.isRegistered(.chatAgentPairedInlineBot))
    }

    func testTheAssistantKnowsTheSettingsOfTheApp() {
        let settings = assistantHooks().appSettings
        XCTAssertEqual(Set(settings.map(\.key)).count, settings.count)
        XCTAssertEqual(settings.first { $0.key == "calls.microphone" }?.options?().first, "default")
        XCTAssertEqual(settings.first { $0.key == "power.low_battery" }?.options?().count, 10)
        XCTAssertEqual(settings.first { $0.key == "input.send_with" }?.options?(), ["enter", "cmd_enter"])
    }

    func testTheChatListShowsTheAssistant() {
        installAssistantChatListActions()
        XCTAssertTrue(AppActions.isRegistered(.chatListAIAssistant))
        XCTAssertTrue(AppActions.isRegistered(.chatListAIChats))
        XCTAssertTrue(AppActions.isRegistered(.chatListOpenAIChat))
        XCTAssertTrue(AppActions.isRegistered(.chatListHideAIChat))
        XCTAssertTrue(AppActions.isRegistered(.chatListPinAIChat))
        XCTAssertTrue(AppActions.isRegistered(.chatListMarkAIChatRead))
        XCTAssertTrue(AppActions.isRegistered(.chatListOpenAIChatProfile))
    }

    func testTheAssistantAnswersOnceWithTheCodeOfALink() {
        TelegramThemeHooks.install(TelegramThemeHooks(image: { _ in LoomImage(size: CGSize(width: 1, height: 1)) }, icons: generateIcons(from:bubbled:), setDefaultTheme: setDefaultTheme(for:), liteMode: { .standart }, darkAppearance: { theme }))
        setDefaultTheme()
        var answers: [Data?] = []
        _ = assistantHooks().qrCode?("https://t.me/telegram").start(next: { answers.append($0) })
        XCTAssertEqual(answers.count, 1)
        for picture in answers.compactMap({ $0 }) { XCTAssertEqual(picture.prefix(8), Data([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A])) }
    }
}
