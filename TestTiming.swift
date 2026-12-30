import Foundation
import Dispatch
@main
struct TestTiming {
    static func main() {
        WindowSyncMeter.mark(1)
        WindowSyncMeter.mark(3, 1)
        WindowSyncMeter.mark(5, 3)
        WindowSyncMeter.mark(17, 1)
        WindowSyncMeter.mark(255)
        WindowSyncMeter.mark(0, 0)
        WindowSyncMeter.mark(1, 256)
        WindowSyncMeter.mark(1, -3)
        WindowSyncMeter.mark(17, 0)
        WindowSyncMeter.closing()
        for _ in 0..<4 {
            DispatchQueue.concurrentPerform(iterations: 4) { _ in
                for _ in 0..<1200 {
                    let token = WindowSyncMeter.startOperation(40, 4)
                    WindowSyncMeter.mark(41, 0, token)
                }
            }
            WindowSyncMeter.closing()
        }
        if let root = ProcessInfo.processInfo.environment["LOOM_TEST_PAUSE"] {
            let file = URL(fileURLWithPath: root).appendingPathComponent("permit")
            try! FileManager.default.removeItem(at: file)
            WindowSyncMeter.mark(57)
            WindowSyncMeter.closing()
            try! Data().write(to: file)
            WindowSyncMeter.mark(58)
            WindowSyncMeter.closing()
        }
        WindowSyncMeter.mark(59)
        Thread.sleep(forTimeInterval: 0.8)
    }
}
