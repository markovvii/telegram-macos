#!/usr/bin/env python3
"""Compares the exported pictures of both sides and reads every code in them, as a phone would, from the JPEG of the app's quality.

Use: Compare.py <folder with before/ and after/> <folder for the JPEG files and result.json>. ffprobe, where it is installed, gives the size, the length and the number of frames."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageChops


def load(folder):
    files = {}
    for path in sorted(folder.rglob("*.raw")):
        name, size, stride, _ = path.name.rsplit(".", 3)
        width, height = map(int, size.split("x"))
        files[name] = Image.frombytes("RGBA", (width, height), path.read_bytes(), "raw", "BGRA", int(stride)).convert("RGB")
    return files


def decode(image, path):
    image.save(path, quality=92)
    found = subprocess.run(["zbarimg", "--quiet", "--raw", "-Sdisable", "-Sqrcode.enable", str(path)], capture_output=True, text=True).stdout
    return found.strip().splitlines()


def film(path):
    if not shutil.which("ffprobe"):
        return None
    shown = subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-show_entries", "stream=codec_name,width,height,nb_read_frames,duration", "-of", "json", str(path)], capture_output=True, text=True).stdout
    return json.loads(shown)["streams"][0]


root, out = Path(sys.argv[1]), Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
sides = {side: load(root / side) for side in ("before", "after")}
links = next((root / "after").rglob("links.txt")).read_text().splitlines()
assert sides["before"].keys() == sides["after"].keys() and sides["after"], {k: len(v) for k, v in sides.items()}
bad, rows = 0, []
for name in sides["after"]:
    before, after = (sides[side][name] for side in ("before", "after"))
    link = links[int(name.split("-")[0])]
    row = dict(name=name, before=before.size, after=after.size)
    if before.size == after.size:
        channels = [ImageChops.difference(before, after).getchannel(i) for i in range(3)]
        row["largest"] = max(c.getextrema()[1] for c in channels)
        row["changed"] = sum(ImageChops.lighter(ImageChops.lighter(*channels[:2]), channels[2]).histogram()[1:])
    for side, image in (("before", before), ("after", after)):
        row["read " + side] = decode(image, out / f"{name}-{side}.jpg") == [link]
        row["film " + side] = film(out / f"{name}-{side}.jpg")
    row["bytes"] = [(out / f"{name}-{side}.jpg").stat().st_size for side in ("before", "after")]
    bad |= before.size != after.size or row.get("largest") != 0 or not row["read after"]
    rows.append(row)
    print(json.dumps(row))
(out / "result.json").write_text(json.dumps(rows, indent=1))
print(len(rows), "pictures;", sum(r.get("largest") == 0 for r in rows), "equal to the pixel;", sum(r["read before"] for r in rows), "read before;", sum(r["read after"] for r in rows), "read after")
sys.exit(bool(bad))
