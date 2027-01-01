#!/usr/bin/env python3
"""Turns the pictures one build exported into the same JPEG files as Compare.py, reads every code and prints their hashes."""
import hashlib
import json
import subprocess
import sys
from pathlib import Path

from PIL import Image

folder, out = Path(sys.argv[1]), Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
links, bad, count = (folder / "links.txt").read_text().splitlines(), False, 0
for path in sorted(folder.glob("*.raw")):
    name, size, stride, _ = path.name.rsplit(".", 3)
    width, height = map(int, size.split("x"))
    target = out / f"{name}-after.jpg"
    Image.frombytes("RGBA", (width, height), path.read_bytes(), "raw", "BGRA", int(stride)).convert("RGB").save(target, quality=92)
    found = subprocess.run(["zbarimg", "--quiet", "--raw", "-Sdisable", "-Sqrcode.enable", str(target)], capture_output=True, text=True).stdout.strip().splitlines()
    good = found == [links[int(name.split("-")[0])]]
    bad, count = bad or not good, count + 1
    print(json.dumps(dict(name=name, size=[width, height], read=good, sha256=hashlib.sha256(target.read_bytes()).hexdigest())))
print(count, "pictures")
sys.exit(bad or count != len(links))
