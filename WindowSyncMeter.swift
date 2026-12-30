import Foundation
import Dispatch

// Diagnostics for the local test build only. A single queue owns file I/O.
// Work on the UI / network threads is a timestamp and a bounded append.
// No method here accepts an event payload, peer, message, URL or RPC error.
public enum WindowSyncMeter {
    private static let trace = Sink()
    public static func mark(_ code: Int, _ value: Int = 0, _ operation: UInt32 = 0) {
        guard (1...199).contains(code), (0...255).contains(value) else { return }
        trace?.push(code, value, operation)
    }
    public static func startOperation(_ code: Int, _ kind: Int) -> UInt32 {
        guard (1...199).contains(code), (0...255).contains(kind) else { return 0 }
        return trace?.begin(code, kind) ?? 0
    }
    public static func activity() { trace?.activity() }
    public static func closing() { trace?.flush() }

    private struct Sample {
        let us: Int64
        let code: Int
        let value: Int
        let operation: UInt32
    }
    private final class Sink: @unchecked Sendable {
        private let origin = DispatchTime.now().uptimeNanoseconds
        private let lock = NSLock()
        private let queue = DispatchQueue(label: "LocalNumericWindowTimes", qos: .utility)
        private let timer: DispatchSourceTimer
        private var samples: [Sample] = []
        private let directory: URL
        private let permit: URL
        private let base: Int64
        private let offset: Int64
        private var activitySecond: Int64?
        func activity() {
            lock.lock()
            let bucket = elapsed() / 1000000
            if activitySecond != bucket {
                activitySecond = bucket
                if samples.count < 32768 {
                    samples.append(Sample(us: bucket * 1000000, code: 32, value: 1, operation: 0))
                } else { overflow &+= 1 }
            }
            lock.unlock()
        }
        private var overflow = 0
        private var serial: UInt32 = 0
        private var sequence = 0
        private var skipped = 0
        private var cost: UInt64 = 0
        private var last: Int64 = -10000000
        private var lastLease: Date?
        private var leaseAt: Int64 = 0

        init?() {
            let env = ProcessInfo.processInfo.environment
            guard let token = env["LOOM_TIMES_RUN"], token.utf8.count == 32,
                token.utf8.allSatisfy({ (48...57).contains($0) || (97...102).contains($0) }),
                let ms = env["LOOM_TIMES_ZERO"], let base = Int64(ms), base > 0, base < 5000000000000,
                let root = env["LOOM_TIMES_DIRECTORY"], !root.isEmpty else { return nil }
            let folder = URL(fileURLWithPath: root, isDirectory: true).standardizedFileURL
            let dir = folder.appendingPathComponent("core", isDirectory: true)
            let flag = folder.appendingPathComponent("permit")
            let files = FileManager.default
            guard folder.lastPathComponent == token,
                let info = try? files.attributesOfItem(atPath: flag.path),
                info[.type] as? FileAttributeType == .typeRegular,
                (try? files.contentsOfDirectory(atPath: dir.path))?.isEmpty == true else { return nil }
            self.base = base
            self.offset = Int64(Date().timeIntervalSince1970 * 1000000) - base * 1000
            self.directory = dir
            self.permit = flag
            self.timer = DispatchSource.makeTimerSource(queue: queue)
            self.samples.reserveCapacity(512)
            timer.schedule(deadline: .now() + .milliseconds(50), repeating: .milliseconds(300), leeway: .milliseconds(40))
            timer.setEventHandler { [weak self] in self?.commit() }
            timer.resume()
        }
        private func elapsed() -> Int64 {
            let t = DispatchTime.now().uptimeNanoseconds
            return offset + Int64((t >= origin ? t - origin : 0) / 1000)
        }
        func push(_ code: Int, _ value: Int, _ op: UInt32) {
            lock.lock()
            append(code, value, op)
            lock.unlock()
        }
        func begin(_ code: Int, _ kind: Int) -> UInt32 {
            lock.lock()
            defer { lock.unlock() }
            serial = serial == UInt32.max ? 1 : serial + 1
            append(code, kind, serial)
            return serial
        }
        private func append(_ code: Int, _ value: Int, _ op: UInt32) {
            if samples.count < 32768 {
                samples.append(Sample(us: elapsed(), code: code, value: value, operation: op))
            } else {
                overflow &+= 1
            }
        }
        func flush() { queue.sync { self.commit() } }
        private func commit() {
            let before = DispatchTime.now().uptimeNanoseconds
            lock.lock()
            let instant = elapsed()
            if samples.isEmpty && instant - last < 10000000 && skipped == 0 { lock.unlock(); return }
            var batch: [Sample] = []
            swap(&batch, &samples)
            skipped &+= overflow
            overflow = 0
            lock.unlock()
            let files = FileManager.default
            guard let a = try? files.attributesOfItem(atPath: permit.path),
                let revision = a[.modificationDate] as? Date else { skipped &+= batch.count; return }
            if revision != lastLease { lastLease = revision; leaseAt = instant }
            guard instant - leaseAt < 120000000 else { skipped &+= batch.count; return }
            // 240 is a monotonic/wall clock pair. 241 counts discarded rows.
            // 242 is the previous batch's write duration, in microseconds.
            let wall = Int64(Date().timeIntervalSince1970 * 1000000) - base * 1000
            var lines = ""
            lines.reserveCapacity(26 * batch.count + 128)
            for s in batch {
                lines += "\(s.us) \(s.code) \(s.value) \(s.operation)\n"
            }
            lines += "\(instant) 240 \(wall) \(sequence)\n"
            if skipped != 0 { lines += "\(instant) 241 \(skipped) 0\n" }
            lines += "\(instant) 242 \(cost) 0\n"
            let scratch = directory.appendingPathComponent("\(sequence).part")
            let done = directory.appendingPathComponent("\(sequence).rows")
            sequence &+= 1
            do {
                try Data(lines.utf8).write(to: scratch)
                try files.moveItem(at: scratch, to: done)
                last = instant
                skipped = 0
            } catch {
                try? files.removeItem(at: scratch)
                skipped &+= batch.count
            }
            cost = (DispatchTime.now().uptimeNanoseconds &- before) / 1000
        }
    }
}
