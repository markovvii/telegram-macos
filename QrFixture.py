#!/usr/bin/env python3
"""Sample-only input for the QR comparison: the same edit goes into both builds.

With TG_QR_LINK set, the first shown code changes to that link after TG_QR_DELAY seconds.
"""
import sys
from pathlib import Path
FILE = Path("packages/QrStudioUI/Sources/QrStudioUI/QrStudioController.swift")
PUBLISH = "        private func publish(animated: Bool) {\n"
LINK = "            let codeLink = self.link.isEmpty && self.temporary ?"
STATE = "        private var sampleStart: TimeInterval?\n"
SAMPLE = '''            let sample = ProcessInfo.processInfo.environment
            if let other = sample["TG_QR_LINK"], !codeLink.isEmpty {
                let now = ProcessInfo.processInfo.systemUptime, delay = Double(sample["TG_QR_DELAY"] ?? "") ?? 6
                if let start = self.sampleStart {
                    if now - start >= delay { codeLink = other }
                } else {
                    self.sampleStart = now
                    NSLog("QrFixture: shown")
                    DispatchQueue.main.asyncAfter(deadline: .now() + delay + 0.01) { [weak self] in
                        NSLog("QrFixture: change")
                        self?.publish(animated: true)
                    }
                }
            }
'''
def main():
    path = Path(sys.argv[1]) / FILE
    text = path.read_text()
    assert text.count(PUBLISH) == 1 and text.count(LINK) == 1, "unexpected source"
    text = text.replace(PUBLISH, STATE + "\n" + PUBLISH)
    start = text.index(LINK)
    end = text.index("\n", start) + 1
    text = text[:start] + text[start:end].replace("let ", "var ", 1) + SAMPLE + text[end:]
    path.write_text(text)
    print("patched", FILE)
main()
