import Foundation
import Dispatch

// Test-only event codes. The launcher creates an empty numeric stream. With
// no launch token this has no sink, no background work and no file writes.
public enum WindowSyncMeter {
    private static let trace = Sink()
    public static func mark(_ code: Int, _ value: Int = 0) {
        guard (1...63).contains(code), (0...255).contains(value) else { return }
        trace?.push(code, value)
    }
    private final class Sink: @unchecked Sendable {
        private let start = DispatchTime.now().uptimeNanoseconds
        private let file: FileHandle
        private let gate = NSLock()
        private let q = DispatchQueue(label: "LocalNumericWindowTimes", qos: .utility)
        private var rows = 0
        private let offset: Int64
        init?() {
            let env = ProcessInfo.processInfo.environment
            guard let token = env["LOOM_TIMES_RUN"],
                token.count == 32, token.utf8.allSatisfy({ (48...57).contains($0) || (97...102).contains($0) }),
                let ms = env["LOOM_TIMES_ZERO"], let base = Int64(ms),
                base > 0 && base < 5000000000000 else { return nil }
            let path = (NSTemporaryDirectory() as NSString).appendingPathComponent("sync-" + token + ".part")
            guard let attrs = try? FileManager.default.attributesOfItem(atPath: path),
                (attrs[.type] as? FileAttributeType) == .typeRegular, (attrs[.size] as? NSNumber)?.int64Value == 0 else { return nil }
            let diff = Int64(Date().timeIntervalSince1970 * 1000) - base
            guard diff >= -1000 && diff < 90000,
                let f = FileHandle(forWritingAtPath: path) else { return nil }
            self.file = f
            self.offset = max(0, diff)
        }
        func push(_ code: Int, _ value: Int) {
            gate.lock()
            defer { gate.unlock() }
            let now = DispatchTime.now().uptimeNanoseconds
            guard now >= start, now - start < 180000000000, rows < 4096 else { return }
            let elapsed = offset + Int64((now - start) / 1000000)
            rows += 1
            q.async { [file = self.file] in
                try? file.write(contentsOf: Data("\(elapsed) \(code) \(value)\n".utf8))
            }
        }
    }
}
