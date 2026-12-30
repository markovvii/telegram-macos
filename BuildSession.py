"""Test-only stage times on the pin with the bounded depth clear."""
from pathlib import Path
import hashlib, json, os, shutil, subprocess as sp, sys

def checked(path, expected):
    s = path.read_bytes().replace(b'\r\n',b'\n')
    assert hashlib.sha256(s).hexdigest()==expected,(path.name,hashlib.sha256(s).hexdigest())
    return s.decode('utf-8')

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
    needle = "                // WARP clears a small depth subrectangle faster than the whole buffer. On a GPU,\n                // `ClearDepthStencilView` uses fast depth clear while `ClearView` is reserved for\n                // punching out sparse damage regions.\n                if devices.is_software\n                    && clear_depth_rects\n                    && damage.bounds.area() <= i64::from(self.width) * i64::from(self.height) / 2\n                {"
    edit = "                // WARP clears small rectangles faster than the whole buffer. On hardware, use\n                // ClearView for both steps of the sparse mask. A full depth clear followed by\n                // rectangular clears can leave the gaps writable on Intel UHD.\n                let clear_bounds = if devices.is_software {\n                    clear_depth_rects\n                        && damage.bounds.area() <= i64::from(self.width) * i64::from(self.height) / 2\n                } else {\n                    regions.is_some()\n                };\n                if clear_bounds {"
    assert body.count(needle) == 1
    changed = body.replace(needle, edit)
    assert changed.replace(edit,needle)==body
    core,=[p for p in m["packages"] if p['name']=='gpui' and str(p['source']).endswith('#c6f931bb883ef322298628c2870fe50f75e1fe10')]
    source=Path(core['manifest_path']).resolve().parent/'src'
    assert source.is_relative_to(root / 'git/checkouts')
    register=source/"gpui.rs"
    stages=source/"frame_stages.rs"
    main=checked(register,"f532f4be4b83d656b2dd2a2e595a71bd64373300bf99e0f58deaa15515671eef")
    hooks=checked(stages,"ddaea571e454807dfe3cc695d751b6443d7d5daff7eff39ee23ae0830d7612b9")
    def put(s,a,b):
        assert s.count(a)==1,(a,s.count(a))
        return s.replace(a,b)
    main=put(main,"mod frame_stages;","mod frame_stages;\n#[doc(hidden)]\npub mod session_times;")
    hooks=put(hooks,"pub fn enter_frame_stage(_stage: FrameStage) -> FrameStageGuard {","pub fn enter_frame_stage(_stage: FrameStage) -> FrameStageGuard {\n    crate::session_times::enter(_stage as usize);")
    hooks=put(hooks,"fn drop(&mut self) {","fn drop(&mut self) {\n        crate::session_times::leave();")
    register.write_text(main,encoding='utf-8',newline='\n')
    stages.write_text(hooks,encoding='utf-8',newline='\n')
    shutil.copyfile("SessionTimings.rs",source/"session_times.rs")
    def before(s,a,b):
        return put(s,a,b+'\n        '+a)
    def after(s,a,b):
        return put(s,a,a+'\n        '+b)
    changed=before(changed,"let damage = self.damage.advance_with_effects(", "let trace_start = gpui::session_times::tick();")
    changed=before(changed,"if damage.bounds.is_empty() {","""gpui::session_times::point(|v| {
            v[23]+=gpui::session_times::tick().saturating_sub(trace_start);
            if damage.bounds.is_empty() {v[15]=1;}
        });""")
    changed=after(changed,"let bounds = damage.map_or(whole_target, |damage| damage.bounds);","""gpui::session_times::point(|v| {
            v[10]=self.width as u64;
            v[11]=self.height as u64;
            v[12]=regions.len() as u64;
            v[13]=bounds.area() as u64;
            v[14]=regions.iter().map(|r| r.area() as u64).sum::<u64>();
            v[15]=if damage.is_none() {2} else if regions.len()>1 {4} else {3};
            v[16]=scene.quads.len() as u64;
            v[18]=scene.customs.len() as u64;
            if devices.is_software {v[22]|=64;}
        });""")
    changed=after(changed,"self.holds_frame = holds_frame;","if holds_frame {gpui::session_times::point(|v| v[22]|=2);}")
    changed=after(changed,"let quad_count = self.instance_scratch.slices(scene).quads.len();","gpui::session_times::point(|v| v[17]=quad_count as u64);")
    changed=put(changed,"self.pre_draw(&clear_color, depth_scale, damage)?;","""let trace_pre=gpui::session_times::tick();
        self.pre_draw(&clear_color, depth_scale, damage)?;
        gpui::session_times::point(|v| v[28]+=gpui::session_times::tick().saturating_sub(trace_pre));""")
    changed=put(changed,"let result = unsafe { swap_chain.Present1(0, DXGI_PRESENT(0), &parameters) };","""let trace_present=gpui::session_times::tick();
        let result = unsafe { swap_chain.Present1(0, DXGI_PRESENT(0), &parameters) };
        let trace_ret=gpui::session_times::tick();
        gpui::session_times::point(|v| {
            v[19]+=1;
            v[20]=parameters.DirtyRectsCount as u64;
            v[21]=result.0 as i64 as u64;
            v[24]=trace_present;
            v[25]=trace_ret;
        });""")
    changed=after(changed,"pub(crate) fn handle_device_lost(&mut self, directx_devices: &DirectXDevices) -> Result<()> {","gpui::session_times::point(|v| v[22]|=8);")
    changed=after(changed,"pub fn resize(&mut self, new_size: Size<DevicePixels>) {","gpui::session_times::point(|v| v[22]|=16);")
    changed=after(changed,"if self.skip_draws || self.resources.is_none() {","gpui::session_times::point(|v| v[22]|=1);")
    changed=after(changed,"if result.is_err() || self.holds_frame || self.effects.incomplete() {","gpui::session_times::point(|v| v[22]|=4);")
    renderer.write_text(changed,encoding='utf-8',newline='\n')
    sp.run(["cargo","rustc","--locked","--release","--lib","--jobs","4",
            "--manifest-path",str(manifest),"--target-dir",str(window / "target")],cwd=window,check=True)
    result = window / "target/release/loom_gpui.dll"
    assert result.stat().st_size>10000000
    folder = Path(os.environ["RUNNER_TEMP"])/"diagnostic"
    folder.mkdir()
    shutil.copyfile(result,folder/result.name)
    print("Window mask build",hashlib.sha256(result.read_bytes()).hexdigest())

if __name__=="__main__":
    main()
