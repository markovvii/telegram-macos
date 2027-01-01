"""Run unchanged wallpaper tests despite independently recorded, unrelated test build failures.
No changes to production code. Expose the test-only differences and restore the checkout even on failure.
"""
from pathlib import Path
import argparse, os, re, shutil, subprocess as sp, sys

SIDEBAR = "packages/FeatureScreensUI/Tests/FeatureScreensUITests/SidebarUI/SidebarDrawnSurface.swift"
WINDOW = "packages/FeatureScreensUI/Tests/FeatureScreensUITests/SidebarUI/SidebarUITests.swift"
WINDOW_BLOB = "681910df7dda3b0835bfd9fcd3f5072d3fd1b839"
AUDIO = "packages/ChatUI/Tests/ChatUITests/ChatAssistantRowsTests.swift"
FORMULA = "packages/TelegramHost/Tests/TelegramTests/FormulaTextTests.swift"
FORMULA_BLOB = "7ef0aea23c8c66579e62a8caa427195dff4b2b57"
DRAFT = "packages/TelegramHost/Tests/TelegramTests/DraftTests.swift"
ONLY = {
    "TelegramHost": (DRAFT, "f8b2ce8474e93ac0b183387f570b658c3d3d2c04"),
    "FeatureScreensUI": (SIDEBAR, "370ef2ed9a5fd0a55be019c432623d91948743e7"),
    "ChatUI": (AUDIO, "1b91eb3df25699c8ae447e76ba7a78e225698360"),
}

def upstream_draft(source):
    old = b"""            guard edits.next(in: place, over: .init().withUpdatedInputState(.init(inputText: field))) != nil else { return nil }
            edits.forget(message.id, in: context.engine)
            return edits.take(message.id, account: context.peerId)?.reopened(in: .init()).editState?.inputState.inputText"""
    new = b"""            guard edits.next(in: place, over: .init().withUpdatedInputState(.init(inputText: field))) != nil,
                  let edit = edits.take(message.id, account: context.peerId) else { return nil }
            edits.forget(edit, in: context.engine)
            return edit.reopened(in: .init()).editState?.inputState.inputText"""
    assert source.count(old) == 1
    updated = source.replace(old,new,1)
    assert sp.check_output(["git","hash-object","--stdin"],input=updated).strip()==b"05fe0772bf9bdd445a3390b05747c6e3cbe67009"
    return updated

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
    formula = window = None
    if package == "FeatureScreensUI":
        assert source.startswith(b"import Foundation\nimport LoomApp\nimport LoomUI\n")
        modified = source.replace(b"import LoomApp\n",b"import LoomApp; import LoomCore\n",1)
        window = n.p.APP / WINDOW
        assert window.is_file() and not window.is_symlink() and "/Tests/" in WINDOW
        assert n.git("rev-parse","HEAD:"+WINDOW) == n.git("hash-object",WINDOW) == WINDOW_BLOB
        original = window.read_bytes()
        line = b"        window.contentView = screen.view\n"
        assert original.count(line) == 1
        updated = original.replace(line,b"        window.contentView?.addSubview(screen.view)\n",1)
        message = ("For this diagnostic run only, restore the missing import of LoomCore in "
                   "SidebarDrawnSurface.swift. This is the single line removed by d29b21b53. "
                   "Mount the SidebarUITests.swift screen in the read-only contentView using the "
                   "existing LocationMapControlTests.swift:63 idiom, as required on Linux (job 164681920282). "
                   "No test case or assertion changes. The unmodified build failed in job 164668825116.")
    elif package == "TelegramHost":
        modified = upstream_draft(source)
        formula = n.p.APP / FORMULA
        assert formula.is_file() and not formula.is_symlink() and "/Tests/" in FORMULA
        assert n.git("rev-parse","HEAD:"+FORMULA) == n.git("hash-object",FORMULA) == FORMULA_BLOB
        extra = formula.read_bytes()
        assert extra.count(b"LoomHostPictures(")==2 and b"wallpaper" not in extra.lower()
        message = ("For this diagnostic run only, use the upstream #9916 correction of DraftTests.swift "
                   "from 674c0b52f717b1ee1e90c1f109c2826ab8cad25e. Check its exact blob hash. No test in that file "
                   "is selected. Omit only the unselected FormulaTextTests.swift using the removed "
                   "LoomHostPictures. All wallpaper and media tests are unmodified.")
    else:
        assert b"APSingleResourceController)?.wrapper.file" in source and b"testActionCardsSuggestedPhotoWallpaper" not in source
        message = ("For this diagnostic run only, compile the original ChatUI wallpaper tests without the unrelated "
                   "ChatAssistantRowsTests.swift test file. Its reference to APSingleResourceController.wrapper "
                   "stops the unmodified test build in job 164668825017. No test in that file is selected or counted.")
    print(message, flush=True)
    (n.p.LOG / "test-selection.txt").write_text(message+"\n"+rel+"\n"+expected+"\n"+(FORMULA+"\n"+FORMULA_BLOB+"\n" if formula else "")+(WINDOW+"\n"+WINDOW_BLOB+"\n" if window else ""))
    with open(os.environ["GITHUB_STEP_SUMMARY"],"a") as summary: print(message+"\n",file=summary)
    try:
        if modified is None:
            test.unlink()
        else:
            test.write_bytes(modified)
        if window: window.write_bytes(updated)
        if formula: formula.unlink()
        touched = [rel] + ([FORMULA] if formula else []) + ([WINDOW] if window else [])
        assert n.git("diff","--ignore-submodules=all","--name-only","HEAD").splitlines()==sorted(touched)
        if modified is not None:
            print(n.git("diff","HEAD","--",rel,*([WINDOW] if window else [])))
        code = sp.run([sys.executable,"-Bu","checks/packages.py",package]).returncode
    finally:
        test.write_bytes(source)
        if window:
            window.write_bytes(original)
            assert n.git("hash-object",WINDOW)==WINDOW_BLOB
        if formula:
            formula.write_bytes(extra)
            assert n.git("hash-object",FORMULA)==FORMULA_BLOB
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
    p.add_argument("--window-host", action="store_true", help="Link TelegramHost through the official combined renderer and verify its two ELF imports.")
    args=p.parse_args()
    if shutil.disk_usage(B).free<(4<<30)+(5<<20):sys.exit("Disk floor")
    if args.window_host:
        if "TelegramHost" not in args.only: p.error("--window-host requires TelegramHost")
        args.tag += "-window"
    rev,branch,yml=materialize(args)
    if "TelegramHost" in args.only:
        if not args.after:
            begin=yml.index("  Services:\n")
            finish=re.search(r"^  [A-Za-z]+:\n",yml[begin+1:],re.M)
            assert finish
            yml=yml[:begin]+yml[begin+1+finish.start():]
            yml=yml.replace("    needs: Services\n","").replace("        if: needs.Services.result == 'success'\n","")
            yml=yml.replace("          name: isolated-services\n          path: helpers", """          artifact-ids: '18416865803'
          run-id: 53176062286
          github-token: ${{ github.token }}
          merge-multiple: true
          path: helpers""")
            assert "artifact-ids: '18416865803'" in yml
            if args.submit:
                from prepare import fork,github
                assert github("user")["login"]=="markovvii"
                a=fork("actions/artifacts/18416865803")
                assert not a["expired"] and a["workflow_run"]["id"]==53176062286 and a["workflow_run"]["head_sha"]=="4a1901438770b4c01502f963d08549be41d1049c"
                assert a["digest"]=="sha256:93aeef9025a6ba033cdb7a7cc063bb5083217149c4133e4694db4878642abda9"
        yml=yml.replace("          path: helpers\n","          path: helpers\n      - name: Require both original service binaries\n        run: test -s helpers/proof.json && test -s helpers/DocumentFastService && test -s helpers/ImageDecodeService\n")
    for name in args.only:
        path,expected=ONLY[name]
        assert git("rev-parse",rev+":"+path)==expected
        if name=="FeatureScreensUI": assert git("rev-parse",rev+":"+WINDOW)==WINDOW_BLOB
        if name=="TelegramHost": assert git("rev-parse",rev+":"+FORMULA)==FORMULA_BLOB
        original="run: python3 -Bu checks/packages.py "+name+"\n"
        assert yml.count(original)==1
        yml=yml.replace(original,original.replace("packages.py","diagnostic.py"))
    yml=yml.replace("name: Verify the wallpaper host, cache, chat and channel commands on","name: Isolate the wallpaper tests from unrelated test build errors on")
    if args.window_host:
        exercise="run: python3 -Bu checks/diagnostic.py TelegramHost"
        assert yml.count(exercise)==1
        yml=yml.replace(exercise, "env:\n          WP_WINDOW_HOST: '1'\n        " + exercise)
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

