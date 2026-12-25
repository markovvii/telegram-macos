import AIAssistantUI
import ChatHistoryModel
import ChatModeTypes
import ColorPalette
import Foundation
import ImageDecodeXPC
import InAppSettings
import LocalAgent
import LoomUI
import OnDeviceSpeech
import PlatformServices
import Postbox
import SettingsUI
import SwiftSignalKit
import TelegramContext
import TelegramCore
import TelegramMedia
import TelegramMediaResources
import TelegramTheme
import TelegramUtils
import ThemeSettings

public func assistantHooks() -> LocalAgentHooks {
    var hooks = LocalAgentHooks(folderPredicate: { chatListFilterPredicate(for: $0, communityCategories: [:]) })
    hooks.qrCode = localAgentQRCode
    hooks.appSettings = assistantAppSettings()
    hooks.lockdownFileRule = { lockdownFileRule($0, scope: $1) }
    hooks.confirmLockdownFileAction = { confirmLockdownFileAction($0, for: $1, scope: $2, title: $3, information: $4, action: $5, completion: $6) }
    return hooks
}

public func installAssistantAccountActions() {
    installAssistantPhotoActions()
    AppActions.register(.localAgentShortcuts) { context, _ in AIAssistantChats.shortcutLibrary(context: context) }
    AppActions.register(.localAgentShortcutScreen) { AIAssistantChats.showShortcutScreen(context: $0, screen: $1) }
    AppActions.register(.localAgentRunShortcut) { AIAssistantChats.runShortcut(context: $0, id: $1.0, peer: $1.1, completion: $1.2) }
    AppActions.register(.chatAgentPairedInlineBot) { context, _ in LocalAgentPairedInlineBot.shared.peer(context: context) }
    AppActions.register(.localAgentSendFile) { enqueueAgentFile($0, $1.0, $1.1, $1.2, $1.3, $1.4, $1.5, nil, []) |> map { !$0.compactMap { $0 }.isEmpty } }
    AppActions.register(.aiAssistantForwardFile) { enqueueAgentFile($0, $1.0, $1.1, $1.2, $1.3, $1.4, $1.5, $1.6, $1.7) }
    AppActions.register(.localAgentForumTopics) { context, peerId in
        let viewSignal: Signal<ChatListViewUpdate, NoError> = chatListViewForLocation(chatListLocation: .forum(peerId: peerId), location: .Initial(100, nil), filter: nil, account: context.account)
        return (viewSignal |> filter { !$0.list.isLoading }) |> map { $0.list.items.reversed() }
    }
    AppActions.register(.localAgentAppAppearance) { context, _ in localAgentAppAppearance(context) }
    AppActions.register(.localAgentSetAppAppearance) { localAgentSetAppAppearance($0, mode: $1.0, fontSize: $1.1, bubbles: $1.2) }
    AppActions.register(.localAgentSetAppAccent) { context, index in
        (Signal<Void, NoError>.single(()) |> deliverOnMainQueue) |> mapToSignal { _ in SettingsAgentAppearance.applyAccent(context: context, index: index) }
    }
    AppActions.register(.localAgentAppearanceCommand) { localAgentAppearanceCommand($0, command: $1) }
    AppActions.register(.localAgentSetNightSchedule) { context, input in
        updateAutoNightSettingsInteractively(accountManager: context.sharedContext.accountManager) { $0.withUpdatedSchedule(.timeSensitive(from: input.0, to: input.1)).withUpdatedSystemBased(false) }
    }
    AppActions.register(.localAgentChatTranslation) { localAgentChatTranslation($0, peerId: $1) }
    AppActions.register(.localAgentSetChatTranslation) { localAgentSetChatTranslation($0, peerId: $1.0, enabled: $1.1, to: $1.2, tone: $1.3, hideBar: $1.4) }
    AppActions.register(.localAgentAutoDownload) { context, _ in localAgentAutoDownload(context) }
    AppActions.register(.localAgentSetAutoDownload) { localAgentSetAutoDownload($0, enabled: $1.0, rules: $1.1) }
    AppActions.register(.localAgentActiveDownloads) { context, _ in localAgentActiveDownloads(context) }
    AppActions.register(.localAgentDownloadControl, localAgentDownloadControl)
    AppActions.register(.localAgentStartDownload, localAgentStartDownload)
    AppActions.register(.localAgentRevealDownload, localAgentRevealDownload)
    AppActions.register(.localAgentRecognizeText, localAgentRecognizeText)
    AppActions.register(.localAgentDoNotTranslateRead) { context, _ in (baseAppSettings(accountManager: context.sharedContext.accountManager) |> take(1)) |> map(\.doNotTranslate) }
    AppActions.register(.localAgentDoNotTranslateWrite) { context, languages in updateBaseAppSettingsInteractively(accountManager: context.sharedContext.accountManager) { $0.withUpdatedDoNotTranslate(languages) } }
}

private func enqueueAgentFile(_ context: any AccountContextProtocol, _ peerId: PeerId, _ path: String, _ kind: LocalAgentFile.Kind, _ caption: String, _ entities: [MessageTextEntity], _ threadId: Int64?, _ replyTo: MessageId?, _ attributes: [MessageAttribute]) -> Signal<[MessageId?], NoError> {
    let replyId = replyTo.map { EngineMessageReplySubject(messageId: $0, quote: nil, innerSubject: nil) } ?? threadId.flatMap { $0 > 1 ? EngineMessageReplySubject(messageId: makeThreadIdMessageId(peerId: peerId, threadId: $0), quote: nil, innerSubject: nil) : nil }
    if kind == .voice, let data = try? Data(contentsOf: URL(fileURLWithPath: path)) {
        let resource = LocalFileMediaResource(fileId: Int64.random(in: 1 ... Int64.max))
        context.account.postbox.mediaBox.storeResourceData(resource.id, data: data, synchronous: true)
        let file = TelegramMediaFile(fileId: MediaId(namespace: Namespaces.Media.LocalFile, id: resource.fileId), partialReference: nil, resource: resource, previewRepresentations: [], videoThumbnails: [], immediateThumbnailData: nil, mimeType: "audio/ogg", size: Int64(data.count), attributes: [.Audio(isVoice: true, duration: 0, title: nil, performer: nil, waveform: nil)], alternativeRepresentations: [])
        let messageAttributes = attributes + (entities.isEmpty ? [] : [TextEntitiesMessageAttribute(entities: entities)])
        let message = EnqueueMessage.message(text: caption, attributes: messageAttributes, inlineStickers: [:], mediaReference: .standalone(media: file), threadId: threadId, replyToMessageId: replyId, replyToStoryId: nil, localGroupingKey: nil, correlationId: nil, bubbleUpEmojiOrStickersets: [])
        return enqueueMessages(account: context.account, peerId: peerId, messages: [message])
    }
    let container = MediaSenderContainer(path: path, caption: caption, isFile: kind == .document || kind == .audio)
    let sending = AIAssistantForwardSending(attributes)
    return Sender.enqueue(media: [container], context: context, peerId: peerId, replyId: replyId, threadId: threadId, silent: sending.silent, atDate: sending.atDate, sendPaidMessageStars: sending.paidStars)
}

private func agentTranslationState(_ context: any AccountContextProtocol, peerId: PeerId) -> Signal<ChatTranslationState?, NoError> {
    let key = ValueBoxKey(length: 8)
    key.setInt64(0, value: peerId.id._internalGetInt64Value())
    return context.engine.data.get(TelegramEngine.EngineData.Item.ItemCache.Item(collectionId: ApplicationSpecificItemCacheCollectionId.translationState, id: key)) |> map { $0?.get(ChatTranslationState.self) }
}

private func localAgentQRCode(_ link: String) -> Signal<Data?, NoError> {
    let image = QRCode.image(link, ink: dayClassicPalette.text, paper: dayClassicPalette.background, emblem: theme.icons[.login_qr_cap], side: 768, scale: 1)
    return .single(image.flatMap { Platform.current.pngData($0) })
}

private func localAgentActiveDownloads(_ context: any AccountContextProtocol) -> Signal<[LocalAgentActiveDownloadEntry], NoError> {
    guard let fetchManager = accountFetchManager(for: context) as? FetchManagerImpl else { return .single([]) }
    return (fetchManager.entriesSummary |> take(1)) |> map { entries in
        entries.compactMap { entry -> LocalAgentActiveDownloadEntry? in
            guard case let .messageId(messageId) = entry.id.locationKey else { return nil }
            return LocalAgentActiveDownloadEntry(messageId: messageId, resourceId: entry.resourceReference.resource.id.stringRepresentation, isPaused: entry.isPaused)
        }
    }
}

private func localAgentDownloadControl(_ context: any AccountContextProtocol, _ input: (String, LocalAgentDownloadCommand)) {
    guard let fetchManager = accountFetchManager(for: context) else { return }
    switch input.1 {
    case .pause: fetchManager.toggleInteractiveFetchPaused(resourceId: input.0, isPaused: true)
    case .resume: fetchManager.toggleInteractiveFetchPaused(resourceId: input.0, isPaused: false)
    case .cancel: fetchManager.cancelInteractiveFetches(resourceId: input.0)
    }
}

private func localAgentAppAppearance(_ context: any AccountContextProtocol) -> Signal<[String: Any], NoError> {
    let accountManager = context.sharedContext.accountManager
    let combined = combineLatest(autoNightSettings(accountManager: accountManager) |> take(1), themeUnmodifiedSettings(accountManager: accountManager) |> take(1), SettingsAgentAppearance.themes(context: context))
    return (combined |> deliverOnMainQueue) |> map { night, settings, themes -> [String: Any] in
        let mode = night.systemBased ? "system" : night.schedule != nil ? "scheduled" : settings.defaultIsDark ? "night" : "day"
        var result: [String: Any] = [
            "mode": mode, "dark_now": theme.colors.isDark, "font_size": Int(settings.fontSize),
            "font_sizes": Array(11 ... 18), "bubbles": settings.bubbled,
            "theme": themes.first(where: \.selected).map { $0.id } ?? NSNull(),
            "night_theme": themes.first(where: \.nightSelected).map { $0.id } ?? NSNull(),
            "night_themes": SettingsAgentAppearance.nightThemeIds,
            "wallpaper": SettingsAgentAppearance.currentWallpaper,
            "accent_color": String(format: "#%06X", theme.colors.accent.rgb),
            "accents": SettingsAgentAppearance.accents().enumerated().map { ["index": $0, "color": $1.color, "selected": $1.selected] as [String: Any] },
            "themes": themes.map { item -> [String: Any] in
                var entry: [String: Any] = ["id": item.id, "name": item.name]
                if let dark = item.dark { entry["dark"] = dark }
                if let link = item.link { entry["link"] = link }
                if item.mine { entry["mine"] = true }
                if item.selected { entry["selected"] = true }
                return entry
            },
        ]
        if !night.systemBased, case let .timeSensitive(from, to)? = night.schedule {
            result["night_from"] = Int(from)
            result["night_to"] = Int(to)
        }
        return result
    }
}

private func localAgentSetAppAppearance(_ context: any AccountContextProtocol, mode: String?, fontSize: Int?, bubbles: Bool?) -> Signal<Void, NoError> {
    let accountManager = context.sharedContext.accountManager
    var update: Signal<Void, NoError> = .single(())
    if let mode {
        update = update |> then(updateAutoNightSettingsInteractively(accountManager: accountManager) { $0.withUpdatedSystemBased(mode == "system").withUpdatedSchedule(nil) })
        if mode != "system" {
            let dark = mode == "night"
            update = update |> then(updateThemeInteractivetly(accountManager: accountManager) { $0.withUpdatedToDefault(dark: dark).withUpdatedDefaultIsDark(dark) })
        }
    }
    if fontSize != nil || bubbles != nil {
        update = update |> then(updateThemeInteractivetly(accountManager: accountManager) { settings in
            var settings = settings
            if let fontSize { settings = settings.withUpdatedFontSize(CGFloat(fontSize)) }
            if let bubbles { settings = settings.withUpdatedBubbled(bubbles) }
            return settings
        })
    }
    return update |> reduceLeft(value: (), f: { _, _ in () })
}

private func localAgentAppearanceCommand(_ context: any AccountContextProtocol, command: LocalAgentAppearanceCommand) -> Signal<LocalAgentAppearanceOutcome, NoError> {
    return (Signal<Void, NoError>.single(()) |> deliverOnMainQueue) |> mapToSignal { _ -> Signal<LocalAgentAppearanceOutcome, NoError> in
        let outcome: (String?) -> LocalAgentAppearanceOutcome = { $0.map { .failed($0) } ?? .done([:]) }
        switch command {
        case let .theme(id):
            return SettingsAgentAppearance.applyTheme(context: context, id: id) |> map { $0.error.map { .failed($0) } ?? .done($0.autoNightOff ? ["auto_night_turned_off": true] : [:]) }
        case let .accent(color, bubbles):
            return SettingsAgentAppearance.applyCustomAccent(context: context, accent: color, bubbles: bubbles) |> map(outcome)
        case let .wallpaper(wallpaper):
            let value: SettingsAgentWallpaper
            switch wallpaper {
            case .themeDefault: value = .themeDefault
            case .plain: value = .plain
            case let .colors(colors): value = .colors(colors)
            case let .cloud(slug, colors, intensity, blur): value = .cloud(slug: slug, colors: colors, intensity: intensity, blur: blur)
            case let .image(data, blur): value = .image(data, blur: blur)
            }
            return SettingsAgentAppearance.applyWallpaper(context: context, wallpaper: value) |> map(outcome)
        case let .nightTheme(id):
            return SettingsAgentAppearance.setNightTheme(context: context, id: id) |> map(outcome)
        case let .createTheme(spec):
            let newTheme = SettingsAgentNewTheme(name: spec.name, base: spec.base, dark: spec.dark, accent: spec.accent, bubbles: spec.bubbles, tint: SettingsAgentThemeTint(rawValue: spec.tint) ?? .soft, wallpaper: spec.wallpaper, colors: spec.colors)
            return SettingsAgentAppearance.createTheme(context: context, spec: newTheme) |> map { result in
                if let error = result.error { return .failed(error) }
                guard let created = result.theme else { return .failed(L.unscoped.unknownError) }
                var values: [String: Any] = ["id": created.id, "name": created.name, "applied": true]
                if let link = created.link { values["link"] = link }
                return .done(values)
            }
        case let .removeTheme(id):
            return SettingsAgentAppearance.removeTheme(context: context, id: id) |> map { $0.error.map { .failed($0) } ?? .done(["removed": $0.name ?? id]) }
        }
    }
}

private func localAgentChatTranslation(_ context: any AccountContextProtocol, peerId: PeerId) -> Signal<LocalAgentChatTranslation?, NoError> {
    let hidden = context.engine.data.get(TelegramEngine.EngineData.Item.Peer.TranslationHidden(id: peerId))
    let premium = context.isPremium
    let combined = combineLatest(agentTranslationState(context, peerId: peerId), hidden, baseAppSettings(accountManager: context.sharedContext.accountManager) |> take(1))
    return combined |> map { state, hidden, settings -> LocalAgentChatTranslation? in
        guard let state, !state.fromLang.isEmpty else { return nil }
        return LocalAgentChatTranslation(from: state.fromLang, to: state.toLang ?? appAppearance.languageCode, enabled: premium && (state.isEnabled ?? settings.translateChats), tone: (state.tone ?? .neutral).rawValue, barHidden: hidden, premium: premium)
    }
}

private func localAgentSetChatTranslation(_ context: any AccountContextProtocol, peerId: PeerId, enabled: Bool?, to: String?, tone: String?, hideBar: Bool?) -> Signal<Bool, NoError> {
    var update: Signal<Never, NoError> = updateChatTranslationStateInteractively(engine: context.engine, peerId: peerId) { current in
        var current = current
        if let enabled { current.isEnabled = enabled }
        if let to { current.toLang = to }
        if let tone { current.tone = TranslationTone(rawValue: tone) ?? current.tone }
        return current
    } |> take(1)
    if let hidden = hideBar ?? (enabled == true ? false : nil) {
        update = update |> then(context.engine.messages.togglePeerMessagesTranslationHidden(peerId: peerId, hidden: hidden))
    }
    return agentTranslationState(context, peerId: peerId) |> mapToSignal { state -> Signal<Bool, NoError> in
        guard state != nil else { return .single(false) }
        return Signal<Bool, NoError> { subscriber in
            update.start(completed: {
                subscriber.putNext(true)
                subscriber.putCompletion()
            })
        }
    }
}

private func localAgentAutoDownload(_ context: any AccountContextProtocol) -> Signal<[String: Any], NoError> {
    return (automaticDownloadSettings(postbox: context.account.postbox) |> take(1)) |> map { settings -> [String: Any] in
        func rule(_ peers: AutomaticMediaDownloadCategoryPeers, sized: Bool) -> [String: Any] {
            var object: [String: Any] = ["private": peers.privateChats, "groups": peers.groupChats, "channels": peers.channels]
            if sized, let size = peers.fileSize { object["max_mb"] = Int(size) / (1024 * 1024) }
            return object
        }
        return ["enabled": settings.automaticDownload, "photos": rule(settings.categories.photo, sized: false), "videos": rule(settings.categories.video, sized: true), "files": rule(settings.categories.files, sized: true)]
    }
}

private func localAgentSetAutoDownload(_ context: any AccountContextProtocol, enabled: Bool?, rules: [LocalAgentAutoDownloadRule]) -> Signal<Void, NoError> {
    return updateMediaDownloadSettingsInteractively(postbox: context.account.postbox) { settings in
        var categories = settings.categories
        for rule in rules {
            func apply(_ peers: AutomaticMediaDownloadCategoryPeers) -> AutomaticMediaDownloadCategoryPeers {
                var peers = peers
                if let value = rule.privateChats { peers = peers.withUpdatedPrivateChats(value) }
                if let value = rule.groups { peers = peers.withUpdatedGroupChats(value) }
                if let value = rule.channels { peers = peers.withUpdatedChannels(value) }
                if let megabytes = rule.maxMegabytes { peers = peers.withUpdatedSizeLimit(Int32(megabytes) * 1024 * 1024) }
                return peers
            }
            switch rule.media {
            case "photos": categories = categories.withUpdatedPhoto(apply(categories.photo))
            case "videos": categories = categories.withUpdatedVideo(apply(categories.video))
            default: categories = categories.withUpdatedFiles(apply(categories.files))
            }
        }
        let updated = settings.withUpdatedCategories(categories)
        return enabled.map { updated.withUpdatedAutomaticDownload($0) } ?? updated
    }
}

private var agentDownloadFetches: [MessageId: Disposable] = [:]

public func agentLoadMessage(_ context: any AccountContextProtocol, _ messageId: MessageId) -> Signal<Message?, NoError> {
    context.engine.messages.loadChatMessage(messageId) |> `catch` { _ in .single(nil) }
}

private func loadAgentMediaFile(_ context: any AccountContextProtocol, _ messageId: MessageId) -> Signal<(Message, TelegramMediaFile)?, NoError> {
    (agentLoadMessage(context, messageId) |> deliverOnMainQueue) |> map { message in
        guard let message, let file = message.effectiveMedia.compactMap({ $0 as? TelegramMediaFile }).first else { return nil }
        return (message, file)
    }
}

private func localAgentStartDownload(_ context: any AccountContextProtocol, _ messageId: MessageId) -> Signal<LocalAgentDownloadStart, NoError> {
    loadAgentMediaFile(context, messageId) |> map { item -> LocalAgentDownloadStart in
        guard let (message, file) = item else { return .noFile }
        let name = file.fileName ?? "file"
        if context.account.postbox.mediaBox.completedResourceStoragePath(file.resource) != nil { return .alreadyDownloaded(name: name) }
        agentDownloadFetches[messageId]?.dispose()
        agentDownloadFetches[messageId] = messageMediaFileInteractiveFetched(context: context, messageId: messageId, messageReference: .init(message), file: file, userInitiated: true).start(completed: {
            DispatchQueue.main.async { agentDownloadFetches.removeValue(forKey: messageId) }
        })
        return .started(name: name, size: file.size)
    }
}

private func localAgentRevealDownload(_ context: any AccountContextProtocol, _ messageId: MessageId) -> Signal<Bool, NoError> {
    loadAgentMediaFile(context, messageId) |> map { item -> Bool in
        guard let (_, file) = item, context.account.postbox.mediaBox.completedResourceStoragePath(file.resource) != nil else { return false }
        showInFinder(file, account: context.account)
        return true
    }
}

private func localAgentRecognizeText(_ context: any AccountContextProtocol, messageId: MessageId) -> Signal<LocalAgentRecognition?, NoError> {
    guard #available(macOS 10.15, *) else { return .single(nil) }
    let mediaBox = context.account.postbox.mediaBox
    return agentLoadMessage(context, messageId) |> mapToSignal { message -> Signal<LocalAgentRecognition?, NoError> in
        guard let message, let image = message.effectiveMedia.compactMap({ $0 as? TelegramMediaImage }).first, let representation = largestImageRepresentation(image.representations) else { return .single(nil) }
        let reference = ImageMediaReference.message(message: MessageReference(message), media: image).resourceReference(representation.resource)
        let loaded = Signal<String, NoError> { subscriber in
            let fetch = fetchedMediaResource(mediaBox: mediaBox, userLocation: .peer(message.id.peerId), userContentType: .image, reference: reference).start()
            let data = (mediaBox.resourceData(representation.resource) |> filter { $0.complete } |> take(1)).start(next: {
                subscriber.putNext($0.storagePath)
                subscriber.putCompletion()
            })
            return ActionDisposable { fetch.dispose(); data.dispose() }
        }
        return (loaded |> deliverOn(Queue(queue: ImageDecodeClient.synchronousQueue))) |> mapToSignal { path -> Signal<LocalAgentRecognition?, NoError> in
            guard let imageData = MediaBoxContent.read(path: path), let source = remoteImageSourceCreateWithData(imageData), let cgImage = remoteImageSourceCreateImageAtIndex(source, 0, nil) else { return .single(nil) }
            let recognized: Signal<TextRecognizing.Result?, NoError> = (TextRecognizing.recognize(cgImage, postbox: context.account.postbox, stableId: image.imageId, failsWhenUnavailable: true) |> map(Optional.init)) |> `catch` { _ in .single(nil) }
            return recognized |> mapToSignal { result -> Signal<LocalAgentRecognition?, NoError> in
                guard let result else { return .single(nil) }
                if case let .finish(_, text, barcodes) = result {
                    return .single(LocalAgentRecognition(lines: text.map(\.text), codes: barcodes.map(\.payload)))
                }
                return .complete()
            }
        }
    }
}
