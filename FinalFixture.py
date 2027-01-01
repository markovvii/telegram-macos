#!/usr/bin/env python3
"""Offline QR test input. Run in the disposable checkout only.
FinalFixture.py checkout                  - fresh app, shared profile input
FinalFixture.py checkout --replay colors  - page only, for the two saved binaries
"""
import json
import re
import sys
from pathlib import Path

CONTACT = "https://t.me/contact/QrStudio12abc34def56ghi78jkl90Mn"
LINKS = ["https://t.me/telegram", "https://t.me/durov", "https://t.me/TelegramTips", "https://t.me/BotFather"]
PROFILES = '''            if ProcessInfo.processInfo.environment["TG_QR_EXPORT"] != nil {
                self.profilePalettes = [
                    .profile(id: 951, center: 0x55a6ff, edge: 0x1c4fd8),
                    .profile(id: 952, center: 0xff9a62, edge: 0xd63a5e),
                    .profile(id: 953, center: 0x7ed957, edge: 0x12805c),
                ]
            }
'''
STEPS = r'''        private var exportCount = 0, exportStarted = false
        private func startExport() {
            guard !self.exportStarted, self.stagedStyle != nil, ProcessInfo.processInfo.environment["TG_QR_EXPORT"] != nil else { return }
            self.exportStarted = true
            NSLog("ExportFixture: shown")
            let links = @LINKS@
            for (i, action) in ["copyImage", "copyImage", "copyImage", "share"].enumerated() {
                DispatchQueue.main.asyncAfter(deadline: .now() + 6.0 + Double(i) * 6.0) { [weak self] in
                    self?.sendEvent?("sampleLinkPicked", [.string(links[i])])
                }
                DispatchQueue.main.asyncAfter(deadline: .now() + 9.0 + Double(i) * 6.0) { [weak self] in
                    NSLog("ExportFixture: \(action)")
                    self?.sendEvent?("sharePicked", [.string(action)])
                }
            }
        }

        private func keepExport(_ image: LoomPixelImage) {
            guard let folder = ProcessInfo.processInfo.environment["TG_QR_EXPORT"] else { return }
            let url = URL(fileURLWithPath: folder)
            let index = self.exportCount
            let name = "\(index)-app.\(image.width)x\(image.height).\(image.bytesPerRow).raw"
            let id = self.stagedStyle?.colorId ?? 0
            guard id == (index == 0 ? 0 : Int32(950 + index)),
                  let jpeg = Platform.current.jpegData(image, quality: 0.92) else {
                NSLog("ExportFixture: failed style or JPEG at \(index)")
                return
            }
            do {
                try Data(image.pixels).write(to: url.appendingPathComponent(name))
                try jpeg.write(to: url.appendingPathComponent("\(index)-app.jpg"))
                try self.activeInk.hex.write(to: url.appendingPathComponent("\(index)-app.ink"), atomically: true, encoding: .utf8)
                self.exportCount += 1
                NSLog("ExportFixture: kept \(name) profile=\(id) ink=\(self.activeInk.hex)")
            } catch { NSLog("ExportFixture: failed \(error)") }
        }

'''.replace("@LINKS@", json.dumps(LINKS))
EVENT = '''state sampleStep = 0

on sampleLinkPicked(link) {
    contactOnly = true
    contact = ["url": @LINK@, "expires": app.now() + 1800]
    editedArtwork = true
    artworkKind = "color"
    backdrop = nil
    profileColor = sampleStep == 0 ? nil : 950 + sampleStep
    sampleStep += 1
    applyArtwork(false)
    renderLink()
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


def replay_profiles(path):
    records = []
    for line in path.read_text().splitlines():
        ident, ink, *colors = line.split()
        assert int(ident) == 951 + len(records) and len(colors) == 9
        assert all(re.fullmatch(r"#[a-f0-9]{6}", color) for color in [ink] + colors)
        records.append(f'["id": {ident}, "colors": {json.dumps(colors)}, "ink": "{ink}"]')
    assert len(records) == 3
    return "[" + ", ".join(records) + "]"


def main(args):
    replay = len(args) == 3 and args[1] == "--replay"
    assert replay or len(args) == 1
    root = Path(args[0]) / "packages"
    old = root / "QrStudioUI/Sources/QrStudioUI"
    new = root / "SettingsUI/Sources/SettingsUI"
    moved = not (old / "Loom/qr.studio.loom").is_file()
    page = (new if moved else old) / "Loom/qr.studio.loom"
    edits = [("state contact = nil from account.contactLink(contactOnly, contactRevision)\n", "state contact = nil\n")]
    link = "link"
    if replay:
        # The saved Swift driver feeds the sample placeholder as the third link.
        # Use a distinct payload so the placeholder cannot pass any row.
        link = f'(link == placeholderContactLink ? "{CONTACT}" : link)'
        profiles = replay_profiles(Path(args[2]))
        edits.append(("data.profilePalettes ?? []", f"{profiles} + (data.profilePalettes ?? [])"))
    else:
        controller = (new / "QrStudio" if moved else old) / "QrStudioController.swift"
        publish = "        private func publish(animated: Bool) {\n"
        init = "            profilePalettes = ids.compactMap { id in\n                colors.profileColors[id].map { .profile(id: id, center: $0.main.rgb, edge: ($0.secondary ?? $0.main).rgb) }\n            }\n"
        hook = ((DELIVER, DELIVER + "            if let image { self.keepExport(image) }\n")
                if moved else (GIVEN, "                        self.keepExport(image)\n" + GIVEN))
        edit(controller, [(init, init + PROFILES), (publish, STEPS + publish + "            self.startExport()\n"), hook])
    anchor = "on openShareMenu() {\n"
    edits.append((anchor, EVENT.replace("@LINK@", link) + anchor))
    edit(page, edits)


if __name__ == "__main__":
    main(sys.argv[1:])
