#!/usr/bin/env python3
"""Sample-only input for the comparison of the exported picture: goes into the build before and the build after, works only with TG_QR_EXPORT set.

Use: ExportFixture.py <checkout>. It finds the screen in QrStudioUI or in SettingsUI and may follow PillFixture.py and StageFixture.py."""
import sys
from pathlib import Path

STEPS = '''        private var exportStep = 0, exportCount = 0, exportStarted = false
        private func startExport() {
            guard !self.exportStarted, self.stagedStyle != nil, ProcessInfo.processInfo.environment["TG_QR_EXPORT"] != nil else { return }
            self.exportStarted = true
            NSLog("ExportFixture: shown")
            let links = ["https://t.me/telegram", "https://t.me/telegram", "https://t.me/contact/aB3dE6gH9jK2mN5pQ8rS1tU4vW7xY0zC", "https://t.me/a"]
            for (i, action) in ["copyImage", "copyImage", "copyImage", "share"].enumerated() {
                DispatchQueue.main.asyncAfter(deadline: .now() + 6.0 + Double(i) * 6.0) { [weak self] in
                    self?.exportStep = i
                    self?.publish(animated: false)
                    self?.sendEvent?("sampleLinkPicked", [.string(links[i])])
                }
                DispatchQueue.main.asyncAfter(deadline: .now() + 9.0 + Double(i) * 6.0) { [weak self] in
                    NSLog("ExportFixture: \\(action)")
                    self?.sendEvent?("sharePicked", [.string(action)])
                }
            }
        }

        private func keepExport(_ image: LoomPixelImage) {
            guard let folder = ProcessInfo.processInfo.environment["TG_QR_EXPORT"] else { return }
            let name = "\\(self.exportCount)-app.\\(image.width)x\\(image.height).\\(image.bytesPerRow).raw"
            self.exportCount += 1
            do {
                try Data(image.pixels).write(to: URL(fileURLWithPath: folder).appendingPathComponent(name))
                NSLog("ExportFixture: kept \\(name)")
            } catch { NSLog("ExportFixture: failed \\(error)") }
        }

'''
PALETTE = '''            if self.exportStep > 0 {
                let pair: (UInt32, UInt32) = [(0x55a6ff, 0x1c4fd8), (0xff9a62, 0xd63a5e), (0x7ed957, 0x12805c)][self.exportStep - 1]
                return .profile(id: Int32(950 + self.exportStep), center: pair.0, edge: pair.1)
            }
'''
DELIVER = "        private func deliver(_ image: LoomPixelImage?, to target: LoomCardCommand.Destination, link: String, window: PlatformWindow?) {\n"
GIVEN = "                        onImage(self, image)\n"


def edit(path, edits):
    text = path.read_text()
    for old, new in edits:
        assert text.count(old) == 1, (path, old, text.count(old))
        text = text.replace(old, new)
    path.write_text(text)
    print("patched", path)


def main():
    root = Path(sys.argv[1]) / "packages"
    old, new = root / "QrStudioUI/Sources/QrStudioUI", root / "SettingsUI/Sources/SettingsUI"
    moved = not (old / "QrStudioController.swift").exists()
    palette = "        private var activePalette: QrStudioPalette {\n"
    publish = "        private func publish(animated: Bool) {\n"
    edit(new / "QrStudioUI/QrStudioController.swift" if moved else old / "QrStudioController.swift", [
        (palette, STEPS + palette + PALETTE),
        (publish, publish + "            self.startExport()\n"),
        (DELIVER, DELIVER + "            if let image { self.keepExport(image) }\n") if moved else (GIVEN, "                        self.keepExport(image)\n" + GIVEN),
    ])
    edit((new if moved else old) / "Loom/qr.studio.loom", [
        ('func baseLink() = address', 'func baseLink() = sampleLink != "" ? sampleLink : address'),
        ("on openShareMenu() {\n", 'state sampleLink = ""\n\non sampleLinkPicked(link) {\n    sampleLink = link\n    renderLink()\n}\n\non openShareMenu() {\n'),
    ])


main()
