#if os(Windows)
import Foundation
import WinSDK

let CLOCK_THREAD_CPUTIME_ID: Int32 = 3

@discardableResult
func clock_gettime(_ clock: Int32, _ time: UnsafeMutablePointer<timespec>) -> Int32 {
    var created = FILETIME(), ended = FILETIME(), kernel = FILETIME(), user = FILETIME()
    guard GetThreadTimes(GetCurrentThread(), &created, &ended, &kernel, &user) else { return -1 }
    let ticks = [kernel, user].reduce(Int64(0)) { $0 + Int64($1.dwHighDateTime) << 32 + Int64($1.dwLowDateTime) }
    time.pointee.tv_sec = numericCast(ticks / 10_000_000)
    time.pointee.tv_nsec = numericCast(ticks % 10_000_000 * 100)
    return 0
}

@discardableResult
func usleep(_ microseconds: UInt32) -> Int32 {
    Sleep((microseconds + 999) / 1000)
    return 0
}

func memmem(_ base: UnsafeRawPointer, _ count: Int, _ needle: UnsafeRawPointer, _ length: Int) -> UnsafeMutableRawPointer? {
    guard length > 0, count >= length else { return nil }
    for offset in 0 ... count - length where memcmp(base + offset, needle, length) == 0 { return UnsafeMutableRawPointer(mutating: base + offset) }
    return nil
}
#endif
