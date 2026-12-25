import Foundation
import LoomCore
import LoomDesktop
import PlatformServices
import TelegramStart
#if os(macOS)
import PlatformMac
#elseif os(Linux)
import LinuxServices
#elseif os(Windows)
import PlatformWindows
import WindowsServices
#endif

#if os(Windows)
WindowsOutput.prepare()
#endif
let removal: URL?
do { removal = try TelegramStart.removalFolder(Array(CommandLine.arguments.dropFirst())) }
catch { report("\(error)"); exit(1) }

func report(_ message: String) { try? FileHandle.standardError.write(contentsOf: Data((message + "\n").utf8)) }

let given = Array(CommandLine.arguments.dropFirst())
if TelegramStart.installsUpdate(given, warn: report) { exit(0) }
var arguments = given
let markedLinks = TelegramStart.takeMarkedLinks(from: &arguments)

func take(_ name: String) -> String? {
    guard let index = arguments.firstIndex(of: name), arguments.indices.contains(index + 1) else { return nil }
    defer { arguments.removeSubrange(index ... index + 1) }
    return arguments[index + 1]
}

func takeFlag(_ name: String) -> Bool {
    let count = arguments.count
    arguments.removeAll { $0 == name }
    return arguments.count < count
}

let folder = take("--root").map { URL(fileURLWithPath: $0) } ?? TelegramStart.home
let screen = take("--open")
let sample = take("--sample")
let pages = take("--pages")
let peer = take("--peer").flatMap(Int.init)
let mapTiles = take("--map-tiles")
let production = takeFlag("--production") || TelegramStart.hasOwnFolder && sample == nil
let isDark = takeFlag("--night") ? true : takeFlag("--day") ? false : nil
let links = markedLinks + TelegramStart.takeLinks(from: &arguments)
var windowButtons: CGPoint?

do {
    #if os(macOS)
    Platform.install(MacPlatform(input: WindowInput.start()))
    windowButtons = CGPoint(x: 19, y: 19)
    #elseif os(Linux)
    LinuxServices.install(options: StartServices.options())
    StartSound.install()
    #elseif os(Windows)
    WindowsServices.install(options: WindowsServices.Options(input: WindowInput.start(), films: StartFilms.make()))
    #else
    Platform.install(Platform.headless(input: WindowInput.start(), films: StartFilms.make()))
    #endif
    let program = try LoomHostProgram(removal == nil ? arguments : [], size: TelegramStart.size)
    #if os(Windows)
    WindowsTimeZone.repairCurrent()
    #endif
    if let removal {
        try TelegramStart.removeData(in: removal, warn: report)
        exit(0)
    }
    let start = try TelegramStart(folder: folder, size: program.size, isDark: isDark, usesTestServers: !production, mapTiles: mapTiles, links: links, warn: report)
    registerLinks()
    if let sample {
        start.start(first: screen, state: peer.map { ["peerId": .int($0)] } ?? [:], sample: sample)
        #if DEBUG
        try pages.map { try start.openEveryPage(of: URL(fileURLWithPath: $0)) }
        #endif
    } else if let screen {
        guard start.open(screen) else { throw CocoaError(.featureUnsupported, userInfo: [NSLocalizedDescriptionKey: "\(screen) can't be opened"]) }
    } else {
        start.start()
    }
    let finished = try program.run(start.window, title: "Telegram", buttons: windowButtons)
    start.finish(restart: TelegramStart.restartArguments(given, links: links))
    exit(finished && start.unopened == nil ? 0 : 1)
} catch is TelegramStart.LinksHandedOver {
    exit(0)
} catch {
    report("\(error)")
    exit(1)
}
