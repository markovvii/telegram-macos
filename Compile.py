"""Build the small local QA starter. Tests on Windows never sign into Telegram."""
from pathlib import Path
import hashlib, os, shutil, subprocess as sp, tempfile

csc = Path(os.environ["WINDIR"])/"Microsoft.NET"/"Framework64"/"v4.0.30319"/"csc.exe"
root = Path(__file__).resolve().parent

def compile_exe(target, source, extras=()):
    sp.run([str(csc),"/nologo","/optimize+","/codepage:65001","/target:winexe","/platform:x64",
            "/reference:System.Security.dll", "/reference:System.Windows.Forms.dll", "/reference:System.Drawing.dll",
            "/out:"+str(target),*extras,str(source)],check=True,timeout=60)

def compile_starter(target, files, source=None):
    if source is None: source=root/"Start.cs"
    with tempfile.TemporaryDirectory() as d:
        table=Path(d)/"Payload"
        table.write_text("".join(v+"  "+k+"\n" for k,v in sorted(files.items())),encoding="utf-8")
        compile_exe(target,source,["/resource:"+str(table)+",Payload"])

def fake_check():
    with tempfile.TemporaryDirectory(prefix="Запуск теста & local! ") as name:
        d=Path(name)
        app=d/"Telegram-windows-x86_64"
        app.mkdir()
        (app/"Info.plist").write_bytes(b"fixture")
        (app/"Telegram.exe").write_bytes(b"fixture executable, never run")
        starter = d/"Start.exe"
        files={f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in app.iterdir()}
        compile_starter(starter,files)
        def run(*args):
            return sp.run([str(starter),*args],timeout=40).returncode
        assert run("--verify")==0
        assert run("--other")==2
        (app/"extra.dll").write_bytes(b"unlisted")
        assert run("--verify")==1
        (app/"extra.dll").unlink()
        (app/"Telegram.exe").write_bytes(b"modified")
        assert run("--verify")==1
        (app/"Telegram.exe").write_bytes(b"fixture executable, never run")
        (app/"Info.plist").unlink()
        assert run("--verify")==1
        print("Original package accepted. Unknown switches, an extra DLL, a changed executable and missing files rejected.")
        (app/"Info.plist").write_bytes(b"fixture")
        source=(root/"Start.cs").read_text(encoding="utf-8")
        assert source.count("Check(dialog.ClientRectangle.Contains(panel.Bounds));")==1
        source=source.replace("Check(dialog.ClientRectangle.Contains(panel.Bounds));", """
                    Check(dialog.ClientRectangle.Contains(panel.Bounds));
                    using (var picture = new Bitmap(dialog.Width,dialog.Height)) {
                        dialog.DrawToBitmap(picture, new Rectangle(0,0,dialog.Width,dialog.Height));
                        picture.Save(Path.Combine(Environment.GetEnvironmentVariable("QA_SHOTS"),"dialog.png"), System.Drawing.Imaging.ImageFormat.Png);
                    }
        """)
        source=source.replace("static readonly string Local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);",
                              'static readonly string Local = Path.Combine(Base,"sample-unit-data");')
        source=source.replace("if (saved != null)", "if (saved != null || checkOnly)")
        source=source.replace("if (Valid(envId,envHash))","if (Valid(envId,envHash) || checkOnly)")
        src=d/"Checks.cs"
        src.write_text(source,encoding="utf-8")
        compile_starter(starter,files,src)
        assert run("--verify")==0
        assert (Path(os.environ["QA_SHOTS"])/"dialog.png").stat().st_size>5000
        print("Complete button layout saved from synthetic UI fixture.")

if __name__=="__main__":
    assert os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("GITHUB_REPOSITORY")=="markovvii/telegram-macos"
    assert os.environ.get("RUNNER_OS")=="Windows"
    fake_check()
