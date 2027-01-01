@_spi(Testing) import AccountTestSupport
import ApiCredentials
import ColorPalette
import ChatMessageContent
import UITestSupport
import Foundation
import ImageDecodeXPC
import InputDataUI
import IsolatedProcess
import LoomApp
import LoomCore
import LoomTelegramAPI
import LoomUI
import PlatformServices
import SwiftSignalKit
import TelegramContext
@_spi(Testing) import TelegramCore
import TelegramEngineBackend
import TelegramMediaImages
import TelegramMedia
import TelegramTheme
import ThemeSettings
import XCTest
@testable import FeatureScreensUI

// Make the same real emoji cache as AppWiring for the re-opened channel picker.
private var fixtureDice: DiceCache?
extension FeatureTestAccountContext: DiceCacheContextProviding {
    var diceCache: DiceCache {
        if let fixtureDice { return fixtureDice }
        let cache = DiceCache(engine: engine)
        fixtureDice = cache
        return cache
    }
}

// Only observe process launches. All requests and events still go through the real transport.
private final class ObservedDecoder: IsolatedBackend {
    let backend: ProcessIsolatedBackend
    private let lock = NSLock()
    private var names: [String] = []
    init(_ url: URL) { backend = ProcessIsolatedBackend(directory: url) }
    var launched: [String] { lock.lock(); defer { lock.unlock() }; return names }
    var carriesAttachments: Bool { backend.carriesAttachments }
    func has(_ helper: IsolatedHelper) -> Bool { backend.has(helper) }
    func launch(_ helper: IsolatedHelper, events: @escaping (IsolatedConnectionEvent) -> Void) throws -> IsolatedConnection {
        let connection = try backend.launch(helper, events: events)
        lock.lock(); names.append(helper.name); lock.unlock()
        print("CHANNEL process", helper.name)
        return connection
    }
}

final class ChannelProbeTests: OfflinePageTestCase {
    private let size = CGSize(width: 100, height: 140)
    private func checkPixels(_ image: LoomPixelImage, _ stage: String) {
        XCTAssertGreaterThanOrEqual(image.width, 40)
        XCTAssertGreaterThanOrEqual(image.height, 40)
        // The left half is green and the right half magenta, independent of RGBA/BGRA packing.
        var valid = 0, total = 0
        for y in [1, 2, 3] {
            for x in [2, 3, 5, 6] {
                let start = (image.height * y / 4) * image.bytesPerRow + (image.width * x / 8) * 4
                let color = image.pixels[start..<(start + 4)].map { Int($0) }
                if y == 2 { print("CHANNEL pixel", stage, x, color) }
                let green = color[1] > 145 && max(color[0], color[2]) < 115
                let magenta = color[1] < 115 && min(color[0], color[2]) > 145
                if color[3] > 230 && (x < 4 ? green : magenta) { valid += 1 }
                total += 1
            }
        }
        print("CHANNEL pixels", stage, image.width, image.height, valid, total)
        XCTAssertEqual(valid, total, "Image lost at " + stage)
    }

    private func waitFor(_ stage: String, _ condition: () -> Bool) throws {
        let until = Date().addingTimeInterval(75)
        while !condition() && Date() < until { RunLoop.main.run(until: Date().addingTimeInterval(0.01)) }
        try XCTUnwrap(condition() ? true : nil, "Timed out: " + stage)
    }

    private func inspectCache(_ wallpaper: TelegramWallpaper) throws {
        // This is the app's cache reader. Only call it after the first actual tile and the callback.
        for (stage, palette) in [("cached-light", dayClassicPalette), ("cached-dark", darkPalette)] {
            let finished = Atomic<Bool>(value: false), observed = Atomic<LoomPixelImage?>(value: nil)
            ImageDecodeClient.synchronousQueue.async { [size = self.size] in
                let mode = generateBackgroundMode(Wallpaper(wallpaper), palette: palette,
                       maxSize: size, emoticonThemes: [], scaleFactor: 1)
                if case let .background(image, _, _, _) = mode { _ = observed.swap(image.cgImage) }
                _ = finished.swap(true)
            }
            try waitFor(stage) { finished.with { $0 } }
            if let image = observed.with({ $0 }) {
                checkPixels(image, stage)
            } else {
                print("CHANNEL pixels", stage, "missing")
                XCTFail("No photo read back from disk in " + stage)
            }
        }
    }


    private func exerciseEnvironment(_ cold: Bool) throws {
        let env = ProcessInfo.processInfo.environment
        let png = URL(fileURLWithPath: try XCTUnwrap(env["CHANNEL_PNG"]))
        let database = png.deletingLastPathComponent().appendingPathComponent("account")
        let outputs = URL(fileURLWithPath: try XCTUnwrap(env["PIXEL_OUTPUT"]))
        let blurred = env["PIXEL_BLUR"] == "1", useChannel = env["PIXEL_CHANNEL"] == "1"
        let peer = testChannel(7, accessHash: .genericPublic(1))
        let managerPath = database.appendingPathComponent("accounts")
        try FileManager.default.createDirectory(at: database, withIntermediateDirectories: true)
        let decoder = ObservedDecoder(URL(fileURLWithPath: try XCTUnwrap(env["CHANNEL_HELPERS"])))
        let panels = StandInPanels(), previous = Platform.current, originalDecoder = ImageDecodeClient.shared
        let previousFolder = ApiEnvironment.ownFolder
        ApiEnvironment.ownFolder = database
        Platform.install(Platform.headless(isolatedHelpers: decoder, filePanels: panels, input: previous.input, fonts: previous.fonts))
        ImageDecodeClient.install(ImageDecodeClient(cachesResults: false))
        defer { ImageDecodeClient.install(originalDecoder); Platform.install(previous); ApiEnvironment.ownFolder = previousFolder }

        _ = OfflineAccount.environment
        prepareAccountMedia()
        let manager = OfflineAccount.Manager(basePath: managerPath.path, isTemporary: false, isReadOnly: false, useCaches: true, removeDatabaseOnError: false,
            accessChallenge: AccountManagerAccessChallenge(prepare: { _ in }, resolve: { data, _ in data }, finishInitialization: {}),
            encryptionParameters: OfflineAccount.encryption)
        let cache = try XCTUnwrap(ApiEnvironment.containerURL).appendingPathComponent("Wallpapers")
        manager.mediaBox.protect(directory: cache.path)
        context.manager = manager
        if cold {
            let entries = AccountEntries(try OfflineAccount.first(manager.accountRecords()))
            XCTAssertEqual(entries.accounts.count, 1)
            let entry = try XCTUnwrap(entries.accounts.first)
            let open = accountWithId(accountManager: manager, networkArguments: OfflineAccount.network(), id: entry.id,
                encryptionParameters: OfflineAccount.encryption, supplementary: false, isSupportUser: false, rootPath: database.path,
                beginWithTestingEnvironment: true, backupData: nil, auxiliaryMethods: telegramAccountAuxiliaryMethods)
            let result = try OfflineAccount.first(open |> filter { if case .upgrading = $0 { return false }; return true })
            guard case let .authorized(account) = result else { return XCTFail("Could not reopen the synthetic account") }
            context.offline = account
            XCTAssertFalse(FileManager.default.fileExists(atPath: png.path))
        } else {
            context.offline = try OfflineAccount.open(at: database.path, manager: manager, methods: telegramAccountAuxiliaryMethods).account
        }
        setupMedia(context.account)
        if useChannel && !cold {
            _ = try OfflineAccount.first(context.account.postbox.transaction { t in t.updatePeersInternal([peer]) { $1 }; return true })
        }
        context.navigation._frameRect = CGRect(x: 0, y: 0, width: 400, height: 300)
        let identity = database.appendingPathComponent("chosen-resource")
        var saved: [TelegramWallpaper?] = []
        if !cold {
            panels.answer = png
            let callback: (TelegramWallpaper?) -> Void = { result in
                XCTAssertTrue(Thread.isMainThread)
                saved.append(result)
            }
            let selected: (Bool, TelegramWallpaper?) = (true, nil)
            let channel = try XCTUnwrap(ChannelWallpapersHost(LoomScreenArguments(account: context, native: [
                "peerId": peer.id, "level": Int32(20), "selected": selected, "callback": callback
            ])))
            var events = 0
            let picker = try XCTUnwrap(WallpaperPickerHost(LoomScreenArguments(account: context, native: ["complete": callback])))
            func presented() -> LoomScreenModal? {
                LoomModals.controllers(in: context.window).compactMap { $0 as? LoomScreenModal }.last { $0.screen.screenId == "wallpaper.preview" }
            }
            if useChannel {
                let action = try XCTUnwrap(LoomActionRequest(.channelWallpapersImportFile, ["custom", "done"]))
                channel.perform(action, call: .init { name, args in
                    XCTAssertTrue(Thread.isMainThread)
                    XCTAssertEqual(name, "done")
                    XCTAssertEqual(args.first, "applied")
                    events += 1
                })
            } else {
                let action = try XCTUnwrap(LoomActionRequest(.importWallpaper, ["imported"]))
                picker.perform(action, call: .init { event, _ in XCTFail("Rejected fixture " + event) })
            }
            try waitFor("original file preview") { presented() != nil }
            let modal = try XCTUnwrap(presented())
            defer { modal.modal?.close() }
            _ = modal.screen.view
            let bound: WallpaperPreviewHost? = modal.screen.hostObject("wallpapers")
            let preview = try XCTUnwrap(bound)
            let read = try XCTUnwrap(LoomReadRequest(.wallpaperPreviewState, []))
            var state: LoomRecord = [:]
            let stop = preview.observe(read, call: .init { _, _ in }) {
                if case let .record(r) = $0 { state = r }
            }
            defer { stop() }
            try waitFor("prepared photo") { state["patternImage"]?.asString?.hasPrefix("wpLoaded:") == true }
            XCTAssertEqual(state["wallpaperKind"], "photo")
            XCTAssertEqual(state["isBlurred"], false)
            let key = try XCTUnwrap(state["patternImage"]?.asString)
            var seen: LoomPixelImage?
            _ = preview.loadImage(key, size: size, scale: 1) { image, _ in seen = image }
            checkPixels(try XCTUnwrap(seen), "chosen")
            XCTAssertTrue(decoder.launched.contains("ImageDecodeService"))
            if blurred {
                preview.perform(try XCTUnwrap(LoomActionRequest(.wallpaperPreviewToggleBlur, [])), call: .init { _, _ in })
                try waitFor("blur selected") { state["isBlurred"] == true }
            }
            try FileManager.default.removeItem(at: png)
            panels.answer = nil
            preview.perform(try XCTUnwrap(LoomActionRequest(.wallpaperPreviewApply, [false])), call: .init { _, _ in })
            if useChannel {
                try waitFor("channel Apply") { events > 0 }
                XCTAssertEqual(events, 1)
                channel.perform(try XCTUnwrap(LoomActionRequest(.channelWallpapersCancelImport, [])), call: .init { _, _ in })
                channel.finish(.string("imported"))
                let answer = try XCTUnwrap(saved.first ?? nil)
                // No server writes. Persist the returned selection in this test channel only.
                _ = try OfflineAccount.first(context.account.postbox.transaction { t in
                    t.updatePeerCachedData(peerIds: [peer.id]) { _, _ in CachedChannelData().withUpdatedWallpaper(answer) }
                    return true
                })
            } else { try waitFor("settings Apply") { !saved.isEmpty } }
            XCTAssertEqual(panels.opened.count, 1)
            XCTAssertEqual(saved.count, 1)
            print("CHANNEL Apply delivered", saved.count, "blur", blurred)
            withExtendedLifetime(picker) {}
        }
        let current: Wallpaper
        if useChannel {
            let item = try OfflineAccount.first(context.engine.data.get(TelegramEngine.EngineData.Item.Peer.CachedData(id: peer.id)))
            let answer = try XCTUnwrap((item as? CachedChannelData)?.wallpaper)
            guard case let .file(file) = answer else { return XCTFail("No selected .file in channel") }
            XCTAssertEqual(file.file.resource.id, file.file.previewRepresentations.last?.resource.id)
            current = .image(file.file.previewRepresentations, settings: file.settings)
        } else {
            current = LaunchThemeSettings.read(manager, systemIsDark: nil).settings.wallpaper.wallpaper
        }
        guard case let .image(reps, settings) = current else { return XCTFail("Actual setting is not the selected image") }
        XCTAssertEqual(settings.blur, blurred)
        XCTAssertEqual(reps.count, 2)
        let full = try XCTUnwrap(reps.last), small = try XCTUnwrap(reps.first)
        XCTAssertNotEqual(full.resource.id, small.resource.id)
        let key = full.resource.id.stringRepresentation
        if cold {
            XCTAssertEqual(try String(contentsOf: identity, encoding: .utf8), key)
        } else {
            let result = try XCTUnwrap(saved.first ?? nil)
            guard case let .file(info) = result else { return XCTFail("Apply did not return a file") }
            XCTAssertEqual(info.file.resource.id, full.resource.id)
            XCTAssertEqual(info.file.previewRepresentations.first?.resource.id, small.resource.id)
            try key.write(to: identity, atomically: true, encoding: .utf8)
        }
        print("CHANNEL selected", cold ? "cold" : "applied", "actual settings image", full.dimensions.width,
              full.dimensions.height, "thumbnail", small.dimensions.width, small.dimensions.height, "blur", settings.blur)
        func readDisk(_ path: String, _ label: String) throws {
            let content = try XCTUnwrap(EngineMediaBoxContent.read(path: path), "Could not read " + label)
            XCTAssertGreaterThan(content.count, 100)
            try content.write(to: outputs.appendingPathComponent(label))
            print("CHANNEL disk", label, content.count)
        }
        for (role, rep) in [("resource", full), ("thumbnail",small)] {
            let id = EngineMediaResource.Id(rep.resource.id)
            try waitFor(role) { self.context.engine.resources.completedResourceStoragePath(id: id) != nil }
            let path = try XCTUnwrap(context.engine.resources.completedResourceStoragePath(id: id))
            try readDisk(path, role)
        }
        let files = try FileManager.default.contentsOfDirectory(at: cache, includingPropertiesForKeys: nil)
        for (role, dark) in [("light", "0"), ("dark", "1")] {
            let matches = files.filter { $0.lastPathComponent.hasPrefix(key) && $0.lastPathComponent.hasSuffix("_isDark__" + dark + ".png") }
            XCTAssertEqual(matches.count, 1)
            try readDisk(try XCTUnwrap(matches.first).path, role)
        }
        if cold {
            try inspectCache(try XCTUnwrap(current.cloudWallpaper))
            XCTAssertTrue(decoder.launched.contains("ImageDecodeService"))
        }
        print("CHANNEL persisted selection verified", cold ? "cold" : "applied")
    }

    func testStorePhoto() throws { try exerciseEnvironment(false) }
    func testOpenStoredPhoto() throws { try exerciseEnvironment(true) }
}
