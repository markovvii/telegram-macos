#!/usr/bin/env python3
"""Call in a disposable telegram-macos checkout with packages/Loom populated.

Use --check to verify all anchors before instrumenting either build. The probe
observes the original input, renderer, model and bridge without sending events.
"""
import argparse
from pathlib import Path


MODEL = Path("packages/ChatCore/Sources/ChatCore/ChatLoomHistoryModel.swift")
BRIDGE = MODEL.with_name("ChatHistoryPositionBridge.swift")
HOST = Path("packages/ChatUI/Sources/ChatUI/ChatLoomHistoryListHost.swift")
LOOM = Path("packages/Loom")
SCREEN = LOOM / "Sources/LoomUI/Renderer/Screen.swift"
TREE = SCREEN.with_name("ElementTree.swift")
EVENTS = LOOM / "Sources/LoomCore/DocumentEvents.swift"
WINDOW = LOOM / "Devkit/desktop/Sources/LoomDesktop/Window.swift"
TAG = "[chat-gesture]"
FILES = (MODEL, BRIDGE, HOST, SCREEN, TREE, EVENTS, WINDOW)


def marker(text, level):
    line = f'try? FileHandle.standardError.write(contentsOf: Data("{TAG} {text}\\n".utf8))'
    return "    " * level + line + "\n"


def instrument(originals):
    files = originals.copy()
    for path in FILES:
        if TAG in files[path] or "TG_CHAT_GESTURE" in files[path] or "import Foundation\n" not in files[path]:
            raise SystemExit(f"Already traced or incompatible source in {path}")

    def replace(path, anchor, new):
        if files[path].count(anchor) != 1:
            raise SystemExit(f"Expected a single {anchor.splitlines()[0].strip()} in {path}")
        files[path] = files[path].replace(anchor, new, 1)

    def after(path, old, text, indent=2):
        replace(path, old, old + marker(text, indent))

    after(HOST, """        viewport.addLiveScrollObserver { [weak self] _, started in
            self?.model.surfaceLiveScroll(started: started)
        }
""", "attached")
    # Log before the model suppresses duplicates. The bridge markers below
    # additionally prove which transitions actually made it past its guard.
    after(MODEL, """    public func surfaceLiveScroll(started: Bool) {
        let bridge = positionBridge
""", r'\(liveScrolling == started ? "model.duplicate" : (started ? "model.begin" : "model.end"))')
    after(MODEL, """        guard reported != clipY else { return }
        clipY = reported
""", r'\(liveScrolling ? "model.live" : "model.idle")')
    after(BRIDGE, """    func inputBegan(_ kind: UserInputKind) {
        tracking = kind
""", r'\(kind == .trackpad ? "track.begin" : "other.begin")')
    after(BRIDGE, """    func inputEnded(_ kind: UserInputKind) {
        guard tracking != nil else { return }
        tracking = nil
""", r'\(kind == .trackpad ? "track.end" : "other.end")')
    after(BRIDGE, """    public func didScroll(leavingGlide: Bool) {
        guard !isApplying else { return }
""", r'\(tracking == .trackpad ? "track.live" : "track.idle")')

    changed = """        guard loom_scroll_event(2, e.kind == .scroll, true, documentLiveScroll === e, offset, documentLiveScrollOffset) == 2 else { return }
        documentLiveScrollOffset = offset
"""
    replace(EVENTS, changed, changed + '        if e.style.id == "history" {\n'
            + marker("history.changed", 3) + "        }\n")
    # A consumed event alone is insufficient. Verify the same vertical list
    # moved in Rust, in the requested direction, at the shown position.
    owner = """            if let element = glideTarget?.element, element.kind == .scroll { Self.touchedScroll = element }
"""
    replace(SCREEN, owner, """            if let target = glideTarget, target.element.kind == .scroll {
                let element = target.element
                Self.touchedScroll = element
                if dy != 0, glideOwner?.kind == .page, element.style.id == "history" {
                    let moved = hostedPage?.scrolls.contains { current in
                        guard current.node == element.node, current.offset.y == target.offset else { return false }
                        return before?.contains { old in
                            old.node == current.node && old.instance == current.instance &&
                                (dy > 0 ? old.offset.y > current.offset.y : old.offset.y < current.offset.y)
                        } == true
                    } == true
""" + marker(r'\(moved ? (dy > 0 ? "page.up" : "page.down") : "page.still")', 5)
            + "                }\n            }\n")
    fallback = """        glideOwner = GlideOwner(of: moved, in: elements, field: editor?.id == moved ? editor?.field : nil)
"""
    replace(SCREEN, fallback, fallback + """        if precise, dy != 0, glideOwner?.kind == .scroll, glideOwner?.element?.style.id == "history" {
""" + marker("history.swift", 3) + "        }\n")

    # Mark boundaries in the existing capture driver. It draws after each
    # command. The first wait after a 500 ms pause sees the settled frame.
    pulse = "    case let .scroll(x, y, dx, dy): loom_host_send_scroll(Float(x), Float(y), Float(dx), Float(dy))\n"
    replace(WINDOW, pulse, "    case let .scroll(x, y, dx, dy):\n"
            + marker(r'\(dy > 0 ? "send.up" : "send.down")', 2)
            + "        loom_host_send_scroll(Float(x), Float(y), Float(dx), Float(dy))\n")
    wait = "    case let .wait(seconds):\n        Desktop.wait(seconds, at: index)\n"
    replace(WINDOW, wait, """    case let .wait(seconds):
        if seconds == 0.5 {
""" + marker("pause", 3) + "        } else if seconds == 0.0625 {\n"
            + marker("settled", 3) + "        }\n        Desktop.wait(seconds, at: index)\n")

    # --tree normally flattens pages without their origins. Preserve only
    # visible history geometry and project the local frame into window points.
    tree = "        try JSONSerialization.data(withJSONObject: ([self] + hosted).flatMap { $0.elementInspector().inspectionOfEverything() }, options: [.prettyPrinted, .sortedKeys])\n"
    replace(TREE, tree, """        if ProcessInfo.processInfo.environment["TG_CHAT_GESTURE"] == "1" {
            var matches: [[String: Any]] = []
            let query = ElementInspectionQuery(limit: 1, details: true, element: "history")
            for screen in [self] + hosted {
                for row in screen.elementInspector().inspectionTree(query) {
                    guard row["id"] as? String == "history", row["kind"] as? String == "scroll",
                          row["visible"] as? Bool == true, let f = row["frame"] as? [Int], f.count == 4 else { continue }
                    let local = CGRect(x: CGFloat(f[0]), y: CGFloat(f[1]), width: CGFloat(f[2]), height: CGFloat(f[3]))
                    let r = screen.placement.bounds(local)
                    matches.append(["frame": [r.minX, r.minY, r.width, r.height], "rust": screen.drawsRustPage])
                }
            }
            return try JSONSerialization.data(withJSONObject: ["history": matches])
        }
""" + tree.replace("        try ", "        return try "))
    return files


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    sources = {}
    for path in FILES:
        if not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(Path.cwd()):
            raise SystemExit(f"Expected a disposable local file at {path}")
        sources[path] = path.read_bytes().decode("utf-8")
    files = instrument(sources)
    if not args.check:
        for path, text in files.items():
            path.write_bytes(text.encode("utf-8"))
    print("Chat gesture instrumentation", "checked" if args.check else "applied", len(files), "files")


if __name__ == "__main__":
    main()
