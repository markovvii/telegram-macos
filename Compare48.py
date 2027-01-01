#!/usr/bin/env python3
"""Check all 48 names, dimensions, one frame per picture, QR payloads and BGRA rows on both sides."""
from pathlib import Path
import hashlib, json, subprocess as sp, sys
from PIL import Image, ImageChops

LINKS = ["https://t.me/telegram", "https://t.me/contact/aB3dE6gH9jK2mN5pQ8rS1tU4vW7xY0zC", "https://t.me/a", "https://t.me/" + "longname"*12]
SIZES = {"save": (1080,1920), "share1": (400,740), "share2": (800,1480)}
NAMES = {f"{index}-{look}-{name}-{middle}": (size, link)
         for index, link in enumerate(LINKS)
         for look in ("blue","red","gift","emoji")
         for name, size in SIZES.items() if not index or name == "save"
         for middle in ("plain","picture")}


def discover(folder):
    assert (folder / "links.txt").read_text().splitlines() == LINKS, folder
    found = {}
    for file in folder.glob("*.raw"):
        name, size, stride, _ = file.name.rsplit(".",3)
        w,h = map(int,size.split("x"))
        assert name not in found and (w,h) == NAMES[name][0], name
        assert int(stride) >= w*4 and file.stat().st_size == int(stride)*h, file
        found[name] = file, int(stride)
    assert set(found) == set(NAMES) and len(found) == 48
    return found


def decoded(jpeg):
    command = ["zbarimg","--quiet","--raw","-Sdisable","-Sqrcode.enable",str(jpeg)]
    job = sp.run(command, capture_output=True, text=True, timeout=30)
    return job.returncode,job.stdout.splitlines()


def check(source, dest):
    dest.mkdir(parents=True, exist_ok=True)
    inputs = {side: discover(source / side) for side in ("before","after")}
    times = {side:json.loads((source/side/"elapsed.json").read_text()) for side in inputs}
    assert all(set(entries)==set(NAMES) and min(entries.values())>=0 for entries in times.values())
    rows = []
    observed = {}
    for name,(size, link) in sorted(NAMES.items()):
        row = dict(name=name, size=size, link=link)
        images = {}
        for side, files in inputs.items():
            path, stride = files[name]
            image = Image.frombytes("RGBA",size,path.read_bytes(),"raw","BGRA",stride)
            images[side] = image
            jpeg = dest / f"{name}-{side}.jpg"
            image.convert("RGB").save(jpeg,quality=92)
            with Image.open(jpeg) as sample:
                assert sample.format == "JPEG" and sample.size == size
                frames = getattr(sample, "n_frames",1)
            status,payload = decoded(jpeg)
            digest = hashlib.sha256(image.tobytes()).hexdigest()
            row[side] = dict(debugRenderSeconds=times[side][name], digest=digest, read=status == 0 and payload == [link], payload=payload,
                             frames=frames, bytes=jpeg.stat().st_size)
            observed.setdefault((side,name.split("-")[0], name.split("-")[2]),set()).add(digest)
        red,green,blue,alpha = ImageChops.difference(images["before"],images["after"]).split()
        delta = ImageChops.lighter(ImageChops.lighter(red,green),blue)
        row.update(changed=sum(delta.histogram()[1:]), maximum=delta.getextrema()[1],
                   alphaChanged=sum(alpha.histogram()[1:]))
        row["passed"] = row["changed"] == row["alphaChanged"] == 0 and all(row[s]["read"] and row[s]["frames"]==1 for s in inputs)
        rows.append(row)
        print(name,row["passed"],row["changed"],row["alphaChanged"],row["before"]["read"],row["after"]["read"],flush=True)
    report = dict(encoder="Pillow 92", rows=rows, distinct={" ".join(k):len(v) for k,v in observed.items()})
    (dest/"result.json").write_text(json.dumps(report,indent=2))
    print("Pairs",len(rows),"equal",sum(not row["changed"] for row in rows),"both read",sum(row["before"]["read"] and row["after"]["read"] for row in rows))
    assert all(row["passed"] for row in rows), "The two renders must match and both JPEGs must contain the expected payload"
    assert all(n == 8 for n in report["distinct"].values()), report["distinct"]


if __name__ == "__main__":
    check(*map(Path,sys.argv[1:]))
