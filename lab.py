import json, subprocess, sys
from collections import defaultdict
from pathlib import Path
from PIL import Image, ImageChops, ImageDraw, ImageStat
app, out, dump = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
rows = defaultdict(list)
for line in dump.read_text().split("\n"):
    if line: k, t, *v = line.split(); rows[k, float(t)].append([float(x) for x in v])
S = 8
def reference(kind, t):
    size = (380 * S, 176 * S)
    base = Image.new("RGB", size, "#3a6ea5")
    def over(mask, alpha, add=False):
        nonlocal base
        m = mask.point(lambda v: int(v * alpha))
        if add: base = ImageChops.add(base, Image.merge("RGB", (m, m, m)))
        else: base = Image.composite(Image.new("RGB", size, "white"), base, m)
    if kind == "timer" and rows["cut", t]:
        cap = Image.new("L", size, 0); ImageDraw.Draw(cap).rounded_rectangle([90*S, 76*S, 290*S-1, 100*S-1], 12*S, fill=255)
        cut = Image.new("L", size, 0); ImageDraw.Draw(cut).polygon([((x+90)*S, (y+76)*S) for x, y in rows["cut", t]], fill=255)
        over(ImageChops.multiply(cap, cut), 0xd1 / 255)
    layers = defaultdict(lambda: Image.new("L", size, 0)); top = 0
    for x, y, r, a, h in rows[kind, t]:
        key = "halo" if h else max(0, min(4, int(a * 5)))
        if h: top = max(top, a)
        ImageDraw.Draw(layers[key]).ellipse([(x+90-r)*S, (y+76-r)*S, (x+90+r)*S, (y+76+r)*S], fill=255)
    halo = min(1, top * 2)
    if "halo" in layers: over(layers.pop("halo"), halo, True)
    for k, m in sorted(layers.items()): over(m, (k + .5) / 5)
    return base.resize((760, 352), Image.BOX), halo
folder = app / "packages/QrStudioUI/Sources/QrStudioUI/Loom"
cases = [("timer", t) for t in (0.2, 0.45, 5.0, 30.0)] + [("shatter", t) for t in (0.05, 0.3)]
refs = {c: reference(*c) for c in cases}
desk = sys.argv[4]
document = out / "burnlab.loom"
document.write_text((Path(__file__).with_name("lab.md")).read_text())
for i, (k, t) in enumerate(cases):
    refs[k, t][0].save(out / f"{k}-{t}-rust.png")
    shot = out / f"{k}-{t}-loom.png"
    mock = out / f"{k}-{t}.mock.json"
    mock.write_text(json.dumps({"state": {"kind": k, "now": t, "halo": refs[k, t][1]}, "width": 380, "height": 176}))
    r = subprocess.run(["xvfb-run", "-a", desk, str(document), "--mock", str(mock), "--size", "380x176", "--shot", str(shot)], capture_output=True, text=True)
    print(k, t, "halo", round(refs[k, t][1], 3), "exit", r.returncode, (r.stdout + r.stderr)[-900:])
    if shot.exists():
        a = Image.open(shot).convert("RGB"); b = refs[k, t][0]
        if a.size != b.size: print("size", a.size, b.size); a = a.resize(b.size)
        d = ImageChops.difference(a, b); print("mean", [round(v, 3) for v in ImageStat.Stat(d).mean], "over 40:", sum(d.convert("L").histogram()[40:]))
sys.exit(1 if any(not (out / f"{k}-{t}-loom.png").exists() for k, t in cases) else 0)
