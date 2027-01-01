"""Make small pictures of a live walk: single shots as WebP, filmed frames as contact sheets."""
import re, sys
from collections import defaultdict
from pathlib import Path
from PIL import Image, ImageDraw
source, dest = Path(sys.argv[1]), Path(sys.argv[2])
for folder in [p for p in source.rglob("*") if p.is_dir()] + [source]:
    films = defaultdict(list)
    out = dest / folder.relative_to(source)
    for file in sorted(folder.iterdir()):
        if file.is_dir():
            continue
        out.mkdir(parents=True, exist_ok=True)
        if file.suffix != ".png":
            (out / file.name).write_bytes(file.read_bytes())
            continue
        match = re.fullmatch(r"(.+)-(\d{5})", file.stem)
        if match:
            films[match[1]].append((int(match[2]), file))
        else:
            Image.open(file).convert("RGB").save(out / (file.stem + ".webp"), quality=86)
    for name, frames in films.items():
        frames = frames[:24]
        first = Image.open(frames[0][1])
        scale = 400 / first.width
        w, h = 400, int(first.height * scale)
        rows = (len(frames) + 5) // 6
        sheet = Image.new("RGB", (6 * (w + 4), rows * (h + 16)), "magenta")
        draw = ImageDraw.Draw(sheet)
        for i, (at, file) in enumerate(frames):
            x, y = (i % 6) * (w + 4), (i // 6) * (h + 16)
            sheet.paste(Image.open(file).convert("RGB").resize((w, h), Image.LANCZOS), (x, y + 14))
            draw.text((x + 2, y + 1), str(at), fill="white")
        sheet.save(out / f"film-{name}.webp", quality=80)
