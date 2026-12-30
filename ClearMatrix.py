"""Build a self-contained offline check for D3D11 partial redraws. No Telegram profile or messages."""
from pathlib import Path
import hashlib, json, os, shutil, subprocess as sp, sys

REV="140bc9aefbdb5237ef2567273263f6fd5a992629"

def checked(path, expected):
    s=path.read_bytes().replace(b'\r\n',b'\n')
    assert hashlib.sha256(s).hexdigest()==expected,(path.name,hashlib.sha256(s).hexdigest())
    return s.decode('utf-8')

def add_diagnostic(source, probe):
    # Test the normal presentation path against another full render on the same adapter.
    start=source.index("    pub(crate) fn read_render_target(")
    part=source[source.index('        let devices = self.devices.as_ref()',start):source.index('        let opaque = background == WindowBackgroundAppearance::Opaque;',start)]
    assert "Self::read_texture" in part
    pos=source.index("    /// Copies the render target into a CPU-readable texture")
    source=source[:pos]+"    fn matrix_pixels(&self) -> Result<Vec<u8>> {\n"+part.replace("(width, height, pixels)","(_, _, pixels)")+"        Ok(pixels)\n    }\n\n"+source[pos:]
    def before(old,new):
        nonlocal source
        assert source.count(old)==1,old
        source=source.replace(old,new)
    before('if self.is_software { 2 } else { 3 }','if self.is_software || clear_mode()=="two-buffers" { 2 } else { 3 }')
    before('sparse_damage: regions.is_some() as u32,','sparse_damage: (regions.is_some() && clear_mode()!="shader") as u32,')
    before('self.use_depth_format(scene_depth_format(depth_scale))?;',
           'self.use_depth_format(if clear_mode()=="depth-32" {DXGI_FORMAT_D32_FLOAT} else {scene_depth_format(depth_scale)})?;')
    before('        self.bind_frame(&scissor)?;', '        if clear_mode()!="early-bind" {self.bind_frame(&scissor)?;}')
    before('        // SAFETY: both views belong to this device.', '        if clear_mode()=="early-bind" {self.bind_frame(&scissor)?;}\n        // SAFETY: both views belong to this device.')
    before('device_context.ClearDepthStencilView(depth_view, D3D11_CLEAR_DEPTH.0, depth, 0);','''if clear_depth_rects && matches!(clear_mode(),"view-first"|"view-each") {
                        context.ClearView(depth_view, &[depth;4], Some(bounds));
                    } else {device_context.ClearDepthStencilView(depth_view, D3D11_CLEAR_DEPTH.0, depth, 0);}''')
    before('context.ClearView(depth_view, &[0.0; 4], Some(rects));','''if matches!(clear_mode(),"depth-one"|"each"|"view-each") {
                        for r in rects {context.ClearView(depth_view, &[0.0;4], Some(slice::from_ref(r)));}
                    } else { context.ClearView(depth_view, &[0.0; 4], Some(rects)); }''')
    before('context.ClearView(render_target_view, clear_color, Some(rects));','''if matches!(clear_mode(),"color-one"|"each"|"view-each") {
                    for r in rects {context.ClearView(render_target_view,clear_color,Some(slice::from_ref(r)));}
                } else {context.ClearView(render_target_view, clear_color, Some(rects));}
                if clear_mode()=="depth-read" && regions.is_some() && resources.depth_format==DXGI_FORMAT_D16_UNORM {
                    let tex=resources.depth_stencil_texture.as_ref().context("missing depth")?;
                    let res=Self::read_texture(&devices.device,device_context,tex);
                    MASK_STATS.with(|cell| {
                        let (mut n,mut blocked,mut leaked)=cell.get();
                        if let Ok((w,h,pix))=res {
                            for y in scissor.top..scissor.bottom {
                                if y<0||y>=h as i32 {continue;}
                                for x in scissor.left..scissor.right {
                                    if x<0||x>=w as i32 {continue;}
                                    let k=((y as usize)*(w as usize)+(x as usize))*2;
                                    let z=u16::from_le_bytes([pix[k],pix[k+1]]);
                                    let in_hole=rects.iter().any(|r|x>=r.left && x<r.right && y>=r.top && y<r.bottom);
                                    if in_hole && z!=0 {blocked+=1;}
                                    if !in_hole && z!=65535 {leaked+=1;}
                                }
                            }
                            if n>=0 {n+=1;}
                        } else {n=-1;}
                        cell.set((n,blocked,leaked))
                    });
                }''')
    before('            DXGI_FORMAT_R8_UNORM => 1,','            DXGI_FORMAT_D16_UNORM => 2,\n            DXGI_FORMAT_R8_UNORM => 1,')
    at=source.index('let staging_desc = D3D11_TEXTURE2D_DESC {',source.index('pub(crate) fn read_texture('))
    pos=source.index('\n',at)+1
    source=source[:pos]+'''            Format: if desc.Format==DXGI_FORMAT_D16_UNORM {
                windows::Win32::Graphics::Dxgi::Common::DXGI_FORMAT_R16_TYPELESS
            } else {desc.Format},
'''+source[pos:]
    return source+'\n'+probe

def main():
    assert sys.platform=='win32' and os.environ['RUNNER_ENVIRONMENT']=='github-hosted'
    assert os.environ["GITHUB_REPOSITORY"]=='markovvii/telegram-macos'
    src = Path('C:/tg30')
    window = src / 'packages/Loom/Devkit/gpui'
    root = Path(os.environ["CARGO_HOME"]).resolve()
    assert root==Path('C:/DrawCargo').resolve()
    checked(window / 'Cargo.lock',"2b49a4b767a9b8072ea9de8942b8b0b96a1fcd9dcd62390677360fe02ecbe308")
    probe = checked(Path(__file__).with_name("ClearRegions.rs"),"eb419ed1c7551202cae420fee4d51bdc1d5877db669bb687cfd4649d739494fc")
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
name = "ClearCheck"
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
    body=checked(renderer,"2f48f3b9dd80ec861f81cd54580f121b2e230c2c9214e8da168b95c875b0b285")
    renderer.write_text(add_diagnostic(body,probe),encoding='utf-8',newline='\n')
    lib=renderer.with_name("gpui_renderer_d3d11.rs")
    with lib.open("a",encoding="utf-8") as f: f.write("\npub use directx_renderer::compare_regions;\n")
    sp.run(["cargo","build","--locked","--release","--bin","ClearCheck","--jobs","4"],cwd=project,check=True)
    result=project/"target/release/ClearCheck.exe"
    assert result.stat().st_size>100000
    folder=Path(os.environ["RUNNER_TEMP"])/"diagnostic"
    folder.mkdir()
    test=folder/result.name
    shutil.copyfile(result,test)
    shutil.copyfile(project/'Cargo.lock',folder/'Cargo.lock')
    print("Probe build",hashlib.sha256(test.read_bytes()).hexdigest(),test.stat().st_size,flush=True)
    sp.run([test],cwd=folder,timeout=170,check=True)
    (report,)=folder.glob("ClearCheck-*.json")
    v=json.loads(report.read_bytes())
    print([(c["mode"],c["width"],c["different"],c["depthSamples"],c["leaked"],c["blocked"])for c in v["cases"]],flush=True)
    assert v["complete"]==True and v["format"]==2 and len(v["cases"])==(28 if v["software"] else 26)
    assert all(c["frames"]==48 for c in v["cases"])
    assert any(c["dirty"]>1 for c in v["cases"] if c['mode']=='normal')
    assert all(c["multiple"]==0 for c in v["cases"] if c['mode']=='bounds')
    assert all(c["different"]==0 and c['dirty']==0 for c in v["cases"] if c['mode']=='full')
    print("Runner, readback and numeric checks completed")
if __name__=="__main__":
    main()
