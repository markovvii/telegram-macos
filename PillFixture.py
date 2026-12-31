#!/usr/bin/env python3
"""Sample-only input for the pill comparison: the same two lines go into both builds."""
import sys
from pathlib import Path
FILE = Path("packages/QrStudioUI/Sources/QrStudioUI/Loom/qr.studio.loom")
EDITS = [
    ("state price = nil from account.nonContactFee(ownCard)\n", "state price = 50\n"),
    ("    let result = await account.exportMessageLink(timer, revoke)\n",
     '    let result = ["token": "sample" + str(generation), "url": "https://t.me/telegram", "expires": timer ? app.now() + 60 : nil, "remaining": timer ? 60 : nil]\n'),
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
