#!/usr/bin/env python3
"""Sample-only page: QR Studio shows its nine messages one after another. Use: ToastDoc.py <checkout>."""
import sys
from pathlib import Path
path = Path(sys.argv[1]) / "packages/QrStudioUI/Sources/QrStudioUI/Loom/qr.studio.loom"
text = path.read_text()
old = "on revealArtwork() {\n    revealed = true\n"
assert text.count(old) == 1
text = text.replace(old, '''state sampleTimer = nil

on sampleToast(i) {
    let kinds = ["premiumEmoji", "codeExpiresInMinute", "codeFree", "codePermanent", "codeReset", "feeRestored", "linkCopied", "imageCopied", "somethingWentWrong"]
    if i < 9 {
        emit("showToast", kinds[i])
        sampleTimer.cancel()
        sampleTimer = after(2) { emit("sampleToast", i + 1) }
    }
}

on revealArtwork() {
    if !revealed { emit("sampleToast", 0) }
    revealed = true
''')
path.write_text(text)
print("patched", path)
