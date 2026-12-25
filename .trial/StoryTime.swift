#if os(Windows)
import Foundation

func localtime_r(_ time: UnsafePointer<time_t>, _ result: UnsafeMutablePointer<tm>) { _ = _localtime64_s(result, time) }
#endif
