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
    ("import Foundation\n",helpers+'\nprivate let clearLate = ProcessInfo.processInfo.environment["HISTORY_CLEAR_TIMING"] == "afterLayout"\n'),
    ('        var signals = Set<Int>()','''        var signals = Set<Int>()
        var queueAfterLayout = false
        var sentInsertCount = 0, sentMorphCount = 0, repeated = 0'''),
    ('                if signal.contains(.schedulesClear) { scheduleInsertClear() }','''                if insert != 0 { sentInsertCount += 1 }
                if morph { sentMorphCount += 1 }
                if previousSignals.contains(key) { repeated += 1 }
                if signal.contains(.schedulesClear) {
                    if clearLate { queueAfterLayout = true }
                    else { scheduleInsertClear() }
                }'''),
    ('        publish(batch, animated: publication.animated, list: list)','''        publish(batch, animated: publication.animated, list: list)
        if queueAfterLayout { scheduleInsertClear() }
        if historyTiming {
            historyReport(clearLate ? "lateBatch" : "earlyBatch", list.count, 1, 0, 0, 0)
            if sentInsertCount != 0 { historyReport("insertCount", list.count, sentInsertCount, 0, 0, 0) }
            if sentMorphCount != 0 { historyReport("morphCount", list.count, sentMorphCount, 0, 0, 0) }
            if !previousSignals.isEmpty { historyReport("signalsAtBatch", list.count, previousSignals.count, 0, 0, 0) }
            if repeated != 0 { historyReport("reusedSignals", list.count, repeated, 0, 0, 0) }
        }'''),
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
        return result.rows'''),
    ('private func updatePublishedRows(animated: Bool, _ apply:', 'private func updatePublishedRows(animated: Bool, clear: Bool = false, _ apply:'),
    ('updatePublishedRows(animated: false) {','updatePublishedRows(animated: false, clear: true) {'),
    ('        root.updateNow()', '''        let passes = historyTiming ? root.renderPasses : 0
        let scope = clear ? "clear" : "batch"
        if historyTiming { root.historyProbeKind = scope; root.isObservedHistory = true }
        let tick = historyTiming ? historyNow() : 0
        root.updateNow()
        if historyTiming {
            let duration = historyNow() - tick
            root.historyProbeKind = nil
            let count = root.renderPasses - passes
            historyReport(scope + (Thread.isMainThread ? "Now" : "Worker"), rows.count, count, 0, duration, 0)
        }''')])

change("packages/Loom/Sources/LoomUI/Portable/PortableLoomView.swift", [
    ("import Foundation\n",helpers+"\n"),
    ("    public private(set) var renderPasses = 0", "    public private(set) var renderPasses = 0\n    public var historyProbeKind: String?\n    public var isObservedHistory = false"),
    ("    public func updateNow() {", """    public func updateNow() {
        let clockName = historyProbeKind ?? (isObservedHistory ? "external" : nil)
        let clockStart = clockName == nil ? 0 : historyNow()"""),
    ("        _ = surface.session.layout(in: frame.size)\n        let flushed = surface.session.lastUpdate, motion = surface.session.askedMotion",
     """        let clockLayout = clockName == nil ? 0 : historyNow()
        _ = surface.session.layout(in: frame.size)
        let clockDone = clockName == nil ? 0 : historyNow()
        let flushed = surface.session.lastUpdate, motion = surface.session.askedMotion"""),
    ("        settleLayout()\n        heldRows.finishUpdate()",
     """        let clockSettle = clockName == nil ? 0 : historyNow()
        settleLayout()
        let clockSettled = clockName == nil ? 0 : historyNow()
        heldRows.finishUpdate()"""),
    ("        let laidOut = LoomHostClock.now\n        metrics.lastFlush", """        let clockAfter = clockName == nil ? 0 : historyNow()
        let laidOut = LoomHostClock.now
        metrics.lastFlush"""),
    ("        mountMedia()\n        applyInteractionHidden()\n        syncKeyframeMirrors()\n        metrics.lastRender",
     """        let clockMount = clockName == nil ? 0 : historyNow()
        mountMedia()
        let clockMedia = clockName == nil ? 0 : historyNow()
        applyInteractionHidden()
        syncKeyframeMirrors()
        metrics.lastRender"""),
    ("        renderPasses += 1\n        LoomHostMotion.requestFrame(in: window)", """        renderPasses += 1
        let clockCallback = clockName == nil ? 0 : historyNow()
        if isObservedHistory { historyReport("pass", renderPasses, 1, 0, 0, 0) }
        defer {
            if let key = clockName {
                let clockEnd = historyNow()
                historyReport(key + "Prepare", 0, 0, 0, clockLayout - clockStart, clockDone - clockLayout)
                historyReport(key + "Place", 0, 0, 0, clockSettle - clockDone, clockSettled - clockSettle)
                historyReport(key + "Scroll", 0, 0, 0, clockAfter - clockSettled, clockMount - clockAfter)
                historyReport(key + "Mount", 0, 0, 0, clockMedia - clockMount, clockCallback - clockMedia)
                historyReport(key + "Callbacks", 0, 0, 0, clockEnd - clockCallback, 0)
            }
        }
        LoomHostMotion.requestFrame(in: window)""")])
