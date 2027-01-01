#!/usr/bin/env python3
"""Check all four raw exports, the on-screen ink and the decoded JPEG payloads."""
import collections
import json
import shutil
import subprocess
import sys
from pathlib import Path
from PIL import Image, ImageChops
from ExportFixture import LINKS

SIDES = ("before", "after")
NAMES = [f"{i}-app" for i in range(len(LINKS))]


def load(folder):
    assert (folder / "links.txt").read_text().splitlines() == LINKS, folder
    files = {}
    for path in sorted(folder.glob("*.raw")):
        name, size, stride, _ = path.name.rsplit(".", 3)
        w, h = map(int, size.split("x"))
        assert name not in files and int(stride) >= w * 4 and path.stat().st_size >= h * int(stride)
        files[name] = Image.frombytes("RGBA", (w, h), path.read_bytes(), "raw", "BGRA", int(stride)).convert("RGB")
    assert sorted(files) == NAMES, (folder, list(files))
    return files


def decoded(path):
    p = subprocess.run(["zbarimg", "--quiet", "--raw", "-Sdisable", "-Sqrcode.enable", str(path)], capture_output=True, text=True)
    return dict(result=p.stdout.splitlines(), status=p.returncode, error=p.stderr[-240:] if p.returncode else "")


def ink(image, x, y, radius):
    code = image.crop((x - radius, y - radius, x + radius, y + radius))
    colors = collections.Counter(c for c in code.getdata() if min(c) < 190)
    assert colors, "no dark pixels in code"
    value, pixels = colors.most_common(1)[0]
    return dict(rgb="#%02x%02x%02x" % value, count=pixels)


def patch(image, item):
    if item == 3:
        return image.width // 2, image.height // 2 - 30, 100
    return image.width // 2, image.height // 2, 266


def center(image, x, y, radius):
    d = round(radius * 0.12)
    pixels = image.crop((x - d, y - d, x + d, y + d)).getdata()
    return dict(white=sum(min(c) > 220 for c in pixels), dark=sum(min(c) < 180 for c in pixels), total=len(pixels))


def check_one(folder, name, image, out, item, expected_ink, replay):
    link = LINKS[item]
    dimensions = image.size in ([(400, 740), (400, 760)] if item == 3 else [(1080, 1920)])
    if replay:
        image.save(out, quality=92)
    else:
        shutil.copyfile(folder / (name + ".jpg"), out)
    with Image.open(out) as jpeg:
        assert jpeg.format == "JPEG" and jpeg.size == image.size
        frames = getattr(jpeg, "n_frames", 1)
    reader = decoded(out)
    x, y, radius = patch(image, item)
    color = ink(image, x, y, radius)
    logo = center(image, x, y, radius)
    preview = Image.open(folder / f"live-{item}.png").convert("RGB")
    live = ink(preview, preview.width // 2, preview.height // 2 - 30, 100)
    actual = color["rgb"]
    r, g, b = bytes.fromhex(actual[1:])
    strong = [actual == "#050506", b > max(r, g), r > max(g, b), g > max(r, b)][item]
    good_ink = actual == expected_ink == live["rgb"] and strong
    enough = color["count"] > radius * radius * 0.4 and live["count"] > 4000
    has_plane = logo["white"] > logo["total"] * 0.02 and logo["dark"] > logo["total"] * 0.25
    correct = reader["status"] == 0 and reader["result"] == [link]
    return dict(size=image.size, frames=frames, bytes=out.stat().st_size, jpeg="Pillow 92" if replay else "Platform.current 0.92",
                reader=reader, read=correct, raw=color, preview=live, requiredInk=expected_ink, inkMatched=good_ink and enough,
                center=logo, centerHasWhiteOnInk=has_plane, passed=dimensions and frames == 1 and correct and good_ink and enough and has_plane)


def main(args):
    root, out = map(Path, args[:2])
    replay = len(args) == 3
    assert len(args) in (2, 3)
    palette = ["#050506"]
    if replay:
        palette += [row.split()[1] for row in Path(args[2]).read_text().splitlines()]
        assert len(set(palette)) == 4
    out.mkdir(parents=True, exist_ok=True)
    sides = {side: load(root / side) for side in SIDES}
    rows = []
    for i, name in enumerate(NAMES):
        before, after = [sides[s][name] for s in SIDES]
        row = dict(name=name, expectedLink=LINKS[i])
        if before.size == after.size:
            r, g, b = ImageChops.difference(before, after).split()
            delta = ImageChops.lighter(ImageChops.lighter(r, g), b)
            row.update(largest=delta.getextrema()[1], changed=sum(delta.histogram()[1:]))
        for side in SIDES:
            expected = palette[i] if replay else (root / side / (name + ".ink")).read_text().strip()
            row[side] = check_one(root / side, name, sides[side][name], out / f"{name}-{side}.jpg", i, expected, replay)
        row["passed"] = row.get("changed") == 0 and all(row[s]["passed"] for s in SIDES)
        rows.append(row)
        print(json.dumps(row), flush=True)
    (out / "result.json").write_text(json.dumps(rows, indent=2))
    valid = all(row["passed"] for row in rows)
    print("Matching RGB pixels", sum(r.get("changed") == 0 for r in rows), "of", len(rows))
    for side in SIDES:
        observed = [r[side]["raw"]["rgb"] for r in rows]
        print(side, "decoded as expected", sum(r[side]["read"] for r in rows), "of", len(rows), "inks", observed)
        valid &= len(set(observed)) == 4 and observed[0] == "#050506"
    return 0 if valid else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
