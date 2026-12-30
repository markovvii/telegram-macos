thread_local!(static CLEAR_OPTION: std::cell::Cell<&'static str> = const { std::cell::Cell::new("normal") });
thread_local!(static MASK_STATS: std::cell::Cell<(i32,i64,i64)> = const { std::cell::Cell::new((0,0,0)) });
fn clear_mode() -> &'static str { CLEAR_OPTION.with(|x| x.get()) }
// An isolated renderer probe. All images are synthetic and stay in this process.
mod window_matrix {
    use super::*;
    use windows::Win32::UI::WindowsAndMessaging::{CreateWindowExW, DestroyWindow, WS_OVERLAPPEDWINDOW, WS_EX_NOREDIRECTIONBITMAP};
    use windows::core::w;
    use gpui::{BorderStyle, ContentMask, Point, ScaledPixels};
    use std::{io::Write, time::Instant};

    struct OwnedWindow(HWND);
    impl Drop for OwnedWindow {
        fn drop(&mut self) {
            // SAFETY: this is our hidden STATIC window created on this thread.
            let _ = unsafe { DestroyWindow(self.0) };
        }
    }

    fn window(direct: bool) -> Result<OwnedWindow> {
        // SAFETY: STATIC is a system class. The window stays hidden.
        let w = unsafe { CreateWindowExW(
            if direct { WS_EX_NOREDIRECTIONBITMAP } else { Default::default() },
            w!("STATIC"), w!("Drawing comparison"), WS_OVERLAPPEDWINDOW,
            0, 0, 160, 120, None, None, None, None,
        )? };
        Ok(OwnedWindow(w))
    }

    fn fonts() -> FontRenderingParams {
        FontRenderingParams {
            gamma_ratios: gpui::get_gamma_correction_ratios(1.8),
            grayscale_enhanced_contrast: 1.0,
            subpixel_enhanced_contrast: 0.5,
            is_bgr: false,
        }
    }

    fn rect_shape(x: i32, y: i32, w: i32, h: i32, color: Hsla) -> Quad {
        let bounds: Bounds<ScaledPixels> = Bounds {
            origin: Point { x: (x as f32).into(), y: (y as f32).into() },
            size: Size { width: (w as f32).into(), height: (h as f32).into() },
        };
        Quad { order: 0, border_style: BorderStyle::Solid, corner_curve: Default::default(),
            bounds, content_mask: ContentMask { bounds }, background: color.into(),
            border_color: color, corner_radii: Corners::default(), border_widths: Edges::default() }
    }

    fn make_scene(step: i32, width: i32, height: i32) -> Scene {
        let mut scene = Scene::default();
        let mut paint = |x, y, w, h, color| {
            scene.insert_primitive(rect_shape(x,y,w,h,color));
        };
        let dark: Hsla = gpui::rgb(0x172535).into();
        let panel: Hsla = gpui::rgb(0xe9eff5).into();
        let ink: Hsla = gpui::rgb(0x2a455a).into();
        let light: Hsla = gpui::rgb(0xffffff).into();
        let hot: Hsla = gpui::rgb(0x2588d9).into();
        let tint: Hsla = gpui::rgb(0x53c1a8).into();
        let split = width * 36 / 100;
        let y0 = (height - 72) / 46;
        // A persistent rail. Text-like fine geometry and a few independent updates.
        paint(0,0,width,height,dark);
        paint(53,0,split-53,height,panel);
        paint(split,0,width-split,56,ink);
        paint(64,8,split-80,36,light);
        for row in 0..y0 {
            let y=52+row*46;
            let selected = if (6..18).contains(&step) {1} else {2};
            paint(54,y,split-55,45,if row==selected {hot} else {light});
            paint(67,y+5,35,35,if row%2==0 {tint} else {ink});
            for k in 0..18 {
                paint(113+k*7,y+10+k%3,4,8-(k%2),if row==selected {light} else {ink});
            }
            paint(113,y+27,96+row%5*11,3,ink);
            paint(split-44,y+9,36,16,if (row==2 && step%2==0) || row==1 {hot} else {tint});
        }
        let x=split+(width-split)/2;
        paint(x-158,73,316,177,if step%4<2 {hot} else {tint});
        for row in 0..4 {
            paint(x-205,262+row*40,410,36,ink);
            paint(x-189,275+row*40,60+37*row,8,panel);
        }
        paint(split+8,height-52,width-split-16,46,ink);
        paint(width-84,height-43,63,25,if step%2==0 {hot} else {tint});
        paint(55,height-29,split-60,27,if step%3==0 {panel} else {light});
        if (19..37).contains(&step) {
            let mut dim=gpui::black();dim.a=0.38;
            paint(0,0,width,height,dim);
            let cx=width/2;let cy=height/2;
            paint(cx-158,cy-115,316,230,panel);
            paint(cx-144,cy-80,288,118,light);
            paint(cx+66,cy-47,48,20,if step%2==0 {hot} else {ink});
            paint(cx-120,cy-46,109,7,ink);
            paint(cx-120,cy+2,197,7,ink);
        }
        scene.finish();
        scene
    }

    fn diff(a: &[u8], b: &[u8]) -> (u64,u64,u64) {
        let mut wrong = 0u64; let mut dim = 0u64; let mut transparent = 0u64;
        for (u,v) in a.chunks_exact(4).zip(b.chunks_exact(4)) {
            if u[3].abs_diff(v[3])>2 { transparent += 1; }
            if u[0].abs_diff(v[0])>2 || u[1].abs_diff(v[1])>2 || u[2].abs_diff(v[2])>2 {
                wrong+=1;
                if u[..3].iter().all(|x| *x < 50) && v[..3].iter().any(|x| *x > 92) {
                    dim+=1;
                }
            }
        }
        (wrong,dim,transparent)
    }

    pub(super) fn run(out: &mut dyn Write) -> Result<()> {
        anyhow::ensure!(diff(&[0,0,0,0,4,5,6,9], &[220,220,220,255,5,6,7,10])==(1,1,1));
        let gpu = DirectXDevices::new()?;
        let native = unsafe { gpu.adapter.GetDesc1()? };
        let software = is_software_adapter(&native);
        let fl = unsafe { gpu.device.GetFeatureLevel() }.0;
        use windows::Win32::Graphics::Direct3D11::{D3D11_FEATURE_DATA_D3D11_OPTIONS, D3D11_FEATURE_D3D11_OPTIONS};
        let mut opt = D3D11_FEATURE_DATA_D3D11_OPTIONS::default();
        let tested=unsafe {gpu.device.CheckFeatureSupport(
            D3D11_FEATURE_D3D11_OPTIONS, std::ptr::addr_of_mut!(opt).cast(),
            std::mem::size_of_val(&opt) as u32)}.is_ok();
        write!(out,"\"software\":{},\"level\":{},\"options\":{},\"clearView\":{},\"depthClear\":{},\"cases\":[",
            software,fl,tested,opt.ClearView.as_bool(),supports_depth_clear_view(&gpu.device))?;
        let mut index=0;
        for mode in ["normal","bounds","depth-one","color-one","each","view-first","depth-32","view-each","shader","two-buffers","early-bind","depth-read","full","three"] {
            if mode=="three" && !software {continue;}
            let direct = true;
            CLEAR_OPTION.with(|k| k.set(mode));
            for (w,h) in [(1024,512),(1366,705)] {
                index+=1;
                println!("{}. {}  {} x {}",index,mode,w,h);
                if index>1 {write!(out,",")?;}
                let handle = window(direct)?;
                MASK_STATS.with(|cell|cell.set((0,0,0)));
                let mut renderer=D3D11Renderer::new(handle.0,&gpu,!direct,fonts(),Arc::new(AtomicBool::new(false)))?;
                let mut reference=D3D11Renderer::new_offscreen(&gpu,fonts())?;
                let dev=renderer.devices.as_mut().context("missing device")?;
                if mode=="three" { dev.is_software=false; }
                if mode=="bounds" { dev.clear_depth_rects=false; }
                let buffers=dev.buffer_count();
                let sparse=dev.clear_depth_rects;
                let dimensions=gpui::size(DevicePixels(w),DevicePixels(h));
                renderer.try_resize(dimensions)?;
                reference.try_resize(dimensions)?;
                let mut partial=0;let mut multi=0;let mut problems=0;let mut worst=0;
                let mut dark=0;let mut alpha=0;let mut held=0;let mut first=-1;
                let mut outside_worst=0; let mut inside_worst=0; let mut outside_first=0;
                let mut inside_first=0; let mut first_dirty=0;
                let mut mismatches=0_u64; let mut partial_area=0_u64;
                let start=Instant::now();
                let clear=[0.0;4];
                let steps=48;
                for step in 0..steps {
                    let scene=make_scene(step,w,h);
                    if mode=="full" {
                        renderer.redrawn.clear();
                        renderer.render_region(&scene,clear,None)?;
                    } else {
                        renderer.render(&scene,clear)?;
                    }
                    partial+=i32::from(!renderer.redrawn.is_empty());
                    multi+=i32::from(renderer.redrawn.len()>1);
                    anyhow::ensure!(!renderer.holds_frame);
                    let actual=renderer.matrix_pixels()?;
                    if !renderer.present()? {held+=1;}
                    reference.render(&scene,clear)?;
                    let desired=reference.matrix_pixels()?;
                    anyhow::ensure!(actual.len()==desired.len() && actual.len()==(w*h*4) as usize);
                    let (changed,black,uncovered)=diff(&actual,&desired);
                    for r in &renderer.redrawn {
                        partial_area+=((r.right-r.left)*(r.bottom-r.top)) as u64;
                    }
                    if changed>0 || uncovered>0 {
                        mismatches |= 1_u64<<step;
                        let mut inside=0u64; let mut outside=0u64;
                        for (i,(a,b)) in actual.chunks_exact(4).zip(desired.chunks_exact(4)).enumerate() {
                            if !a.iter().zip(b).any(|(x,y)| x.abs_diff(*y)>2) {continue;}
                            let x=i as i32%w; let y=i as i32/w;
                            if renderer.redrawn.is_empty() || renderer.redrawn.iter().any(|r|x>=r.left && x<r.right && y>=r.top && y<r.bottom) {inside+=1;} else {outside+=1;}
                        }
                        if first<0 {outside_first=outside;inside_first=inside;first_dirty=renderer.redrawn.len();}
                        inside_worst=inside_worst.max(inside);
                        outside_worst=outside_worst.max(outside);
                        problems+=1;
                        if first<0 {first=step;}
                    }
                    worst=worst.max(changed);
                    dark=dark.max(black);
                    alpha=alpha.max(uncovered);
                }
                let ms=start.elapsed().as_millis();
                let (samples,blocked,leaked)=MASK_STATS.with(|k|k.get());
                write!(out,concat!("{{\"mode\":\"{}\",\"width\":{},\"height\":{},\"buffers\":{},\"sparse\":{},",
                    "\"frames\":{},\"dirty\":{},\"multiple\":{},\"different\":{},\"first\":{},",
                    "\"maxPixels\":{},\"darkPixels\":{},\"alphaPixels\":{},\"held\":{},\"ms\":{},",
                    "\"maxInside\":{},\"maxOutside\":{},\"firstInside\":{},\"firstOutside\":{},",
                    "\"firstRects\":{},\"affected\":{},\"dirtyArea\":{},\"depthSamples\":{},\"blocked\":{},\"leaked\":{}}}"),
                    mode,w,h,buffers,sparse,steps,partial,multi,problems,first,worst,dark,alpha,held,ms,inside_worst,outside_worst,inside_first,outside_first,first_dirty,mismatches,partial_area,samples,blocked,leaked)?;
            }
        }
        write!(out,"]")?;
        Ok(())
    }
}

pub fn compare_regions() -> Result<()> {
    use std::io::Write;
    let exe=std::env::current_exe()?;
    let slug=std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH)?.as_nanos() as u32;
    let leaf=format!("ClearCheck-{:08x}.json",slug);
    let mut report: Vec<u8>=Vec::new();
    let mut file=std::fs::OpenOptions::new().create_new(true).write(true).open(exe.with_file_name(&leaf))?;
    let ok=window_matrix::run(&mut report);
    if ok.is_ok() {
        file.write_all(b"{\"format\":2,\"complete\":true,")?;
        file.write_all(&report)?;
        file.write_all(b"}\n")?;
        println!("Done.  {}",leaf);
    } else {
        file.write_all(b"{\"format\":2,\"complete\":false}\n")?;
        println!("Could not compare all frames.");
    }
    file.flush()?;
    ok
}
