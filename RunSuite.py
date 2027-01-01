#!/usr/bin/python3
"""Replay the three measured scenarios against one unmodified sample binary."""
import json, os, sys, tempfile, hashlib
from pathlib import Path
import Session as h
import Wallpaper, Photo, Boundary


def main():
    os.umask(0o077)
    h.offline()
    source,binary,dest=(Path(p).resolve() for p in sys.argv[1:4])
    launcher=h.load_tools(source)
    dest.mkdir(parents=True)
    failed=[]
    summary={}
    helper=binary.with_name("ImageDecodeService")
    h.check(helper.is_file() and not helper.is_symlink() and os.access(helper,os.X_OK),"No release ImageDecodeService")
    with helper.open("rb") as f: identity=hashlib.file_digest(f,"sha256").hexdigest()
    groups=[("gradient",Wallpaper,("day","night")),("photo",Photo,("day","night","large")),
            ("limits",Boundary,tuple(Boundary.CASES))]
    with tempfile.TemporaryDirectory(prefix="wallpaper-replay-") as root:
        seed=Path(root)/"input"
        launcher.fixtures.prepare(seed,launcher.fixtures.history(6,only=("text",)))
        for family,module,variants in groups:
            h.SCRIPT=Path(module.__file__).resolve()
            (dest/family).mkdir()
            for variant in variants:
                tag=family+"/"+variant
                print("START",tag,flush=True)
                home=Path(root)/(family+"-"+variant)
                home.mkdir(mode=0o700)
                spec=dict(night=variant=="night",source=str(source),app=str(binary),seed=str(seed),
                          out=str(dest/tag),set=variant,extended=True)
                try:
                    result=h.run_one(home,spec)
                    seen=result.get("decoder",[])
                    print("Decoder observed",tag,identity,seen,flush=True)
                    result["decoderSHA256"]=identity if seen else None
                    if family!="gradient" and not any(k.endswith(("-sharp","-result","-saved","-preview")) for k in seen):
                        failed.append((tag,"No running ImageDecodeService alongside preview"))
                    summary[tag]={k:v for k,v in result.items() if k not in ("screens","actions")}
                    if result["errors"] or (family!="gradient" and not result.get("verified")):
                        failed.append((tag,result["errors"]))
                except Exception as error:
                    failed.append((tag,str(error)[:250]))
                (dest/"summary.json").write_text(json.dumps(summary,indent=2))
    if "gradient/day" in summary and "gradient/night" in summary:
        if summary["gradient/day"].get("meanLuma",0)-summary["gradient/night"].get("meanLuma",0)<30:
            failed.append(("themes","Day and night are not visually distinct in Settings"))
    h.check(not failed,f"Review {failed}")


if __name__=="__main__": main()
