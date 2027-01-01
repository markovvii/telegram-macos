from pathlib import Path
import os, sys, json, shutil, subprocess as sp
import native as n

ROOT, APP, LOG = n.p.ROOT, n.p.APP, n.p.LOG
sys.path.insert(0,str(APP / "packages/TelegramHost"))
import build
assert os.environ["KIND"] == "pages"
n.source()
assert n.digest(n.BRIDGE) == json.loads((LOG/"proofs.json").read_text())["bridge"]
helpers = ROOT/"helpers"
helpers.mkdir(exist_ok=True)
proof = dict(source=os.environ["SOURCE"],inputs=n.INPUTS)
env = dict(os.environ,CARGO_BUILD_JOBS="4")
def compile_helper(package, name):
    ready = ROOT / "helper-work" / name
    ready.parent.mkdir(exist_ok=True)
    build.build_helper(package,name,ready,4)
    shutil.copyfile(ready/name,helpers/name)
    proof[name] = n.digest(helpers/name)
    print("Verified",name,proof[name],flush=True)

sp.run(["bash","core-xprojects/loom-media/build.sh"],cwd=APP,env=env,check=True)
compile_helper("DocumentXPC","DocumentFastService")
compile_helper("ImageDecodeXPC","ImageDecodeService")
(helpers / "proof.json").write_text(json.dumps(proof,indent=2))
n.source()
