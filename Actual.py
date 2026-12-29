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
TAG = "[chat-gesture]"
LIVE = SCREEN.with_name("LiveScroll.swift")
FILES = (MODEL, BRIDGE, HOST, SCREEN, LIVE)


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

    after(SCREEN, """        if answer.moved {
            rowsChanged?()
""", 'wheel.rust', 3)
    after(LIVE, """        guard step.axis == .vertical, e.kind == .scroll, followsLiveScroll else { return apply(step, to: e) }
""", r'\(fromPage ? "path.page" : "path.host")')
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
