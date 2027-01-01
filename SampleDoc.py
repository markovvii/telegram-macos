#!/usr/bin/env python3
"""Sample-only page for the finished build of the merged button and backdrop: a price of 50 stars, a sample link and waves for the sample colours.

Use: SampleDoc.py <checkout>. Runs after ExportFixture.py; the page is compiled and put into the build's resources, the program stays as it is."""
import sys
from pathlib import Path
EDITS = [
    ("state price = nil from account.nonContactFee(ownCard)\n", "state price = 50\n"),
    ("    let result = await account.exportMessageLink(timer, revoke)\n",
     '    let result = ["token": "sample" + str(generation), "url": "https://t.me/telegram", "expires": timer ? app.now() + 60 : nil, "remaining": timer ? 60 : nil]\n'),
    ("        let waves = next.animated && count(scenes) > 0\n", "        let waves = count(scenes) > 0\n"),
]
path = Path(sys.argv[1]) / "packages/QrStudioUI/Sources/QrStudioUI/Loom/qr.studio.loom"
text = path.read_text()
for old, new in EDITS:
    assert text.count(old) == 1, old
    text = text.replace(old, new)
path.write_text(text)
print("patched", path)
