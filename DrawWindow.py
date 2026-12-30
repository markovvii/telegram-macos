"""Build the window library with a numeric full-versus-partial draw diagnostic on clean Windows CI."""
from pathlib import Path
import hashlib, json, os, shutil, subprocess as sp, sys

def checked(path, expected):
    s = path.read_bytes().replace(b'\r\n',b'\n')
    assert hashlib.sha256(s).hexdigest()==expected,(path.name,hashlib.sha256(s).hexdigest())
    return s.decode('utf-8')

def diagnostic(source, probe):
    before = """        if damage.bounds.is_empty() {
            return Ok(());
        }
        let result = self.render_region(scene, clear_color, Some(&damage));
"""
    assert source.count(before)==1
    return source.replace(before,probe)

def main():
    assert sys.platform=='win32' and os.environ['RUNNER_ENVIRONMENT']=='github-hosted'
    assert os.environ["GITHUB_REPOSITORY"]=='markovvii/telegram-macos'
    src = Path('C:/tg30')
    window = src / 'packages/Loom/Devkit/gpui'
    manifest = src / 'rust/window/Cargo.toml'
    root = Path(os.environ["CARGO_HOME"]).resolve()
    assert root==Path('C:/DrawCargo').resolve()
    checked(manifest,"40a09e7915fc872ebe8fc39c245115276e03f621be26c8296e31d5877e8462c0")
    checked(window / 'Cargo.lock',"9f3a40fd3a0c133ebb3971634d407e72a2f7dedca553f801e9ea676e28194485")
    probe = checked(Path(__file__).with_name("DrawCheck.rs"),"f9f1f02c103e72bf460a0cf9ef9e9b650b4bbe2d0672355bc70d48b501ad0432")
    shutil.copyfile(window / "Cargo.lock", manifest.with_name("Cargo.lock"))
    cargo = ["cargo", "metadata", "--format-version", "1", "--manifest-path", str(manifest)]
    m = json.loads(sp.check_output(cargo,cwd=window))
    (pkg,) = [p for p in m["packages"] if p["name"]=="gpui_renderer_d3d11"]
    assert pkg["source"].endswith("#c6f931bb883ef322298628c2870fe50f75e1fe10")
    (node,) = [n for n in m['resolve']['nodes'] if n["id"]==pkg["id"]]
    print("Direct3D 11",node["features"],flush=True)
    assert 'headless-renderer' in node["features"]
    renderer = Path(pkg["manifest_path"]).resolve().parent / "src/directx_renderer.rs"
    assert renderer.is_relative_to(root / 'git/checkouts')
    body = checked(renderer,"5927e16d3647bf974be2cad71ca90fa9c778e2ba1dd7f333be211c6ad541aece")
    renderer.write_text(diagnostic(body,probe),encoding='utf-8',newline='\n')
    sp.run(["cargo","rustc","--locked","--release","--lib","--jobs","4",
            "--manifest-path",str(manifest),"--target-dir",str(window / "target")],cwd=window,check=True)
    result = window / "target/release/loom_gpui.dll"
    assert result.stat().st_size>10000000
    folder = Path(os.environ["RUNNER_TEMP"])/"diagnostic"
    folder.mkdir()
    shutil.copyfile(result,folder/result.name)
    print("Diagnostic build",hashlib.sha256(result.read_bytes()).hexdigest())

if __name__=="__main__":
    main()
