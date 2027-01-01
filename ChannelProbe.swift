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
#if FRAME_PAGE
import LoomDesktop
@testable import LoomRenderer
#endif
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

    private func inspectWarmTile(_ result: TelegramWallpaper, peerId: EnginePeer.Id) throws {
        defer { fixtureDice = nil }
        let wallpaper = Wallpaper(result)
        let before = cachedBackground(wallpaper, palette: dayClassicPalette, size: size)
        print("CHANNEL cached before explicit warm", before != nil)
        let finished = Atomic<Bool>(value: false), observed = Atomic<LoomPixelImage?>(value: nil)
        ImageDecodeClient.synchronousQueue.async { [size = self.size] in
            let ready = generateTheme(palette: dayClassicPalette, cloudTheme: nil, bubbled: false, fontSize: 13,
                                      wallpaper: ThemeWallpaper(wallpaper: wallpaper), backgroundSize: size)
            if case let .background(image, _, _, _) = ready.backgroundMode { _ = observed.swap(image.cgImage) }
            _ = finished.swap(true)
        }
        try waitFor("warm background") { finished.with { $0 } }
        if let image = observed.with({ $0 }) { checkPixels(image, "warmed-theme") }
        else { print("CHANNEL pixels warmed-theme missing"); XCTFail("No image when warming theme") }
        print("CHANNEL cached after explicit warm", cachedBackground(wallpaper, palette: dayClassicPalette, size: size) != nil)
        let selected: (Bool, TelegramWallpaper?) = (true, result)
        let callback: (TelegramWallpaper?) -> Void = { _ in XCTFail("Opening must not confirm again") }
        let channel = try XCTUnwrap(ChannelWallpapersHost(LoomScreenArguments(account: context, native: [
            "peerId": peerId, "level": Int32(20), "selected": selected, "callback": callback
        ])))
        var screen = LoomScreenConfiguration()
        channel.bind(&screen)
        let channelImages = try XCTUnwrap(screen.images)
        let read = try XCTUnwrap(LoomReadRequest(.channelWallpapersState, []))
        var state: LoomRecord = [:]
        let stop = channel.observe(read, call: .init { _, _ in }) {
            if case let .record(r) = $0 { state = r }
        }
        defer { stop() }
        try waitFor("warm channel") { state["loaded"] == true }
        guard case let .record(tile)? = state["custom"] else { return XCTFail("No custom tile on reopen") }
        let name = tile["image"]?.asString ?? ""
        print("CHANNEL warm tile", name, "colors", tile["colors"]?.asList?.count ?? 0)
        XCTAssertEqual(tile["id"], "custom")
        XCTAssertTrue(name.hasPrefix("channelWallpaper:custom:"))
        var loaded: LoomPixelImage?
        _ = channelImages.loadImage(name, size: size, scale: 1) { image, _ in loaded = image }
        if let loaded { checkPixels(loaded, "warmed-tile") }
        else { print("CHANNEL pixels warmed-tile missing"); XCTFail("Missing warmed custom tile") }
    }

    private func inspect(_ preview: WallpaperPreviewHost, _ stage: String) throws -> () -> Void {
        var state: LoomRecord = [:]
        let read = try XCTUnwrap(LoomReadRequest(.wallpaperPreviewState, []))
        let stop = preview.observe(read, call: .init { _, _ in }) {
            if case let .record(r) = $0 { state = r }
        }
        do {
            try waitFor(stage) { state["patternImage"]?.asString?.hasPrefix("wpLoaded:") == true }
            XCTAssertEqual(state["wallpaperKind"], "photo")
            XCTAssertEqual(state["custom"], true)
            XCTAssertEqual(state["isBlurred"], false)
            let key = try XCTUnwrap(state["patternImage"]?.asString)
            XCTAssertTrue(preview.handles(key))
            var loaded: LoomPixelImage?
            _ = preview.loadImage(key, size: size, scale: 1) { image, _ in loaded = image }
            checkPixels(try XCTUnwrap(loaded), stage)
            return stop
        } catch { stop(); throw error }
    }

    private func exportPicture(_ image: LoomPixelImage?, _ file: String) throws {
        guard let image else { print("CHANNEL unavailable", file); return }
        let folder = try XCTUnwrap(ProcessInfo.processInfo.environment["TILE_PICTURES"])
        let url = URL(fileURLWithPath: folder).appendingPathComponent(file + ".png")
        let bytes = try XCTUnwrap(Platform.current.pngData(image))
        try bytes.write(to: url)
        print("CHANNEL saved", file, image.width, image.height, bytes.count)
    }

    private func firstImage(_ tile: LoomRecord, _ images: LoomImageSource, _ key: String) throws {
        let name = try XCTUnwrap(tile["image"]?.asString)
        let colors = try XCTUnwrap(tile["colors"]?.asList)
        var rgb: [String] = []
        for color in colors {
            guard case let .int(value) = color else { return XCTFail("Not RGB") }
            rgb.append(String(format: "#%06X", value & 0xFFFFFF))
        }
        print("CHANNEL first", key, "image", name.isEmpty ? "nil" : name, "fallback", rgb,
              "rotation", tile["rotation"] ?? .null, "phase", tile["phase"] ?? .null)
        XCTAssertTrue(Thread.isMainThread)
        if name.isEmpty {
            XCTAssertEqual(colors.count, 4)
            print("CHANNEL no supplied image", key)
            return
        }
        XCTAssertEqual(colors.count, 0)
        XCTAssertTrue(images.handles(name))
        var supplied: LoomPixelImage?
        _ = images.loadImage(name, size: size, scale: 1) { picture, _ in supplied = picture }
        let raw = try XCTUnwrap(supplied)
        checkPixels(raw, key)
        try exportPicture(raw, key + "-loadImage")
    }

    // Only the original first host record, unmodified arguments and the host's bound image source.
    private func renderFirst(_ key: String, data: Value, imported: [Value]?, images: LoomImageSource) throws {
        #if FRAME_PAGE
        print("CHANNEL rendering", key)
        DesktopStage.install()
        RenderWindows.drawsFrames = true
        let box = CGSize(width: 370, height: 600)
        let window = FeatureTestWindow(box)
        let stage = try DesktopStage(window, title: "Channel Wallpaper")
        let rootScreen = stage.embed()
        let document = try XCTUnwrap(LoomScreenRegistry.entry("channel.wallpapers")?.source)
        let page = try LoomScreenController(document, environment: context.loomUI, state: ["data": data])
        page.images = images
        page._frameRect = CGRect(origin: .zero, size: box)
        page.loadViewIfNeeded()
        let view = try XCTUnwrap(page.platformView)
        view.structuralAnimation = 0
        let content = try XCTUnwrap(window.contentView)
        content.addSubview(page.view)
        XCTAssertTrue(page.view.window === window)
        defer { window.close() }
        page.set("data", data)
        if let imported {
            XCTAssertTrue(page.handle("imported", imported))
            XCTAssertEqual(page.slotValue("importedCustom"), imported.last)
        }
        XCTAssertEqual(page.slotValue("data"), data)
        for _ in 0..<5 {
            view.updateNow()
            stage.arrange(in: box, scale: 2, time: ProcessInfo.processInfo.systemUptime)
            RunLoop.main.run(until: Date().addingTimeInterval(0.06))
        }
        XCTAssertEqual(page.slotValue("data"), data)
        let id = imported == nil ? "custom" : "imported"
        print("CHANNEL tile rectangle", key, String(describing: view.pageRect(id: id)))
        try exportPicture(view.snapshot(id: id, scale: 2), key + "-tile")
        try exportPicture(view.snapshot(id: "list", scale: 2), key + "-list")
        let hostScreen = stage.holder(of: "list")?.snapshot(scale: 2)
        print("CHANNEL screen source", key, hostScreen == nil ? "stage" : "list holder")
        try exportPicture(hostScreen ?? rootScreen.snapshot(scale: 2), key + "-screen")
        #endif
    }
    func testChannelWallpaperFileSurvivesConfirmationAndReopening() throws {
        let env = ProcessInfo.processInfo.environment
        let png = URL(fileURLWithPath: try XCTUnwrap(env["CHANNEL_PNG"]))
        let decoder = ObservedDecoder(URL(fileURLWithPath: try XCTUnwrap(env["CHANNEL_HELPERS"])))
        let panels = StandInPanels(), previous = Platform.current, originalDecoder = ImageDecodeClient.shared
        panels.answer = png
        Platform.install(Platform.headless(isolatedHelpers: decoder, filePanels: panels, input: previous.input, fonts: previous.fonts))
        ImageDecodeClient.install(ImageDecodeClient())
        defer { ImageDecodeClient.install(originalDecoder); Platform.install(previous) }

        let peer = testChannel(7, accessHash: .genericPublic(1))
        try open(peers: [peer])
        context.navigation._frameRect = CGRect(x: 0, y: 0, width: 400, height: 300)
        let selected: (Bool, TelegramWallpaper?) = (true, nil)
        var picked: [TelegramWallpaper?] = [], events: [[Value]] = []
        let callback: (TelegramWallpaper?) -> Void = { picked.append($0) }
        let channel = try XCTUnwrap(ChannelWallpapersHost(LoomScreenArguments(account: context, native: [
            "peerId": peer.id, "level": Int32(20), "selected": selected, "callback": callback
        ])))
        var screen = LoomScreenConfiguration()
        channel.bind(&screen)
        let channelImages = try XCTUnwrap(screen.images)
        let call = LoomCall { name, args in
            let onMain = Thread.isMainThread
            print("CHANNEL event", name, args.first?.asString ?? "?", "onMain", onMain)
            XCTAssertTrue(onMain)
            if onMain { events.append([.string(name)] + args) }
        }
        func presented() -> LoomScreenModal? {
            LoomModals.controllers(in: context.window).compactMap { $0 as? LoomScreenModal }.last { $0.screen.screenId == "wallpaper.preview" }
        }
        let choose = try XCTUnwrap(LoomActionRequest(.channelWallpapersImportFile, ["custom", "done"]))
        XCTAssertNil(presented())
        print("CHANNEL request channelWallpapersImportFile custom done")
        channel.perform(choose, call: call)
        try waitFor("present") { presented() != nil || !events.isEmpty }
        let panel = try XCTUnwrap(panels.opened.first)
        XCTAssertEqual(panels.opened.count, 1)
        XCTAssertFalse(panel.allowsMultipleSelection)
        XCTAssertTrue(panel.allowedFileExtensions?.contains("png") == true)
        XCTAssertTrue(decoder.launched.contains("ImageDecodeService"))
        XCTAssertTrue(events.isEmpty)
        let modal = try XCTUnwrap(presented())
        defer { modal.modal?.close() }
        _ = modal.screen.view
        let bound: WallpaperPreviewHost? = modal.screen.hostObject("wallpapers")
        let preview = try XCTUnwrap(bound)
        let stop = try inspect(preview, "preview")
        defer { stop() }
        XCTAssertTrue(picked.isEmpty)
        // From here on no component can reopen the original file.
        try FileManager.default.removeItem(at: png)
        panels.answer = nil
        print("CHANNEL original removed, wallpaperPreviewApply false")
        preview.perform(try XCTUnwrap(LoomActionRequest(.wallpaperPreviewApply, [false])), call: .init { _, _ in })
        try waitFor("applied") { !events.isEmpty }
        XCTAssertEqual(events.count, 1)
        let applied = try XCTUnwrap(events.first)
        guard applied.count == 3, case let .record(tile) = applied[2] else { return XCTFail("No imported tile") }
        XCTAssertEqual(applied[0], "done")
        XCTAssertEqual(applied[1], "applied")
        XCTAssertEqual(tile["id"], "imported")
        let name = tile["image"]?.asString ?? ""
        print("CHANNEL tile", name, "colors", tile["colors"]?.asList?.count ?? 0)
        try firstImage(tile, channelImages, "imported")
        let readChannel = try XCTUnwrap(LoomReadRequest(.channelWallpapersState, []))
        var first: Value?
        let stopChannel = channel.observe(readChannel, call: .init { _, _ in }) { value in
            if case let .record(r) = value, r["loaded"] == true, first == nil { first = value }
        }
        try waitFor("initial host record") { first != nil }
        stopChannel()
        try renderFirst("imported", data: XCTUnwrap(first), imported: Array(applied.dropFirst()), images: channelImages)
        XCTAssertTrue(picked.isEmpty)
    }

    func testInstalledWallpaperIsVisibleOnFirstChannelRecord() throws {
        let env = ProcessInfo.processInfo.environment
        let png = URL(fileURLWithPath: try XCTUnwrap(env["CHANNEL_PNG"]))
        let decoder = ObservedDecoder(URL(fileURLWithPath: try XCTUnwrap(env["CHANNEL_HELPERS"])))
        let panels = StandInPanels(), previous = Platform.current, originalDecoder = ImageDecodeClient.shared
        Platform.install(Platform.headless(isolatedHelpers: decoder, filePanels: panels, input: previous.input, fonts: previous.fonts))
        ImageDecodeClient.install(ImageDecodeClient(cachesResults: false))
        defer { fixtureDice = nil; ImageDecodeClient.install(originalDecoder); Platform.install(previous) }

        let peer = testChannel(8, accessHash: .genericPublic(2))
        try open(peers: [peer])
        context.navigation._frameRect = CGRect(x: 0, y: 0, width: 400, height: 300)

        // Prepare the file through the media library alone. No preview, host, or theme loading.
        let bytes = try Data(contentsOf: png)
        let reps = try XCTUnwrap(try OfflineAccount.first(importWallpaperImage(account: context.account, data: bytes)))
        let largest = try XCTUnwrap(reps.last)
        XCTAssertEqual(largest.dimensions.width, 1200)
        XCTAssertEqual(largest.dimensions.height, 1520)
        let settings = WallpaperSettings()
        _ = try OfflineAccount.first(moveWallpaperToCache(engine: context.engine, wallpaper: .image(reps, settings: settings)))
        let media = TelegramMediaFile(
            fileId: EngineMedia.Id(namespace: 0, id: 7008), partialReference: nil,
            resource: largest.resource, previewRepresentations: reps, videoThumbnails: [],
            immediateThumbnailData: nil, mimeType: "image/png", size: Int64(bytes.count),
            attributes: [.ImageSize(size: largest.dimensions)], alternativeRepresentations: [])
        let installed = TelegramWallpaper.file(.init(id: 7008, accessHash: 3, isCreator: false, isDefault: false,
            isPattern: false, isDark: false, slug: "offline-fixture", file: media, settings: settings))
        _ = try OfflineAccount.first(context.account.postbox.transaction { transaction in
            transaction.updatePeerCachedData(peerIds: [peer.id]) { _, _ in CachedChannelData().withUpdatedWallpaper(installed) }
            return true
        })
        try FileManager.default.removeItem(at: png)
        let stored = try OfflineAccount.first(context.engine.data.get(TelegramEngine.EngineData.Item.Peer.CachedData(id: peer.id)))
        let saved = try XCTUnwrap((stored as? CachedChannelData)?.wallpaper)
        guard case let .file(info) = saved else { return XCTFail("No .file in cached channel data") }
        XCTAssertEqual(info.file.resource.id, largest.resource.id)
        let wallpaper = Wallpaper(saved)
        for (stage, palette) in [("light", dayClassicPalette), ("dark", darkPalette)] {
            let onDisk = backgroundExists(wallpaper, palette: palette)
            let inMemory = cachedBackground(wallpaper, palette: palette, size: size) != nil
            print("CHANNEL installed before", stage, "disk", onDisk, "memory", inMemory)
            XCTAssertTrue(onDisk)
            XCTAssertFalse(inMemory)
        }
        XCTAssertTrue(decoder.launched.contains("ImageDecodeService"))
        ImageDecodeClient.install(ImageDecodeClient(cachesResults: false))

        let selected: (Bool, TelegramWallpaper?) = (false, nil)
        var picked: [TelegramWallpaper?] = []
        let callback: (TelegramWallpaper?) -> Void = { picked.append($0) }
        let channel = try XCTUnwrap(ChannelWallpapersHost(LoomScreenArguments(account: context, native: [
            "peerId": peer.id, "level": Int32(20), "selected": selected, "callback": callback
        ])))
        var screen = LoomScreenConfiguration()
        channel.bind(&screen)
        let channelImages = try XCTUnwrap(screen.images)
        let read = try XCTUnwrap(LoomReadRequest(.channelWallpapersState, []))
        var loading = false, delivered = 0, first: Value?
        let stop = channel.observe(read, call: .init { _, _ in }) { [size = self.size] value in
            XCTAssertTrue(Thread.isMainThread)
            guard case let .record(r) = value else { return XCTFail("Not a channel record") }
            if r["loaded"] == false { loading = true; return }
            guard r["loaded"] == true else { return XCTFail("Missing loaded field") }
            delivered += 1
            guard case let .record(tile)? = r["custom"] else { return XCTFail("No installed tile") }
            let name = tile["image"]?.asString ?? ""
            print("CHANNEL installed record", delivered, "onMain", Thread.isMainThread,
                  "name", name, "colors", tile["colors"]?.asList?.count ?? 0)
            guard delivered == 1 else { return }
            XCTAssertEqual(r["installedTheme"], "")
            XCTAssertEqual(tile["id"], "custom")
            first = value
            do { try self.firstImage(tile, channelImages, "installed") }
            catch { XCTFail("First installed image: " + String(describing: error)) }
        }
        defer { stop() }
        try waitFor("installed channel wallpaper") { delivered > 0 }
        XCTAssertTrue(loading)
        try renderFirst("installed", data: XCTUnwrap(first), imported: nil, images: channelImages)
        XCTAssertTrue(picked.isEmpty)
        XCTAssertTrue(panels.opened.isEmpty)
        channel.finish(.string("custom"))
        XCTAssertEqual(picked.count, 1)
        let answer = try XCTUnwrap(picked.first ?? nil)
        guard case let .file(result) = answer else { return XCTFail("No .file in installed callback") }
        XCTAssertEqual(result.file.resource.id, largest.resource.id)
        XCTAssertEqual(result.slug, "offline-fixture")
        print("CHANNEL installed callback", "resourceMatches", result.file.resource.id == largest.resource.id,
              "records", delivered, "memoryAfter", cachedBackground(wallpaper, palette: dayClassicPalette, size: size) != nil)
    }
}
