"""Build a self-contained offline check for D3D11 partial redraws. No Telegram profile or messages."""
from pathlib import Path
import hashlib, json, os, shutil, subprocess as sp, sys

REV="c6f931bb883ef322298628c2870fe50f75e1fe10"

def checked(path, expected):
    s=path.read_bytes().replace(b'\r\n',b'\n')
    assert hashlib.sha256(s).hexdigest()==expected,(path.name,hashlib.sha256(s).hexdigest())
    return s.decode('utf-8')

def add_diagnostic(source, probe):
    # Reuse the stock readback path, before its alpha conversion, on our own two synthetic targets only.
    start=source.index("    pub(crate) fn read_render_target(")
    part=source[source.index('        let devices = self.devices.as_ref()',start):source.index('        let opaque = background == WindowBackgroundAppearance::Opaque;',start)]
    assert "let mut pixels" in part and "drop(_unmap);" in part and "background" not in part
    pos=source.index("    /// Copies the render target into a CPU-readable texture")
    source=source[:pos]+"    fn matrix_pixels(&self) -> Result<Vec<u8>> {\n"+part+"        Ok(pixels)\n    }\n\n"+source[pos:]
    assert source.count('        self.discard_depth_buffer();')==1
    source=source.replace('        self.discard_depth_buffer();','        if !KEEP_MATRIX_DEPTH.with(|k| k.get()) { self.discard_depth_buffer(); }')
    return source+'\n'+probe

def main():
    assert sys.platform=='win32' and os.environ['RUNNER_ENVIRONMENT']=='github-hosted'
    assert os.environ["GITHUB_REPOSITORY"]=='markovvii/telegram-macos'
    src = Path('C:/tg30')
    window = src / 'packages/Loom/Devkit/gpui'
    root = Path(os.environ["CARGO_HOME"]).resolve()
    assert root==Path('C:/DrawCargo').resolve()
    checked(window / 'Cargo.lock',"9f3a40fd3a0c133ebb3971634d407e72a2f7dedca553f801e9ea676e28194485")
    probe = checked(Path(__file__).with_name("ProbeMatrix.rs"),"6030f3aba345114cc86da2006707292721b6474de3ebdbd863994ce14899d684")
    project=Path("C:/matrix")
    project.mkdir()
    manifest=project/"Cargo.toml"
    shutil.copyfile(window / "Cargo.lock", project/"Cargo.lock")
    manifest.write_text('''[package]
name = "regions"
edition = "2024"
version = "0.1.0"
publish = false
[[bin]]
name = "Regions"
path = "runner.rs"
[dependencies]
gpui_renderer_d3d11 = { git = "https://github.com/TelegramMessenger/gpui", rev = "'''+REV+'''", features = ["headless-renderer"] }
windows = { version = "=0.62.2", features = ["Win32_UI_WindowsAndMessaging", "Win32_Graphics_Gdi"] }
[profile.release]
strip = "symbols"
[workspace]
''',encoding='utf-8')
    (project/"runner.rs").write_text('''fn main() {
        println!("GPUI / D3D11. Offline. Generated shapes only.");
        if gpui_renderer_d3d11::compare_regions().is_err() {
            eprintln!("Could not finish the graphics test or write the local result.");
            std::process::exit(1)
        }
    }
''',encoding='utf-8')
    m=json.loads(sp.check_output(["cargo","metadata","--format-version","1"],cwd=project))
    (pkg,)=[p for p in m["packages"] if p["name"]=="gpui_renderer_d3d11"]
    assert pkg["source"].endswith("#"+REV)
    renderer=Path(pkg["manifest_path"]).resolve().parent / "src/directx_renderer.rs"
    assert renderer.is_relative_to(root / 'git/checkouts')
    body=checked(renderer,"5927e16d3647bf974be2cad71ca90fa9c778e2ba1dd7f333be211c6ad541aece")
    renderer.write_text(add_diagnostic(body,probe),encoding='utf-8',newline='\n')
    lib=renderer.with_name("gpui_renderer_d3d11.rs")
    with lib.open("a",encoding="utf-8") as f: f.write("\npub use directx_renderer::compare_regions;\n")
    sp.run(["cargo","build","--locked","--release","--bin","Regions","--jobs","4"],cwd=project,check=True)
    result=project/"target/release/Regions.exe"
    assert result.stat().st_size>100000
    folder=Path(os.environ["RUNNER_TEMP"])/"diagnostic"
    folder.mkdir()
    test=folder/result.name
    shutil.copyfile(result,test)
    shutil.copyfile(project/'Cargo.lock',folder/'Cargo.lock')
    print("Probe build",hashlib.sha256(test.read_bytes()).hexdigest(),test.stat().st_size,flush=True)
    sp.run([test],cwd=folder,timeout=170,check=True)
    (report,)=folder.glob("Regions-*.json")
    v=json.loads(report.read_bytes())
    print(v,flush=True)
    assert v["complete"]==True and v["format"]==1 and len(v["cases"])==(12 if v["software"] else 10)
    assert all(c["frames"]==48 and c["turns"]+c["skips"]==48 for c in v["cases"])
    assert any(c["dirty"]>1 for c in v["cases"] if c['mode']=='normal')
    assert all(c["multiple"]==0 for c in v["cases"] if c['mode']=='bounds')
    assert all(c["different"]==0 and c['dirty']==0 for c in v["cases"] if c['mode']=='full')
    print("Runner, readback and numeric checks completed")
if __name__=="__main__":
    main()
