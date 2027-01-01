#!/usr/bin/env python3
"""Sample-only input for the backdrop comparison: the same lines go into every build and work only with TG_QR_BACKDROP set."""
import sys
from pathlib import Path
FILE = Path("packages/QrStudioUI/Sources/QrStudioUI/QrStudioController.swift")
EDITS = [
    ("        private var isRevealed: Bool { stagedStyle?.ready == true }\n",
     "        private var isRevealed: Bool { stagedStyle?.ready == true || self.sampleStep > 0 }\n        private var sampleStep = 0, sampleStarted = false\n"),
    ("        private var activePalette: QrStudioPalette {\n",
     """        private func startSample() {
            guard !self.sampleStarted, self.stagedStyle != nil, ProcessInfo.processInfo.environment["TG_QR_BACKDROP"] != nil else { return }
            self.sampleStarted = true
            NSLog("StageFixture: shown \\(self.stagedStyle?.ready == true)")
            for (i, delay) in [7.0, 11.0, 11.35, 16.0].enumerated() {
                DispatchQueue.main.asyncAfter(deadline: .now() + delay) { [weak self] in
                    NSLog("StageFixture: step \\(i + 1)")
                    self?.sampleStep = i + 1
                    self?.publish(animated: i < 3)
                }
            }
        }

        private var activePalette: QrStudioPalette {
            if self.sampleStep > 0 {
                let colors: [(UInt32, UInt32)] = [(0x55a6ff, 0x1c4fd8), (0xff9a62, 0xd63a5e), (0x7ed957, 0x12805c), (0xc58bff, 0x6a2bd9)]
                let pair = colors[self.sampleStep - 1]
                return .profile(id: Int32(900 + self.sampleStep), center: pair.0, edge: pair.1)
            }
"""),
    ("        private func publish(animated: Bool) {\n", "        private func publish(animated: Bool) {\n            self.startSample()\n"),
]


def main():
    path = Path(sys.argv[1]) / FILE
    text = path.read_text()
    for old, new in EDITS:
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    path.write_text(text)
    print("patched", FILE)


main()
