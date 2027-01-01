"""Run unchanged wallpaper tests despite two independently recorded, unrelated test build failures.
No changes to production code. Expose the test-only differences and restore the checkout even on failure.
"""
from pathlib import Path
import argparse, os, re, shutil, subprocess as sp, sys

SIDEBAR = "packages/FeatureScreensUI/Tests/FeatureScreensUITests/SidebarUI/SidebarDrawnSurface.swift"
AUDIO = "packages/ChatUI/Tests/ChatUITests/ChatAssistantRowsTests.swift"
ONLY = {
    "FeatureScreensUI": (SIDEBAR, "370ef2ed9a5fd0a55be019c432623d91948743e7"),
    "ChatUI": (AUDIO, "1b91eb3df25699c8ae447e76ba7a78e225698360"),
}

def run(package):
    import native as n
    assert os.environ["GITHUB_REPOSITORY"] == "markovvii/telegram-macos"
    assert os.environ["GITHUB_REF_NAME"].startswith("codex/qa28-wp-tests-jan01-")
    assert package in ONLY
    rel, expected = ONLY[package]
    n.source()
    assert n.git("rev-parse","HEAD:"+rel) == n.git("hash-object",rel) == expected
    test = n.p.APP / rel
    source = test.read_bytes()
    assert test.is_file() and not test.is_symlink() and "/Tests/" in rel
    modified = None
    if package == "FeatureScreensUI":
        assert source.startswith(b"import Foundation\nimport LoomApp\nimport LoomUI\n")
        modified = source.replace(b"import LoomApp\n",b"import LoomApp; import LoomCore\n",1)
        message = ("For this diagnostic run only, restore the missing import of LoomCore in "
                   "SidebarDrawnSurface.swift. This is the single line removed by d29b21b53. "
                   "No test case or assertion changes. The unmodified build failed in job 164668825116.")
    else:
        assert b"APSingleResourceController)?.wrapper.file" in source and b"testActionCardsSuggestedPhotoWallpaper" not in source
        message = ("For this diagnostic run only, compile the original ChatUI wallpaper tests without the unrelated "
                   "ChatAssistantRowsTests.swift test file. Its reference to APSingleResourceController.wrapper "
                   "stops the unmodified test build in job 164668825017. No test in that file is selected or counted.")
    print(message, flush=True)
    (n.p.LOG / "test-selection.txt").write_text(message+"\n"+rel+"\n"+expected+"\n")
    with open(os.environ["GITHUB_STEP_SUMMARY"],"a") as summary: print(message+"\n",file=summary)
    try:
        if modified is None:
            test.unlink()
        else:
            test.write_bytes(modified)
        assert n.git("diff","--ignore-submodules=all","--name-only","HEAD")==rel
        if modified is not None:
            print(n.git("diff","HEAD","--",rel))
        code = sp.run([sys.executable,"-Bu","checks/packages.py",package]).returncode
    finally:
        test.write_bytes(source)
        assert n.git("hash-object",rel)==expected
        n.source()
    sys.exit(code)

def submit():
    from prepare import B,HERE,materialize,check_source,git
    p=argparse.ArgumentParser()
    p.add_argument("--after")
    p.add_argument("--only",choices=list(ONLY),nargs="+",default=list(ONLY))
    p.add_argument("--tag",default="diagnostic")
    p.add_argument("--submit",action="store_true")
    args=p.parse_args()
    if shutil.disk_usage(B).free<(4<<30)+(5<<20):sys.exit("Disk floor")
    rev,branch,yml=materialize(args)
    for name in args.only:
        path,expected=ONLY[name]
        assert git("rev-parse",rev+":"+path)==expected
        original="run: python3 -Bu checks/packages.py "+name+"\n"
        assert yml.count(original)==1
        yml=yml.replace(original,original.replace("packages.py","diagnostic.py"))
    yml=yml.replace("name: Verify the wallpaper host, cache, chat and channel commands on","name: Isolate the wallpaper tests from unrelated test build errors on")
    assert "checks/packages.py" not in yml
    sp.run(["ruby","-ryaml","-e",'jobs=YAML.load(STDIN.read).fetch("jobs"); puts jobs.keys; jobs.values.each { |j| j.fetch("steps").each { |s| next unless s["run"]; IO.popen(["bash","-n"],"w") { |pipe| pipe.write s["run"] }; raise unless $?.success? } }'], input=yml,text=True,check=True)
    names=["wp-swift.yml","native.py","packages.py","setup.sh","helpers.py","dependencies.py","diagnostic.py"]
    (HERE/names[0]).write_text(yml)
    for name in names:
        if name.endswith(".py"):compile((HERE/name).read_bytes(),name,"exec")
    if args.submit:
        check_source(rev)
        sp.run([sys.executable,"-B",str(B/"submit-ci.py"),HERE.name,branch,*names],check=True,cwd=B)
    else:
        print("Prepared",rev,branch,len(yml.encode()),"bytes. Add --submit to run.")

if __name__=="__main__":
    if len(sys.argv)==2 and sys.argv[1] in ONLY:
        run(sys.argv[1])
    else:
        submit()

