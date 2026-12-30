import Foundation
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
        Thread.sleep(forTimeInterval: 0.6)
    }
}
