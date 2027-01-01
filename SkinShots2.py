#!/usr/bin/env python3
"""Use the project's own Linux skin profiles, Loom validation, screenshot and tree checks for one document."""
import hashlib, json, os, runpy, shutil, sys, tempfile
from pathlib import Path

SKINS = ("builtin","desktop-base","tdesktop")
COMMON = {"default","closed","colors","colorsDark","gifts","light","noGifts","plain","refused","toast"}


def names(side):
    return COMMON | ({"coded"} if side=="after" else set())


def source(side):
    package = "QrStudioUI" if side=="before" else "SettingsUI"
    return Path("packages")/package/"Sources"/package/"Loom/qr.studio.loom"


def expected(side):
    return {f"{skin}/qr.studio/qr.studio-{name}{suffix}.png"
            for skin in SKINS for name in names(side) for suffix in ("","-dark")}


def collect(side, out):
    assert side in ("before","after")
    out = out.resolve()
    out.mkdir(parents=True,exist_ok=True)
    file = source(side).resolve()
    tools = runpy.run_path("tools/skins/verify")
    assert set(tools["mock_scenarios"](file)) == names(side)
    assert tools["use_desktop_runner"]()
    runner = tools["desktop_runner_path"]()
    assert runner and runner.is_file()
    os.environ["LOOM_DESKTOP_BIN"] = str(runner)
    code, output = tools["run"](tools["packer"]["loom_command"]("--print-bin-path"), tools["environment"]("builtin",""),stderr=None)
    compiler = shutil.which(output.strip())
    assert code == 0 and compiler, output[-1500:]
    os.environ["LOOM_BIN"] = compiler
    results = dict(revision=os.environ["SOURCE"],side=side,renderer=hashlib.sha256(runner.read_bytes()).hexdigest(),
                   conditions={},pictures={},errors=[],layout={})
    selected=list(SKINS)
    if side=="before":
        # Reuse only the completed builtin profile from the earlier run, checked file by file.
        prior=Path(os.environ["GITHUB_WORKSPACE"])/"saved"
        files=sorted((f.relative_to(prior).as_posix(),hashlib.sha256(f.read_bytes()).hexdigest()) for f in prior.rglob("*") if f.is_file())
        assert hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest()=="fccb264eee17af90a6a037634e497399aa0346f08da5b7f1be5b357fbad9b28a"
        previous=json.loads((prior/"report.json").read_text())
        assert previous["revision"]=="d15d278b167475923ecc80e9efc59701ad5323a5" and not previous["conditions"]["builtin"]["errors"]
        assert set(previous["pictures"])=={k for k in expected(side) if k.startswith("builtin/")}
        shutil.copytree(prior/"builtin",out/"builtin")
        selected.remove("builtin")
        results["conditions"]["builtin"]=previous["conditions"]["builtin"]
        results["reuse"]=dict(skin="builtin",run=53143237246,revision=previous["revision"],renderer=previous["renderer"])
        results["pictures"].update(previous["pictures"])
        results["layout"].update(previous["layout"])
    # The packer explicitly forbids building the compiler. Warm the CLI without LOOM_BIN,
    # then prepare all profiles before the first validate call can change the compiler key.
    warm=tools["environment"]("builtin","")
    warm.pop("LOOM_BIN",None)
    warm.pop("LOOM_CLI_NO_BUILD",None)
    status,output=tools["run"](tools["packer"]["loom_command"]("check",str(file)),warm)
    assert not status,output[-1200:]
    with tempfile.TemporaryDirectory() as work:
        profiles_by_skin={}
        for skin in selected:
            print("Preparing",side,skin,flush=True)
            errors,report,profiles=tools["prepare"](skin,[file],work)
            results["conditions"][skin]=dict(errors=errors,chain=report.get("chain",[]))
            results["errors"].extend(errors)
            if profiles is None:
                # Preserve screenshots for diagnosis even if a separate packaging gate failed.
                print(errors,flush=True)
                if skin=="builtin":
                    profiles={}
                else:
                    other,_,profiles=tools["export_profiles"](skin,[file],work+"-diagnostic",report)
                    results["errors"].extend(other)
            if profiles is not None:
                profiles_by_skin[skin]=profiles
        for skin,profiles in profiles_by_skin.items():
            folder = out/skin/"qr.studio"
            folder.mkdir(parents=True,exist_ok=True)
            errors = tools["run_desktop_shots"](runner,file,skin,profiles,folder)
            results["errors"].extend(errors)
            print("Images",side,skin,len(list(folder.glob("*.png"))),"errors",errors,flush=True)
            for path in sorted(folder.glob("*.png")):
                key = str(path.relative_to(out))
                results["pictures"][key] = hashlib.sha256(path.read_bytes()).hexdigest()
                tree = path.with_suffix(".png.json")
                layout = path.with_suffix(".png.layout")
                if not tools["readable_tree"](tree):
                    results["errors"].append("Missing or unreadable tree "+key)
                if layout.exists():
                    issues = json.loads(layout.read_text())
                    results["layout"][key] = issues
                else:
                    results["errors"].append("Missing validation "+key)
    missing = expected(side)-set(results["pictures"])
    extra = set(results["pictures"])-expected(side)
    results["errors"] += ["Missing "+v for v in sorted(missing)] + ["Unexpected "+v for v in sorted(extra)]
    (out/"report.json").write_text(json.dumps(results,indent=2))
    print("Recorded",len(results["pictures"]),"Expected",len(expected(side)),"Errors",len(results["errors"]))
    assert not results["errors"],results["errors"][:6]


def compare(source_dir, out):
    from PIL import Image, ImageChops
    out.mkdir(parents=True,exist_ok=True)
    reports = {s:json.loads((source_dir/s/"report.json").read_text()) for s in ("before","after")}
    common = expected("before")
    rows, errors, new, fixed = [],[],[],[]
    assert len(common)==60 and len(expected("after"))==66
    for side,report in reports.items():
        assert report["side"]==side and report["revision"]==os.environ[side.upper()]
        assert set(report["pictures"])==expected(side)
        errors.extend(report["errors"])
        for name,digest in report["pictures"].items():
            file = source_dir/side/name
            assert hashlib.sha256(file.read_bytes()).hexdigest()==digest
    for name in sorted(common):
        files = [source_dir/side/name for side in reports]
        before,after = [Image.open(file).convert("RGBA") for file in files]
        row = dict(name=name,before=before.size,after=after.size)
        if before.size == after.size:
            r,g,b,a = ImageChops.difference(before,after).split()
            delta = ImageChops.lighter(ImageChops.lighter(r,g),ImageChops.lighter(b,a))
            row.update(largest=delta.getextrema()[1],changed=sum(delta.histogram()[1:]),bounds=delta.getbbox())
        if row.get("changed")!=0:
            errors.append("Different pixels "+name)
            for side,file in zip(reports,files):
                destination = out/"differences"/side/name
                destination.parent.mkdir(exist_ok=True,parents=True)
                shutil.copyfile(file,destination)
        old = reports["before"]["layout"].get(name,[])
        current = reports["after"]["layout"].get(name,[])
        oldset, nowset = [{json.dumps(issue,sort_keys=True) for issue in seq} for seq in (old,current)]
        for problem in sorted(nowset-oldset):
            new.append(dict(name=name,issue=json.loads(problem)))
        for problem in sorted(oldset-nowset):
            fixed.append(dict(name=name,issue=json.loads(problem)))
        rows.append(row)
    extras = sorted(expected("after")-common)
    for name in extras:
        path = source_dir/"after"/name
        dest = out/"candidate-only"/name
        dest.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(path,dest)
        for issue in reports["after"]["layout"].get(name,[]):
            new.append(dict(name=name,issue=issue))
    summary = dict(revisions={side:r["revision"] for side,r in reports.items()},rows=rows,
                   errors=errors,added=extras,layoutAdded=new,layoutRemoved=fixed)
    (out/"summary.json").write_text(json.dumps(summary,indent=2))
    print("Common",len(rows),"equal",sum(row.get("changed")==0 for row in rows),
          "candidate only",len(extras),"layout issues added",len(new),"removed",len(fixed))
    assert not errors and not new,(errors[:4],new[:4])


if __name__=="__main__":
    if sys.argv[1]=="compare":
        compare(Path(sys.argv[2]),Path(sys.argv[3]))
    else:
        collect(sys.argv[1],Path(sys.argv[2]))
