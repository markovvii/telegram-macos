// Private QA only. Installed only into the tests of an isolated copy.
// No production instrumentation, no second player, no native device.
import AccountTestSupport
import Foundation
import MediaDecodeXPC
import PlatformServices
import SwiftSignalKit
import TelegramCore
import XCTest
@testable import MediaPlayerCore
#if os(macOS)
import CoreVideo
import IOSurface
#endif

private final class RecordedTime {
    private let lock = NSLock()
    private var value = 0.0
    var now: Double { lock.withLock { value } }
    func advance(_ dt: Double) { lock.withLock { value += dt } }
}

// A controllable peer of the real MediaDecodeClient, using its public wire format.
// The clip has 8 seconds, quarter-second pictures, or 100 ms of 44.1 kHz stereo per packet.
private final class RecordedDecoder {
    private struct Track {
        let audio: Bool
        var position = 0.0
        var marker: UInt8 = 0x11
        var sequence: Int64 = 0
    }
    private let lock = NSLock()
    private var tracks = [Int64: Track]()
    private var deferred = [Int64: (HeadlessIsolatedHelpers.Answer) -> Void]()
    private var gates = Set<Int64>()
    private var opens = 0
    private var seeks: [Int64] = []
    private var faults: [String] = []
    let backend = HeadlessIsolatedHelpers()
    var errors: [String] { lock.withLock { faults } }
    var seeksInMicros: [Int64] { lock.withLock { seeks } }
    var openCount: Int { lock.withLock { opens } }

    init() {
        for helper in [IsolatedHelper.mediaDecode, IsolatedHelper.mediaDecodeStandby] {
            backend.handle(helper.name) { [weak self] request, send in
                guard let self else { return send(.failure(.cancelled)) }
                guard let kind = MediaDecodeCommand.Kind(request.operation),
                      let command = MediaDecodeCommand(kind, request.payload) else {
                    self.lock.withLock { self.faults.append("unreadable request") }
                    return send(.failure(.malformedInput))
                }
                let response = self.lock.withLock { self.response(command, send) }
                if let response { send(response) }
            }
        }
    }

    func hold(_ micros: Int64) { _ = lock.withLock { gates.insert(micros) } }
    func pending(_ micros: Int64) -> Bool { lock.withLock { deferred[micros] != nil } }
    func release(_ micros: Int64, accepted: Bool = true) throws {
        let give = try XCTUnwrap(lock.withLock { deferred.removeValue(forKey: micros) })
        give(Self.message(MediaDecodeReply(accepted ? .sought : .rejected)))
    }

    func unblockAfterFailure() {
        let abandoned = lock.withLock {
            let callbacks = Array(deferred.values)
            gates.removeAll()
            deferred.removeAll()
            return callbacks
        }
        for callback in abandoned { callback(Self.message(MediaDecodeReply(.rejected))) }
    }

    private static func message(_ reply: MediaDecodeReply) -> HeadlessIsolatedHelpers.Answer {
        #if os(macOS)
        return .message(IsolatedMessage(reply.data))
        #else
        return .message(MediaDecodeFrames.message(reply))
        #endif
    }

    private func picture(_ words: [Int64]) -> HeadlessIsolatedHelpers.Answer {
        let reply = MediaDecodeReply(.frame, values: words)
        #if os(macOS)
        var pixels: CVPixelBuffer?
        let attrs = [kCVPixelBufferIOSurfacePropertiesKey: [:]] as CFDictionary
        guard CVPixelBufferCreate(nil, 2, 2, kCVPixelFormatType_32BGRA, attrs, &pixels) == kCVReturnSuccess,
              let pixels, let surface = CVPixelBufferGetIOSurface(pixels)?.takeUnretainedValue() else {
            faults.append("could not create IOSurface")
            return Self.message(MediaDecodeReply(.rejected))
        }
        return .message(IsolatedMessage(reply.data, attachments: IsolatedAttachments(surfaces: [surface])))
        #else
        guard let pixels = MediaPlaneBuffer(format: .bgra, width: 2, height: 2, bytes: [UInt8](repeating: 40, count: 16)) else {
            faults.append("could not create BGRA surface")
            return Self.message(MediaDecodeReply(.rejected))
        }
        return .message(MediaDecodeFrames.message(reply, pixels))
        #endif
    }

    private func response(_ command: MediaDecodeCommand, _ send: @escaping (HeadlessIsolatedHelpers.Answer) -> Void) -> HeadlessIsolatedHelpers.Answer? {
        switch command {
        case .warmUp, .release:
            return Self.message(MediaDecodeReply(.done))
        case let .close(id):
            tracks[id] = nil
            return Self.message(MediaDecodeReply(.done))
        case let .open(id, size, audio, hardware, _, _):
            if size != 4096 || hardware { faults.append("wrong reader path or decoder preference") }
            opens += 1
            tracks[id] = Track(audio: audio)
            var info: [Int64] = audio ? [0, 0, 44100, 2] : [2, 2, 0, 0]
            info += [8, 1, 0, MediaDecodeWire.word(1)]
            info += Array(repeating: 0, count: 7)
            info.append(MediaDecodeWire.word(audio ? 0 : 4))
            return Self.message(MediaDecodeReply(.opened, info: info))
        case let .seek(id, position, scale, _):
            guard var track = tracks[id], scale > 0 else { return bad("unknown seek") }
            let target = Double(position) / Double(scale)
            let micros = Int64((target * 1_000_000).rounded())
            seeks.append(micros)
            track.position = track.audio ? target : floor(target * 4) / 4
            track.marker = target < 3 ? 0x11 : 0x33
            tracks[id] = track
            if gates.remove(micros) != nil {
                deferred[micros] = send
                return nil
            }
            return Self.message(MediaDecodeReply(.sought))
        case let .read(id, _):
            guard var track = tracks[id] else { return bad("unknown read") }
            let start = track.position
            if start >= 8 { return Self.message(MediaDecodeReply(.ended)) }
            track.position += track.audio ? 0.1 : 0.25
            track.sequence += 1
            tracks[id] = track
            if track.audio {
                let packet = MediaDecodeAudioBatch.Packet(data: Data(repeating: track.marker, count: 4410 * 4),
                                                         sampleCount: 4410, ptsValue: Int64((start * 44100).rounded()), ptsTimescale: 44100)
                guard let bytes = MediaDecodeAudioBatch.encodePackets([packet], channels: 2) else { return bad("unencodable PCM") }
                return Self.message(MediaDecodeReply(.audio, values: [1, 0], bytes: bytes))
            }
            return picture([Int64(start * 4), 1, 4, track.sequence, 0, 0, 0, 0, 0])
        default:
            return bad("unexpected request")
        }
    }

    private func bad(_ reason: String) -> HeadlessIsolatedHelpers.Answer {
        faults.append(reason)
        return .failure(.malformedInput)
    }
}

private final class RecordedEvents {
    private let lock = NSLock()
    private var values: [MediaPlayerStatus] = []
    private var clocks: [MediaPlayerClock] = []
    private var actions: [String] = []
    func receive(_ value: MediaPlayerStatus) { lock.withLock { values.append(value) } }
    func receiveClock(_ value: MediaPlayerClock?) { if let value { lock.withLock { clocks.append(value) } } }
    func action(_ value: String) { lock.withLock { actions.append(value) } }
    var last: MediaPlayerStatus? { lock.withLock { values.last } }
    var clock: MediaPlayerClock? { lock.withLock { clocks.last } }
    var timebases: Int { lock.withLock { clocks.count } }
    var endings: [String] { lock.withLock { actions } }
    var history: [MediaPlayerStatus] { lock.withLock { values } }
}

private enum PlayerRecordError: Error { case timeout }
private func reached(_ label: String, _ match: () -> Bool, file: StaticString = #filePath, line: UInt = #line) throws {
    let end = ProcessInfo.processInfo.systemUptime + 8
    while !match() {
        guard ProcessInfo.processInfo.systemUptime < end else {
            XCTFail("No response to \(label)", file: file, line: line)
            throw PlayerRecordError.timeout
        }
        RunLoop.current.run(until: Date(timeIntervalSinceNow: 0.003))
    }
}

private final class RecordedRun {
    let events: RecordedEvents
    let player: MediaPlayer
    private let name: String
    private var step = 0
    private let status: Disposable
    private let timebase: Disposable

    init(_ name: String, _ engine: TelegramEngine, video: Bool) {
        self.name = name
        let events = RecordedEvents()
        let player = MediaPlayer(engine: engine, userLocation: .other, userContentType: video ? .video : .audio,
                             reference: .standalone(resource: LocalFileMediaResource(fileId: video ? 8131 : 8132)),
                             streamable: false, video: video, preferSoftwareDecoding: true, enableSound: !video,
                             volume: 1, fetchAutomatically: false, resourceSize: 4096, appliesContentFilter: false)
        self.events = events
        self.player = player
        status = player.status.start(next: events.receive)
        timebase = player.timebase.start(next: events.receiveClock)
    }

    deinit { status.dispose(); timebase.dispose() }

    // Only the arbitrary nonzero wall-clock epoch is normalized. Positions and rates are exact.
    func check(_ input: String, _ expected: MediaPlayerPlaybackStatus, _ position: Double,
               _ duration: Double, _ seek: Int, speed: Double = 1, volume: Float = 1,
               clock: Double? = nil, moving: Bool? = nil, failed: Bool = false,
               file: StaticString = #filePath, line: UInt = #line) throws {
        do {
            try reached(input, {
                guard let s = events.last, s.status == expected, s.timestamp == position,
                      s.duration == duration, s.seekId == seek, s.baseRate == speed, s.volume == volume,
                      s.isFailed == failed else { return false }
                if let moving, s.moves != moving { return false }
                if let clock {
                    guard let c = events.clock, c.rate == clock, c.seconds == position else { return false }
                }
                return true
            }, file: file, line: line)
        } catch {
            print("Expected \(input) \(expected) \(position) duration=\(duration) seek=\(seek), observed \(String(describing: events.last)), clock=\(String(describing: events.clock?.seconds)) rate=\(String(describing: events.clock?.rate))")
            for state in events.history.suffix(10) { print("Diagnostic status \(state)") }
            throw error
        }
        let s = try XCTUnwrap(events.last)
        let state: String
        switch s.status {
        case .paused: state = "paused"
        case .playing: state = "playing"
        case let .buffering(initial, requested): state = (initial ? "initial" : "waiting") + (requested ? "-play" : "-pause")
        }
        let observedClock = clock == nil ? "-" : (events.clock?.rate.description ?? "missing")
        let result = "\(state),\(s.timestamp),\(s.duration),\(s.seekId),\(s.baseRate),\(s.volume),\(s.isFailed),\(s.generationTimestamp == 0 ? 0 : 1),\(s.moves),\(observedClock)"
        record(input, result)
    }

    func record(_ input: String, _ result: String) {
        print("PLAYERQA\tplayer\t\(name)\t\(step)\t\(input)\t\(result)")
        step += 1
    }
}

final class RecordedPlayerTests: XCTestCase {
    // Execute this test in its own XCTest process. MediaDecodeClient.shared leases its platform backend.
    func testPlayerThroughDecoderAndClock() throws {
        XCTAssertTrue(Thread.isMainThread)
        let decoder = RecordedDecoder(), time = RecordedTime()
        let audio = HeadlessAudio(now: { time.now })
        let previous = Platform.current
        Platform.install(Platform.headless(isolatedHelpers: decoder.backend, audio: audio))
        defer { Platform.install(previous) }
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        addTeardownBlock { try? FileManager.default.removeItem(at: root) }
        let engine = TelegramEngine(account: try OfflineAccount.open(at: root.path).account)
        do {
            try videoSequence(engine, decoder, time)
        } catch {
            XCTFail("Video failed at seeks \(decoder.seeksInMicros), errors \(decoder.errors), \(error)")
            decoder.unblockAfterFailure()
        }
        try audioSequence(engine, decoder, audio)
        XCTAssertEqual(decoder.errors, [])
        print("PLAYERQA-END\tplayer")
    }

    private func videoSequence(_ engine: TelegramEngine, _ decoder: RecordedDecoder, _ time: RecordedTime) throws {
        let run = RecordedRun("video", engine, video: true)
        let player = run.player, events = run.events
        let pendingPlay = MediaPlayerPlaybackStatus.buffering(initial: false, whilePlaying: true)
        let pendingPause = MediaPlayerPlaybackStatus.buffering(initial: false, whilePlaying: false)
        try run.check("create", .paused, 0, 0, 0)
        let surface = MediaPlayerSurface()
        player.attachPlayerSurface(surface)
        try reached("attach video") { surface.updateVideoInHierarchy != nil }
        decoder.hold(1_125_000)
        player.seek(timestamp: 1.125, play: true)
        try reached("decoder seek") { decoder.pending(1_125_000) }
        try run.check("seek,1.125,play", pendingPlay, 1.125, 0, 0)
        surface.isActive = false
        try run.check("hide", pendingPause, 1.125, 0, 0)
        surface.isActive = true
        try run.check("show", pendingPlay, 1.125, 0, 0)
        player.seek(timestamp: 1.125, play: false)
        try run.check("seek,1.125,pause", pendingPause, 1.125, 0, 0)
        surface.detachPlayer()
        player.setBaseRate(1.25)
        try run.check("rate,1.25", pendingPause, 1.125, 0, 0, speed: 1.25)
        player.setVolume(0.5)
        try run.check("volume,0.5", pendingPause, 1.125, 0, 0, speed: 1.25, volume: 0.5)
        XCTAssertEqual(decoder.openCount, 1)
        XCTAssertEqual(events.timebases, 0)
        try decoder.release(1_125_000)
        try run.check("sought,1.125", .paused, 1.125, 8, 0, speed: 1.25, volume: 0.5, clock: 0)
        XCTAssertEqual(events.timebases, 1)
        player.play()
        try run.check("play", .playing, 1.125, 8, 0, speed: 1.25, volume: 0.5, clock: 1.25, moving: true)
        time.advance(0.0625)
        player.pause()
        try run.check("advance,0.0625,pause", .paused, 1.203125, 8, 0, speed: 1.25, volume: 0.5, clock: 0)
        decoder.hold(3_125_000)
        player.seek(timestamp: 3.125, play: true)
        try reached("old decoder seek") { decoder.pending(3_125_000) }
        try run.check("seek,3.125,play", pendingPlay, 3.125, 8, 1, speed: 1.25, volume: 0.5)
        player.pause()
        try run.check("pause", pendingPause, 3.125, 8, 1, speed: 1.25, volume: 0.5)
        decoder.hold(4_125_000)
        player.seek(timestamp: 4.125)
        try run.check("seek,4.125,inherit", pendingPause, 4.125, 8, 1, speed: 1.25, volume: 0.5)
        try decoder.release(3_125_000)
        try reached("replacement seek delivered to decoder") { decoder.pending(4_125_000) }
        XCTAssertEqual(events.timebases, 1)
        try decoder.release(4_125_000)
        try run.check("late,3.125,then,sought,4.125", .paused, 4.125, 8, 1, speed: 1.25, volume: 0.5, clock: 0)
        XCTAssertEqual(events.timebases, 2)
        XCTAssertFalse(events.history.contains { $0.timestamp == 3.125 && ($0.status == .playing || $0.status == .paused) })
        XCTAssertEqual(decoder.seeksInMicros, [1_125_000, 3_125_000, 4_125_000])
        run.record("seeks", decoder.seeksInMicros.map { String($0) }.joined(separator: ",") + ",clocks=\(events.timebases)")

        // No API call advances playback here. The real tick timer must observe the advanced clock.
        player.actionAtEnd = .action { events.action("action") }
        player.seek(timestamp: 7.75, play: true)
        try run.check("action,seek,7.75,play", .playing, 7.75, 8, 2, speed: 1.25, volume: 0.5, clock: 1.25, moving: true)
        time.advance(0.25)
        try reached("end callback from timer") { events.endings == ["action"] }
        try run.check("advance,0.25,timer", .paused, 8, 8, 2, speed: 1.25, volume: 0.5)
        // The raw host clock can pass the public duration before it is stopped.
        XCTAssertEqual(events.clock?.rate, 0)
        XCTAssertEqual(events.clock?.seconds, 8.0625)
        run.record("stop", "\(try XCTUnwrap(events.clock).seconds),\(events.endings.joined())")
        player.play()
        try run.check("replay", .playing, 0, 8, 3, speed: 1.25, volume: 0.5, clock: 1.25, moving: true)
        player.actionAtEnd = .loop { events.action("loop") }
        player.seek(timestamp: 8, play: true)
        try reached("loop exactly once") { events.endings == ["action", "loop"] }
        try run.check("loop,seek,8,play", .playing, 0, 8, 5, speed: 1.25, volume: 0.5, clock: 1.25, moving: true)
        decoder.hold(7_500_000)
        player.seek(timestamp: 7.5, play: true)
        try reached("rejectable seek") { decoder.pending(7_500_000) }
        try run.check("seek,7.5,play", pendingPlay, 7.5, 8, 6, speed: 1.25, volume: 0.5)
        try decoder.release(7_500_000, accepted: false)
        try run.check("reject,7.5", .paused, 7.5, 8, 6, speed: 1.25, volume: 0.5, failed: true)
        XCTAssertEqual(events.endings, ["action", "loop"])
        run.record("callbacks", events.endings.joined(separator: ","))
    }

    private func audioSequence(_ engine: TelegramEngine, _ decoder: RecordedDecoder, _ audio: HeadlessAudio) throws {
        let run = RecordedRun("audio", engine, video: false)
        let player = run.player, events = run.events
        try run.check("create", .paused, 0, 0, 0)

        func render(_ marker: UInt8) throws {
            var bytes = [UInt8]()
            try reached("first PCM packet") {
                guard let output = audio.outputs.last, output.isRunning else { return false }
                bytes = output.render(frames: 441)
                return output.filled != 0
            }
            XCTAssertEqual(audio.outputs.last?.filled, 441 * 4)
            XCTAssertEqual(bytes.count, 441 * 4)
            XCTAssertTrue(bytes.allSatisfy { $0 == marker })
            run.record("render,441", "\(bytes.count),\(try XCTUnwrap(bytes.first))")
        }

        decoder.hold(1_250_000)
        player.seek(timestamp: 1.25, play: true)
        try reached("audio seek") { decoder.pending(1_250_000) }
        try run.check("seek,1.25,play", .buffering(initial: false, whilePlaying: true), 1.25, 0, 0)
        player.pause()
        try run.check("pause", .buffering(initial: false, whilePlaying: false), 1.25, 0, 0)
        try decoder.release(1_250_000)
        try run.check("sought,1.25", .paused, 1.25, 8, 0, clock: 0)
        player.play()
        try run.check("play,before-output", .playing, 1.25, 8, 0, clock: 0, moving: false)
        try render(0x11)
        try run.check("first-packet", .playing, 1.25, 8, 0, clock: 1, moving: true)
        let first = try XCTUnwrap(events.clock)

        decoder.hold(3_250_000)
        player.seek(timestamp: 3.25, play: true)
        try reached("seek while sounding") { decoder.pending(3_250_000) && first.rate == 0 }
        try run.check("seek,3.25,play", .buffering(initial: false, whilePlaying: true), 3.25, 8, 1)
        try decoder.release(3_250_000)
        try run.check("sought,3.25,before-output", .playing, 3.25, 8, 1, clock: 0, moving: false)
        XCTAssertTrue(events.clock === first)
        try render(0x33)
        try run.check("second-packet", .playing, 3.25, 8, 1, clock: 1, moving: true)
        player.pause()
        try run.check("pause", .paused, 3.25, 8, 1, clock: 0)
        XCTAssertEqual(Array(decoder.seeksInMicros.suffix(2)), [1_250_000, 3_250_000])
    }
}
