"""Build the corrected window library with a numeric full-versus-partial draw diagnostic on clean Windows CI."""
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
    source = source.replace(before,probe)
    def once(old,new):
        nonlocal source
        assert source.count(old)==1,old
        source = source.replace(old,new)
    # Copy the production readback helper, stopping before alpha conversion.
    start=source.index("    pub(crate) fn read_render_target(")
    part=source[source.index('        let devices = self.devices.as_ref()',start):source.index('        let opaque = background == WindowBackgroundAppearance::Opaque;',start)]
    assert "let mut pixels" in part and "drop(_unmap);" in part and "background" not in part
    pos=source.index("    /// Copies the render target into a CPU-readable texture")
    source=source[:pos]+"    fn qa_bgra(&self) -> Result<Vec<u8>> {\n"+part+"        Ok(pixels)\n    }\n"+source[pos:]
    # Exercise exactly the GPU decision points on a software adapter, never hide the adapter type.
    once("if self.is_software { 2 } else { 3 }",
        'if self.is_software && std::env::var_os("QA_THREE_BUFFERS").is_none() { 2 } else { 3 }')
    once("                // WARP clears a small depth subrectangle faster than the whole buffer. On a GPU,\n                // `ClearDepthStencilView` uses fast depth clear while `ClearView` is reserved for\n                // punching out sparse damage regions.\n                if devices.is_software\n                    && clear_depth_rects\n                    && damage.bounds.area() <= i64::from(self.width) * i64::from(self.height) / 2\n                {", "                // WARP clears small rectangles faster than the whole buffer. On hardware, use\n                // ClearView for both steps of the sparse mask. A full depth clear followed by\n                // rectangular clears can leave the gaps writable on Intel UHD.\n                let clear_bounds = if devices.is_software {\n                    let area = i64::from(self.width) * i64::from(self.height);\n                    clear_depth_rects && damage.bounds.area() <= area / 2\n                } else {\n                    regions.is_some()\n                };\n                if clear_bounds {")
    once("let clear_bounds = if devices.is_software {", 'let clear_bounds = if devices.is_software && std::env::var_os("QA_DEVICE_BRANCH").is_none() {')
    once("devices.is_software && devices.clear_depth_rects)",
        'devices.is_software && std::env::var_os("QA_DEVICE_BRANCH").is_none() && devices.clear_depth_rects)')
    once("pub(crate) fn supports_sparse_damage(&self) -> bool {",
        'pub(crate) fn supports_sparse_damage(&self) -> bool { if std::env::var_os("QA_NO_SPARSE").is_some() { return false; }')
    show = checked(Path(__file__).with_name("PresentAudit.rs"),"4b46b52421eb0c4760302ba80b29811710c7d7b9784a77d49a4b4995a1250144")
    once("        let result = unsafe { swap_chain.Present1(0, DXGI_PRESENT(0), &parameters) };\n",show)
    return source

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
    probe = checked(Path(__file__).with_name("FrameAudit.rs"),"308c9e612dbc3fd2ee6da616b34b5976ce50a224065f9693ee207ea9f8954c9d")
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
