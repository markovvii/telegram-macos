import AIAssistantUI
import Foundation
import InAppSettings
import InputDataUI
import LocalAgent
import LoomCore
import PlatformServices
import Postbox
import SwiftSignalKit
import TelegramContext
import TelegramCore

public func installAssistantSettingsActions() {
    AppActions.register(.settingsDictatorStatus) { _, _ in
        guard DictatorInstaller.runsOnThisMac else { return .single(nil) }
        return combineLatest(queue: .mainQueue(), DictatorInstaller.shared.state, AIAssistantService.shared.enabled |> distinctUntilChanged, AIAssistantService.shared.connection) |> map { state, enabled, connection -> Value? in
            var value: [String: Value] = ["installed": .bool(state.app != nil), "enabled": .bool(enabled)]
            switch state.task {
            case .checking: value["task"] = "checking"
            case let .downloading(percent): value["task"] = "downloading"; value["percent"] = .int(percent)
            case .installing: value["task"] = "installing"
            default: break
            }
            switch connection {
            case .notRunning: value["connection"] = .record(["kind": "notRunning"])
            case .unreachable: value["connection"] = .record(["kind": "unreachable"])
            case let .connected(status):
                value["connection"] = .record([
                    "kind": "connected", "paired": .bool(status.paired), "hasKey": .bool(status.hasKey),
                    "signInEnded": .bool(status.signInEnded), "phase": .string(status.phase.rawValue), "ready": .bool(status.ready),
                ])
            }
            return .record(value)
        } |> distinctUntilChanged
    }
    AppActions.register(.settingsDictatorOpen) { context, _ in
        if AIAssistantService.shared.currentConnection.status.map({ $0.pairingRequested && !$0.paired }) == true {
            AIAssistantService.shared.refreshPairingPrompt(force: true)
            return
        }
        AIAssistantService.shared.refresh()
        LoomScreens.present("ai.dictator", context: context)
    }
}

func assistantAppSettings() -> [LocalAgentAppSetting] {
    func base(_ key: String, _ group: String, _ title: String, options: (() -> [String])? = nil, get: @escaping (BaseApplicationSettings) -> Any, set: @escaping (BaseApplicationSettings, Any) -> BaseApplicationSettings) -> LocalAgentAppSetting {
        LocalAgentAppSetting(key: key, group: group, title: title, options: options, read: {
            baseAppSettings(accountManager: $0.sharedContext.accountManager) |> take(1) |> map(get)
        }, write: { context, value in
            updateBaseAppSettingsInteractively(accountManager: context.sharedContext.accountManager) { set($0, value) }
        })
    }
    func baseBool(_ key: String, _ group: String, _ title: String, get: @escaping (BaseApplicationSettings) -> Bool, set: @escaping (BaseApplicationSettings, Bool) -> BaseApplicationSettings) -> LocalAgentAppSetting {
        base(key, group, title, get: { get($0) as Any }, set: { set($0, $1 as? Bool ?? false) })
    }
    func liteBool(_ key: String, _ title: String, _ path: WritableKeyPath<LiteMode, Bool>) -> LocalAgentAppSetting {
        baseBool(key, "Power saving", title, get: { $0.liteMode[keyPath: path] }, set: { settings, on in
            settings.updateLiteMode { var mode = $0; mode[keyPath: path] = on; return mode }
        })
    }
    func lite(_ key: LiteModeKey, _ title: String) -> LocalAgentAppSetting {
        baseBool("power.\(key.rawValue)", "Power saving", title, get: { $0.liteMode.isEnabled(key: key) }, set: { settings, on in
            settings.updateLiteMode { var mode = $0; mode.keys.removeAll { $0 == key }; if on { mode.keys.append(key) }; return mode }
        })
    }
    func autoplay(_ key: String, _ title: String, get: @escaping (AutoplayMediaPreferences) -> Bool, set: @escaping (AutoplayMediaPreferences, Bool) -> AutoplayMediaPreferences) -> LocalAgentAppSetting {
        LocalAgentAppSetting(key: key, group: key.hasPrefix("stickers") ? "Stickers and emoji" : "Media", title: title, read: {
            autoplayMediaSettings(postbox: $0.account.postbox) |> take(1) |> map { get($0) as Any }
        }, write: { context, value in
            updateAutoplayMediaSettingsInteractively(postbox: context.account.postbox) { set($0, value as? Bool ?? false) }
        })
    }
    func archive(_ key: String, _ title: String, _ path: WritableKeyPath<GlobalPrivacySettings, Bool>) -> LocalAgentAppSetting {
        LocalAgentAppSetting(key: key, group: "Archive", title: title, read: {
            $0.engine.privacy.requestAccountPrivacySettings() |> take(1) |> map { $0.globalSettings[keyPath: path] as Any }
        }, write: { context, value in
            context.engine.privacy.requestAccountPrivacySettings() |> take(1) |> mapToSignal { privacy -> Signal<Void, NoError> in
                var settings = privacy.globalSettings
                settings[keyPath: path] = value as? Bool ?? false
                return Signal<Void, NoError> { subscriber in
                    context.engine.privacy.updateGlobalPrivacySettings(settings: settings).start(completed: { subscriber.putNext(()); subscriber.putCompletion() })
                }
            }
        })
    }
    func device(_ key: String, _ title: String, _ inputs: @escaping () -> [PlatformCaptureInput], get: @escaping (VoiceCallSettings) -> String?, set: @escaping (VoiceCallSettings, String?) -> VoiceCallSettings) -> LocalAgentAppSetting {
        LocalAgentAppSetting(key: key, group: "Calls", title: title, options: { ["default"] + inputs().map(\.localizedName) }, read: {
            voiceCallSettings($0.sharedContext.accountManager) |> take(1) |> map { settings -> Any in
                guard let id = get(settings) else { return "default" }
                return inputs().first { $0.uniqueID == id }?.localizedName ?? "default"
            }
        }, write: { context, value in
            let id = inputs().first { $0.localizedName == value as? String }?.uniqueID
            return updateVoiceCallSettingsSettingsInteractively(accountManager: context.sharedContext.accountManager) { set($0, id) }
        })
    }
    func mainSetting(_ key: String, _ group: String, _ title: String, options: (() -> [String])? = nil, get: @escaping () -> Any, set: @escaping (Any) -> Void) -> LocalAgentAppSetting {
        LocalAgentAppSetting(key: key, group: group, title: title, options: options, read: { _ in
            Signal<Void, NoError>.single(()) |> deliverOnMainQueue |> map { _ -> Any in get() }
        }, write: { _, value in
            Signal<Void, NoError>.single(()) |> deliverOnMainQueue |> map { _ in set(value) }
        })
    }
    func fast(_ key: String, _ group: String, _ title: String, get: @escaping () -> Bool, set: @escaping (Bool) -> Void) -> LocalAgentAppSetting {
        mainSetting(key, group, title, get: get, set: { set($0 as? Bool ?? false) })
    }
    func fastEnum<T: Equatable>(_ key: String, _ group: String, _ title: String, _ table: [(String, T)], get: @escaping () -> T, set: @escaping (T) -> Void) -> LocalAgentAppSetting {
        mainSetting(key, group, title, options: { table.map(\.0) }, get: {
            table.first { $0.1 == get() }?.0 ?? table[0].0
        }, set: { value in
            set(table.first { $0.0 == "\(value)" }?.1 ?? table[0].1)
        })
    }
    func spelling(_ key: String, _ defaultsKey: String, _ title: String) -> LocalAgentAppSetting {
        let name = defaultsKey + "TGGrowingTextView"
        return fast(key, "Spelling and grammar", title, get: { UserDefaults.standard.bool(forKey: name) }, set: { UserDefaults.standard.set($0, forKey: name) })
    }
    let sendKeys: [(String, SendingType)] = [("enter", .enter), ("cmd_enter", .cmdEnter)]
    let forceTouch: [(String, ForceTouchAction)] = [("react", .react), ("reply", .reply), ("edit", .edit), ("forward", .forward), ("preview_media", .previewMedia)]
    let suggestions: [(String, EmojiStickerSuggestionMode)] = [("all", .all), ("installed", .installed), ("none", .none)]
    let batteryLevels = stride(from: 10, through: 100, by: 10).map(String.init)
    return [
        liteBool("power.saving", "Power saving mode (stops most animations)", \.enabled),
        base("power.low_battery", "Power saving", "Turn power saving on below this battery percent (100 = always on battery)", options: { batteryLevels }, get: { String($0.liteMode.lowBatteryPercent) }, set: { settings, value in
            settings.updateLiteMode { var mode = $0; mode.lowBatteryPercent = Int32("\(value)") ?? 100; return mode }
        }),
        lite(.video, "Autoplay videos"),
        lite(.gif, "Autoplay GIFs"),
        lite(.stickers, "Animated stickers"),
        lite(.emoji, "Animated emoji"),
        lite(.emoji_effects, "Emoji effects"),
        lite(.animations, "Interface animations"),
        lite(.menu_animations, "Menu animations"),
        lite(.blur, "Blur effects"),
        liteBool("power.liquid_glass", "Liquid glass", \.liquidGlassEnabled),
        LocalAgentAppSetting(key: "stickers.suggest_by_emoji", group: "Stickers and emoji", title: "Suggest stickers by emoji", options: { suggestions.map(\.0) }, read: {
            stickerSettings(postbox: $0.account.postbox) |> take(1) |> map { settings -> Any in suggestions.first { $0.1 == settings.emojiStickerSuggestionMode }?.0 ?? "all" }
        }, write: { context, value in
            updateStickerSettingsInteractively(postbox: context.account.postbox) { $0.withUpdatedEmojiStickerSuggestionMode(suggestions.first { $0.0 == "\(value)" }?.1 ?? .all) }
        }),
        LocalAgentAppSetting(key: "stickers.dynamic_order", group: "Stickers and emoji", title: "Sort sticker sets by last use", read: {
            stickerSettings(postbox: $0.account.postbox) |> take(1) |> map { $0.dynamicPackOrder as Any }
        }, write: { context, value in
            updateStickerSettingsInteractively(postbox: context.account.postbox) { $0.withUpdatedDynamicPackOrder(value as? Bool ?? false) }
        }),
        autoplay("stickers.loop_animated", "Loop animated stickers", get: \.loopAnimatedStickers, set: { $0.withUpdatedLoopAnimatedStickers($1) }),
        baseBool("emoji.suggest", "Stickers and emoji", "Suggest emoji while typing", get: \.predictEmoji, set: { $0.withUpdatedPredictEmoji($1) }),
        baseBool("emoji.large", "Stickers and emoji", "Large emoji in messages", get: \.bigEmoji, set: { $0.withUpdatedBigEmoji($1) }),
        autoplay("media.autoplay_gifs", "Autoplay GIFs", get: \.gifs, set: { $0.withUpdatedAutoplayGifs($1) }),
        autoplay("media.autoplay_videos", "Autoplay videos", get: \.videos, set: { $0.withUpdatedAutoplayVideos($1) }),
        autoplay("media.sound_on_hover", "Play video sound on hover", get: \.soundOnHover, set: { $0.withUpdatedAutoplaySoundOnHover($1) }),
        autoplay("media.preload_videos", "Preload videos", get: \.preloadVideos, set: { $0.withUpdatedAutoplayPreloadVideos($1) }),
        baseBool("media.high_quality_stories", "Media", "High-quality stories", get: \.highQualityStories, set: { $0.withUpdatedStoriesQuaility($1) }),
        device("calls.microphone", "Microphone", { Platform.current.captureDevices.microphones }, get: \.audioInputDeviceId, set: { $0.withUpdatedAudioInputDeviceId($1) }),
        device("calls.camera", "Camera", { Platform.current.captureDevices.cameras(includingMuxed: false) }, get: \.cameraInputDeviceId, set: { $0.withUpdatedCameraInputDeviceId($1) }),
        LocalAgentAppSetting(key: "calls.noise_suppression", group: "Calls", title: "Noise suppression", read: {
            voiceCallSettings($0.sharedContext.accountManager) |> take(1) |> map { $0.noiseSuppression as Any }
        }, write: { context, value in
            updateVoiceCallSettingsSettingsInteractively(accountManager: context.sharedContext.accountManager) { $0.withUpdatedNoiseSuppression(value as? Bool ?? true) }
        }),
        baseBool("app.calls_tab", "App", "Show the Calls tab", get: \.showCallsTab, set: { $0.withUpdatedShowCallsTab($1) }),
        baseBool("app.menu_bar_icon", "App", "Show the icon in the menu bar", get: \.statusBar, set: { $0.withUpdatedStatusBar($1) }),
        baseBool("app.sidebar", "App", "Show the sidebar with stickers, GIFs and emoji", get: \.sidebar, set: { $0.withUpdatedSidebar($1) }),
        baseBool("app.translate_bar", "App", "Offer to translate chats in other languages", get: \.translateChats, set: { $0.withUpdatedTranslateChannels($1) }),
        archive("archive.new_chats", "Archive and mute new chats from people not in contacts", \.automaticallyArchiveAndMuteNonContacts),
        archive("archive.keep_unmuted", "Keep unmuted archived chats in the archive", \.keepArchivedUnmuted),
        archive("archive.keep_folders", "Keep archived chats from folders in the archive", \.keepArchivedFolders),
        fastEnum("input.send_with", "Input", "Send messages with Enter or with Cmd+Enter (the other one starts a new line)", sendKeys, get: { FastSettings.sendingType }, set: FastSettings.changeSendingType),
        spelling("input.spell_check", "ContinuousSpellCheckingEnabled", "Check spelling while typing"),
        spelling("input.grammar_check", "GrammarCheckingEnabled", "Check grammar with spelling"),
        spelling("input.auto_correct", "AutomaticSpellingCorrectionEnabled", "Correct spelling automatically"),
        fast("emoji.replace", "Stickers and emoji", "Replace text smileys like :) with emoji when sending", get: { FastSettings.isPossibleReplaceEmojies }, set: FastSettings.toggleAutomaticReplaceEmojies),
        fast("app.in_app_sounds", "App", "In-app sounds (sent message, polls, dictation)", get: { FastSettings.inAppSounds }, set: FastSettings.toggleInAppSouds),
        fast("app.copy_formatting", "App", "Copy text formatting along with the text", get: { FastSettings.enableRTF }, set: { FastSettings.enableRTF = $0 }),
        fast("app.show_ids", "App", "Show user, group and channel IDs in profiles", get: { FastSettings.canViewPeerId }, set: { FastSettings.canViewPeerId = $0 }),
        fastEnum("app.force_touch", "App", "What a Force Touch click on a message does", forceTouch, get: { FastSettings.forceTouchAction }, set: FastSettings.toggleForceTouchAction),
        LocalAgentAppSetting(key: "app.preview_chats", group: "App", title: "Click a chat's unread badge to preview it without marking it as read", read: {
            additionalSettings(accountManager: $0.sharedContext.accountManager) |> take(1) |> map { $0.previewChats as Any }
        }, write: { context, value in
            updateAdditionalSettingsInteractively(accountManager: context.sharedContext.accountManager) { $0.withUpdatedPreviewChats(value as? Bool ?? false) }
        }),
        fast("media.send_large_photos", "Media", "Send photos in high quality", get: { FastSettings.sendLargePhotos }, set: FastSettings.sendLargePhotos),
    ]
}
