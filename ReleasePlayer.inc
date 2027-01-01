
// Private QA extension. Same source, driver, positions and sample values in both executables.
#if os(Linux)
import Glibc
import MediaPlayerAudio

// Avoid timing an artificial starvation caused by requesting 1.12 s of PCM without sleeping.
// The existing feature tap observes the first 1.6 s, then switches itself off.
private final class ReadyPCM: MediaPlayerAudioTap {
    private let lock = NSLock()
    private var bytes = 0
    var tapIsActive: Bool { lock.withLock { bytes < 16 * 4410 * 4 } }
    let tapActivation = 1
    func feedAudioTap(_ data: Data, sampleIndex: Int64, restart: Bool) {
        lock.withLock { bytes += data.count }
    }
}

private struct BenchError: Error, CustomStringConvertible {
    let description: String
    init(_ text: String) { description = text }
}

private func must(_ condition: Bool, _ why: @autoclosure () -> String) throws {
    guard condition else { throw BenchError(why()) }
}

private func stamp() -> UInt64 { DispatchTime.now().uptimeNanoseconds }
private func processNS() -> UInt64 {
    var value = timespec()
    precondition(clock_gettime(CLOCK_PROCESS_CPUTIME_ID, &value) == 0)
    return UInt64(value.tv_sec) * 1_000_000_000 + UInt64(value.tv_nsec)
}

private extension RecordedDecoder {
    var streamCount: Int { lock.withLock { tracks.count } }
    var numberHeld: Int { lock.withLock { deferred.count } }
}

private final class ObserverForRelease {
    enum Event { case seek, play, pause, sound }
    struct Seen {
        var waiting: UInt64 = 0
        var clock: UInt64 = 0
        var done: UInt64 = 0
    }
    private let lock = NSLock()
    private let signal = DispatchSemaphore(value: 0)
    private var requested: Event?
    private var target: Double = 0
    private var id = 0
    private var answer = Seen()
    private var current: MediaPlayerClock?
    private var clocks = 0
    private var problem: String?
    var moving: Bool { lock.withLock { current?.rate == 1 } }
    var clockCount: Int { lock.withLock { clocks } }

    func receiveClock(_ value: MediaPlayerClock?) {
        let instant = stamp()
        guard let value else { return }
        lock.withLock {
            clocks += 1
            current = value
            if requested == .seek || requested == .sound { answer.clock = instant }
        }
    }

    func receive(_ state: MediaPlayerStatus) {
        let instant = stamp()
        let wake = lock.withLock { () -> Bool in
            if state.isFailed { problem = "decoder failed at \(state)" }
            guard let request = requested else { return false }
            if problem != nil { requested = nil; return true }
            guard state.seekId == id, state.timestamp == target else { return false }
            if case let .buffering(_, playing) = state.status, request == .seek || request == .sound {
                if playing == (request == .sound), answer.waiting == 0 { answer.waiting = instant }
                return false
            }
            let wantsPlay = request == .play || request == .sound
            guard state.status == (wantsPlay ? .playing : .paused), state.duration == 8 else { return false }
            let moving = request == .play
            if state.moves != moving || current?.seconds != target || current?.rate != (moving ? 1 : 0) || clocks != id + 1 {
                problem = "clock or state mismatch, event \(request), clocks \(clocks), status \(state)"
            }
            answer.done = instant
            requested = nil
            return true
        }
        if wake { signal.signal() }
    }

    func observe(_ event: Event, position: Double, seek: Int, _ invoke: () -> Void) throws -> Seen {
        lock.withLock {
            answer = Seen()
            requested = event
            target = position
            id = seek
        }
        let start = stamp()
        invoke()
        guard signal.wait(timeout: .now() + 6) == .success else {
            throw BenchError("Timeout waiting for \(event) at \(position), seek \(seek)")
        }
        var result = try lock.withLock { () throws -> Seen in
            if let problem { throw BenchError(problem) }
            return answer
        }
        try must(result.done > start, "Nonmonotonic response")
        if event == .seek || event == .sound {
            try must(start <= result.waiting && result.waiting <= result.clock && result.clock <= result.done,
                     "Missing seek publication, clock or final status for \(seek): \(result)")
            result.waiting -= start
            result.clock -= start
        }
        result.done -= start
        return result
    }
}

private final class ReleasePlayerScenario {
    private let time: RecordedTime
    private let decoder: RecordedDecoder
    private let audio: HeadlessAudio
    private let engine: TelegramEngine
    private let warmup = 16
    private let count = 96
    private var samples = [(String, [UInt64])]()
    private var cpu = [(String, UInt64, UInt64)]()

    init(_ time: RecordedTime, _ decoder: RecordedDecoder, _ audio: HeadlessAudio, _ engine: TelegramEngine) {
        self.time = time
        self.decoder = decoder
        self.engine = engine
        self.audio = audio
    }

    private func usePlayer(video: Bool, perform: (MediaPlayer, ObserverForRelease) throws -> Void) throws {
        let observer = ObserverForRelease()
        let player = MediaPlayer(engine: engine, userLocation: .other, userContentType: video ? .video : .audio,
                                 reference: .standalone(resource: LocalFileMediaResource(fileId: video ? 8131 : 8132)),
                                 streamable: false, video: video, preferSoftwareDecoding: true, enableSound: !video,
                                 volume: 1, fetchAutomatically: false, extractsAudioFeatures: !video, resourceSize: 4096, appliesContentFilter: false)
        let status = player.status.start(next: observer.receive)
        let clock = player.timebase.start(next: observer.receiveClock)
        defer { status.dispose(); clock.dispose() }
        try perform(player, observer)
    }

    private func until(_ event: String, _ match: () -> Bool) throws {
        let end = stamp() + 4_000_000_000
        while !match() {
            if stamp() > end { throw BenchError("Timeout during untimed setup or teardown: \(event)") }
            Thread.sleep(forTimeInterval: 0.001)
        }
    }
    private func batch(_ name: String, _ loop: (Int) throws -> Void) throws {
        for i in 0 ..< warmup { try loop(i) }
        let start = stamp()
        let begin = processNS()
        for i in warmup ..< (warmup + count) { try loop(i) }
        let cpuTime = processNS() - begin
        let wallTime = stamp() - start
        cpu.append((name, cpuTime, wallTime))
    }
    func run() throws {
        let n = warmup + count
        let positions = (0 ..< n).map { Double((11 * $0) % 27 + 1) * 0.25 }
        try usePlayer(video: true) { player, observer in
            var data = [ObserverForRelease.Seen]()
            data.reserveCapacity(count)
            try batch("seek") { i in
                let t = positions[i]
                let answer = try observer.observe(.seek, position: t, seek: i) { player.seek(timestamp: t, play: false) }
                if i >= warmup { data.append(answer) }
            }
            try must(decoder.seeksInMicros == positions.map { Int64($0 * 1_000_000) }, "Missing or duplicate decoder seek")
            try must(observer.clockCount == n && decoder.openCount == n, "Different decoder work")
            try until("one video left") { self.decoder.streamCount == 1 }
            samples += [("waiting", data.map(\.waiting)), ("clock", data.map(\.clock)), ("seek", data.map(\.done))]
            let t = positions[n - 1]
            var play: [UInt64] = [], pause: [UInt64] = []
            play.reserveCapacity(count)
            pause.reserveCapacity(count)
            try batch("toggle") { i in
                let a = try observer.observe(.play, position: t, seek: n - 1) { player.play() }
                let b = try observer.observe(.pause, position: t, seek: n - 1) { player.pause() }
                if i >= warmup { play.append(a.done); pause.append(b.done) }
            }
            try must(observer.clockCount == n && decoder.openCount == n, "Toggle unexpectedly reopened the decoder")
            samples += [("play", play), ("pause", pause)]
        }
        try until("video teardown") { self.decoder.streamCount == 0 }
        let ready = ReadyPCM(), previousTap = MediaPlayerAudioFeatureHooks.makeTap
        MediaPlayerAudioFeatureHooks.install { ready }
        defer { MediaPlayerAudioFeatureHooks.makeTap = previousTap }
        try usePlayer(video: false) { player, observer in
            _ = try observer.observe(.sound, position: 3.25, seek: 0) { player.seek(timestamp: 3.25, play: true) }
            let packet = [UInt8](repeating: 0x33, count: 1764)
            var initial: [UInt8] = []
            try until("initial PCM") {
                guard let out = self.audio.outputs.last, out.isRunning else { return false }
                initial = out.render(frames: 441)
                return out.filled > 0
            }
            try must(initial == packet, "Unexpected first PCM")
            try until("audio clock started") { observer.moving }
            try until("1.6 s of PCM supplied") { !ready.tapIsActive }
            guard let out = audio.outputs.last else { throw BenchError("No sound output") }
            var frames: [UInt64] = []
            frames.reserveCapacity(count)
            try batch("pcm") { i in
                let begin = stamp()
                let result = out.render(frames: 441)
                let end = stamp()
                try must(result == packet && out.filled == 1764, "Missing or corrupted PCM in callback \(i)")
                time.advance(0.01)
                if i >= warmup { frames.append(end - begin) }
            }
            try must(observer.clockCount == 1 && observer.moving, "Audio clock lost or unexpectedly replaced")
            samples.append(("pcm", frames))
            player.pause()
        }
        try until("audio teardown") { self.decoder.streamCount == 0 }
        try must(decoder.numberHeld == 0 && decoder.openCount == n + 1 && decoder.errors.isEmpty, "Unfinished or failed decoder work")
        for (name, values) in samples {
            try must(values.count == count && !values.contains(0), "Incomplete samples")
            print("PLAYER-BENCH\twall\t\(name)\t\(values.map { String($0) }.joined(separator: ","))")
        }
        for (name, process, elapsed) in cpu {
            print("PLAYER-BENCH\tcpu\t\(name)\t\(process),\(elapsed)")
        }
        print("PLAYER-BENCH-END\t\(warmup)\t\(count)\t\(decoder.openCount)")
    }
}

final class RealPlayerPerformanceTests: XCTestCase {
    func testPlaybackObservations() throws {
        #if DEBUG
        XCTFail("An optimized release build is required")
        return
        #else
        let time = RecordedTime(), decoder = RecordedDecoder()
        let audio = HeadlessAudio(now: { time.now }), previous = Platform.current
        Platform.install(Platform.headless(isolatedHelpers: decoder.backend, audio: audio))
        defer { Platform.install(previous) }
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        addTeardownBlock { try? FileManager.default.removeItem(at: folder) }
        let engine = TelegramEngine(account: try OfflineAccount.open(at: folder.path).account)
        let scenario = ReleasePlayerScenario(time, decoder, audio, engine)
        let done = expectation(description: "Verified release samples")
        DispatchQueue.global(qos: .userInitiated).async {
            defer { done.fulfill() }
            do { try scenario.run() } catch { XCTFail("Invalid benchmark: \(error)") }
        }
        wait(for: [done], timeout: 65)
        #endif
    }
}
#endif
