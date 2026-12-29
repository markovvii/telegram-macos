"""Temporary timing probes for the pinned Linux stress run. No rows, keys or text leave the client."""
from pathlib import Path
import sys

def change(p, edits):
    old = body = Path(p).read_text()
    for a,b in edits:
        assert body.count(a)==1, (p, a[:80])
        body=body.replace(a,b)
    if "--check" not in sys.argv:
        Path(p).write_text(body)

helpers=r"""import Foundation
import Glibc

private let historyTiming = ProcessInfo.processInfo.environment["LOOM_TIMING_ONLY"] == "1"
@inline(__always) private func historyNow() -> Int {
    var stamp = timespec()
    clock_gettime(CLOCK_THREAD_CPUTIME_ID, &stamp)
    return stamp.tv_sec * 1_000_000_000 + stamp.tv_nsec
}
private func historyReport(_ stage: String, _ count: Int, _ edits: Int, _ singles: Int, _ work: Int, _ read: Int) {
    var stamp = timespec()
    clock_gettime(CLOCK_MONOTONIC, &stamp)
    let time = stamp.tv_sec * 1_000_000_000 + stamp.tv_nsec
    let row = "\n[rows-clock] \(time) \(stage) \(count) \(edits) \(singles) \(work) \(read)\n"
    FileHandle.standardError.write(Data(row.utf8))
}
"""

change("packages/Loom/Sources/LoomCore/ListTable.swift", [
    ("public struct LoomReversedListIndex {",helpers+"\npublic struct LoomReversedListIndex {"),
    ("""        if count <= VM.collectionLimit, let updates, applyListOps(slot, updates),
           let applied = value(of: slot)?.asList, applied.count == count {
            return (applied, true)
        }
        let rows = fallback()
        set(slot, .list(rows))
        return (rows, false)""",
"""        let timing = historyTiming && slot == "rows"
        let start = timing ? historyNow() : 0
        if count <= VM.collectionLimit, let updates, applyListOps(slot, updates) {
            let from = timing ? historyNow() : 0
            if let applied = value(of: slot)?.asList, applied.count == count {
                if timing {
                    let end = historyNow()
                    let replace: Int
                    if updates.count == 1, case .update = updates[0] { replace = 1 }
                    else { replace = 0 }
                    historyReport("delta", count, updates.count, replace, from - start, end - from)
                }
                return (applied, true)
            }
        }
        let rows = fallback()
        set(slot, .list(rows))
        if timing { historyReport("full", count, updates?.count ?? 0, 0, historyNow() - start, 0) }
        return (rows, false)""")])
change("packages/ChatUI/Sources/ChatUI/ChatHistoryListPublication.swift", [
    ("import Foundation\n",helpers+"\n"),
    ("        defer { delivery.publishingDrawnRows = false }",
"""        let startClock = historyTiming ? historyNow() : 0
        defer {
            delivery.publishingDrawnRows = false
            if historyTiming { historyReport("drain", 0, 0, 0, historyNow() - startClock, 0) }
        }"""),
    ('        page.publishList("rows", updates: updates, count: expectedCount, fallback: fallback).rows',
'''        let startClock = historyTiming ? historyNow() : 0
        let result = page.publishList("rows", updates: updates, count: expectedCount, fallback: fallback)
        if historyTiming { historyReport(result.incremental ? "publish" : "replace", expectedCount, updates?.count ?? 0, 0, historyNow() - startClock, 0) }
        return result.rows''')])
