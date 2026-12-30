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
    once("if devices.is_software\n", 'if devices.is_software && std::env::var_os("QA_DEVICE_BRANCH").is_none()\n')
    once("devices.is_software && devices.clear_depth_rects)",
        'devices.is_software && std::env::var_os("QA_DEVICE_BRANCH").is_none() && devices.clear_depth_rects)')
    once("pub(crate) fn supports_sparse_damage(&self) -> bool {",
        'pub(crate) fn supports_sparse_damage(&self) -> bool { if std::env::var_os("QA_NO_SPARSE").is_some() { return false; }')
    show = checked(Path(__file__).with_name("PresentAudit.rs"),"4b46b52421eb0c4760302ba80b29811710c7d7b9784a77d49a4b4995a1250144")
    once("        let result = unsafe { swap_chain.Present1(0, DXGI_PRESENT(0), &parameters) };\n",show)
    return source

def tag_layers(path):
    # Only flag families of layers. Never write media identifiers or text.
    body=checked(path,'69d3cefe47cc840bdb61ba822d8dc8c08b6736f92ddeab2c4355c88c6bd24b81')
    assert body.count('impl NativePage {')==1 and body.count('"pending hosted slot"')==2
    body=body.replace('"pending hosted slot"','pending_label(slot.source.as_ref())')
    body=body.replace("impl NativePage {",'''fn pending_label(key: &str) -> &'static str {
    if key.starts_with("authStep:") { "pending login page" }
    else if key == "lottie:login_airplane" { "pending airplane" }
    else if key.starts_with("lottie:") { "pending animation" }
    else if key.starts_with("frames:") { "pending sprite" }
    else if key.starts_with("avatar:") { "pending avatar" }
    else if key.starts_with("message:") { "pending message" }
    else if key.starts_with("list.") { "pending list" }
    else { "pending other" }
}

impl NativePage {''')
    return body

def stage_probe(path):
    body=checked(path,'c3c26732c12c7806b87abb0eee17c378f00f2733a72152eb31b982e4acd57c25')
    name="let stills = shown.steps.map(|steps|"
    assert body.count(name)==1
    return body.replace(name,'''let retention = std::env::var_os("QA_EXPLICIT_PAINT").is_none();
                if let Some(log) = std::env::var_os("QA_PREPARED") {
                    use std::io::Write;
                    if let Ok(mut f) = std::fs::OpenOptions::new().create(true).append(true).open(log) {
                        let _ = writeln!(f, "{} {} {}", shown.scene.len(), u8::from(shown.steps.is_some()), u8::from(retention));
                    }
                }
                let stills = shown.steps.filter(|_| retention).map(|steps|''')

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
    stage=window/"src/desktop/window.rs"
    layer=src/"packages/Loom/rust/render/desktop_page.rs"
    stage.write_text(stage_probe(stage),encoding='utf-8',newline='\n')
    layer.write_text(tag_layers(layer),encoding='utf-8',newline='\n')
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
