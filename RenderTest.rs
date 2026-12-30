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

    use windows::Win32::Graphics::Direct3D11::{
        ID3D11Query,D3D11_QUERY, D3D11_QUERY_DESC, D3D11_QUERY_TIMESTAMP,
        D3D11_QUERY_TIMESTAMP_DISJOINT,D3D11_QUERY_DATA_TIMESTAMP_DISJOINT,
    };

    // All queries are created on the renderer device. Read results only after End.
    fn query(device: &ID3D11Device, kind:D3D11_QUERY)->Result<ID3D11Query>{
        let mut opt=None;
        // SAFETY: desc and opt live for the complete call.
        unsafe {device.CreateQuery(&D3D11_QUERY_DESC{Query:kind,MiscFlags:0},Some(&mut opt))?;}
        opt.context("no query")
    }

    fn result<T:Default>(ctx:&ID3D11DeviceContext, q:&ID3D11Query)->Result<T>{
        let mut value=T::default();
        let started=Instant::now();
        loop {
            // SAFETY: the two call sites use the result struct matching the query kind.
            // Test for S_OK explicitly, because windows::Result also accepts S_FALSE.
            let hr=unsafe{(ctx.vtable().GetData)(ctx.as_raw(),q.as_raw(),
                std::ptr::addr_of_mut!(value).cast(),std::mem::size_of::<T>() as u32,0)};
            if hr==S_OK {return Ok(value);}
            hr.ok()?;
            anyhow::ensure!(started.elapsed().as_millis()<1200);
            std::thread::sleep(std::time::Duration::from_millis(1));
        }
    }

    struct Times {
        freq: ID3D11Query, start: ID3D11Query, stop: ID3D11Query,
    }
    impl Times {
        fn create(dev: &ID3D11Device)->Result<Self>{
            Ok(Self{freq:query(dev,D3D11_QUERY_TIMESTAMP_DISJOINT)?,start:query(dev,D3D11_QUERY_TIMESTAMP)?,stop:query(dev,D3D11_QUERY_TIMESTAMP)?})
        }
        fn begin(&self,ctx:&ID3D11DeviceContext){
            // SAFETY: this immediate context owns the queries.
            unsafe {ctx.Begin(&self.freq);ctx.End(&self.start);}
        }
        fn end(&self,ctx:&ID3D11DeviceContext){
            // SAFETY: end each opened range in command order.
            unsafe {ctx.End(&self.stop);ctx.End(&self.freq);}
        }
        fn ns(&self,ctx:&ID3D11DeviceContext)->Result<u64>{
            let f:D3D11_QUERY_DATA_TIMESTAMP_DISJOINT=result(ctx,&self.freq)?;
            anyhow::ensure!(!f.Disjoint.as_bool() && f.Frequency>0);
            let start:u64=result(ctx,&self.start)?;
            let end:u64=result(ctx,&self.stop)?;
            anyhow::ensure!(end>=start);
            Ok((((end-start) as u128 * 1_000_000_000) / f.Frequency as u128) as u64)
        }
    }

    fn scene_at(s:&str, step:i32,w:i32,h:i32)->Scene{
        if s=="app" || s=="resize" { return make_scene(step % 48,w,h); }
        let mut scene=Scene::default();
        let mut put=|x,y,d,e,color|{scene.insert_primitive(rect_shape(x,y,d,e,color));};
        let alt=if (step/3)%2==0{gpui::red()}else{gpui::blue()};
        if s=="regression" {
            put(0,0,1024,512,gpui::black());
            put(53,0,315,512,gpui::white());
            put(113,210,111,8,gpui::green());
            put(510,291,237,19,gpui::green());
            put(64,8,288,36,alt);
            put(538,73,316,177,alt);
            put(940,469,63,25,alt);
        } else {
            let ink:Hsla=gpui::rgb(0x243241).into();
            let surface:Hsla=gpui::rgb(0xd9e8ef).into();
            let offset=if s=="scroll" {step%24}else{0};
            let phase=(step/3)%4;
            put(0,0,w,h,if s=="mixed" && (step/6)%2==0 {ink}else{surface});
            put(0,0,w/3,h,gpui::white());
            put(w/3,0,w-w/3,51,ink);
            for row in 0..(h/52) {
                let y=26+row*52;
                put(12,y-offset,37,35,ink);
                for k in 0..29 {put(55+7*k,y+4+(k%4)-offset,4,8,ink);}
                put(55,y+20-offset,51+row%7*29,5,surface);
                put(w/3+72,y,398,41,gpui::white());
                put(w/3+94,y+17,179,6,ink);
            }
            match s {
                "corner" => {put(0,0,17,13,alt);put(w-19,h-13,19,13,alt);},
                "stack" => for k in 0..12 {put(12+ k*(w-52)/12,23+((k*131)%(h-57)),22,17,alt);},
                "narrow" => {put(63,72,17,17,alt);put(313,180,13,7,alt);},
                "single" | "scroll" => put(95,65,21,17,alt),
                "mixed" => {
                    put(75,77,21,13,alt);
                    put(w-101,h-84,37,19,if phase==0 {gpui::white()}else{ink});
                },
                _=>unreachable!(),
            }
        }
        scene.finish();
        scene
    }

    fn size_at(label:&str,step:i32)->(i32,i32){
        match label{
            "regression"=>(1024,512),
            "resize" if step/8%3==1 =>(1002,509),
            "resize" if step/8%3==2 =>(1127,614),
            "stack"=>(1920,1080),
            _=>(1366,705),
        }
    }
    fn set_path(r:&mut D3D11Renderer, mode:&'static str)->Result<()> {
        let dev=r.devices.as_mut().context("missing device")?;
        dev.is_software=false;
        if mode=="bounds" {dev.clear_depth_rects=false;}
        CLEAR_OPTION.with(|k|k.set(mode));
        Ok(())
    }

    fn verify(gpu:&DirectXDevices,out:&mut dyn Write)->Result<()> {
        let mut index=0;
        for label in ["app","corner","regression","mixed","stack","single","narrow","scroll","resize"] {
            for mode in ["baseline","fixed","bounds","readback"] {
                if mode=="readback" && !matches!(label,"app"|"corner"|"regression"|"mixed") {continue;}
                index+=1;
                println!("{}. {} / {}",index,label,mode);
                if index>1 {write!(out,",")?;}
                MASK_STATS.with(|cell|cell.set((0,0,0)));
                let handle=window(label!="regression")?;
                let mut renderer=D3D11Renderer::new(handle.0,gpu,label=="regression",fonts(),Arc::new(AtomicBool::new(false)))?;
                let mut reference=D3D11Renderer::new_offscreen(gpu,fonts())?;
                set_path(&mut renderer,mode)?;
                let clear=[0.0,0.0,0.0,if label=="regression"{1.0}else{0.0}];
                let steps=match label {"app"|"resize"=>48,"regression"=>4,"stack"=>12,_=>18};
                let (mut different,mut worst,mut multiple,mut exact,mut touched,mut next)=(0,0,0,0,0,0);
                let mut first=-1;
                for i in 0..steps{
                    let (w,h)=size_at(label,i);
                    let dimensions=gpui::size(DevicePixels(w),DevicePixels(h));
                    renderer.try_resize(dimensions)?;
                    reference.try_resize(dimensions)?;
                    let scene=scene_at(label,i,w,h);
                    renderer.render(&scene,clear)?;
                    anyhow::ensure!(!renderer.holds_frame);
                    let actual=renderer.matrix_pixels()?;
                    if !renderer.present()?{next+=1;}
                    reference.render(&scene,clear)?;
                    let desired=reference.matrix_pixels()?;
                    anyhow::ensure!(actual.len()==desired.len()&&actual.len()==w as usize*h as usize*4);
                    let (wrong,_,alpha)=diff(&actual,&desired);
                    let count=wrong.max(alpha);
                    if count>0 {different+=1;worst=worst.max(count);if first<0 {first=i;}}
                    if actual!=desired {exact+=1;}
                    if renderer.redrawn.len()>1 {multiple+=1;}
                    touched=renderer.redrawn.len().max(touched);
                }
                let (samples,blocked,leaked)=MASK_STATS.with(|cell|cell.get());
                write!(out,concat!("{{\"scene\":\"{}\",\"mode\":\"{}\",\"frames\":{},\"different\":{},\"anyDelta\":{},",
                    "\"first\":{},\"maxMismatch\":{},\"multiple\":{},\"maxRects\":{},\"held\":{},",
                    "\"depthSamples\":{},\"blocked\":{},\"leaked\":{}}}"),
                    label,mode,steps,different,exact,first,worst,multiple,touched,next,samples,blocked,leaked)?;
            }
        }
        Ok(())
    }

    fn run_samples(gpu:&DirectXDevices, out:&mut dyn Write, accelerated:bool) -> Result<()> {
        let count:usize=if accelerated {48}else{18};
        let samples: Vec<Times>=(0..count).map(|_|Times::create(&gpu.device)).collect::<Result<Vec<_>>>().unwrap_or_default();
        let ctx=&gpu.device_context;
        let mut index=0;
        for label in ["corner","app","single","narrow","scroll","stack"] {
            let (w,h)=size_at(label,0);
            let frames:Vec<_>=(0..(count+9)).map(|k|scene_at(label,k as i32,w,h)).collect();
            for cycle in 0..if accelerated {4}else{2} {
                let modes=match cycle{
                    0=>["baseline","fixed","bounds"],
                    1=>["bounds","fixed","baseline"],
                    2=>["fixed","baseline","bounds"],
                    _=>["bounds","baseline","fixed"],
                };
                for mode in modes {
                    let handle=window(true)?;
                    let mut renderer=D3D11Renderer::new(handle.0,gpu,false,fonts(),Arc::new(AtomicBool::new(false)))?;
                    set_path(&mut renderer,mode)?;
                    renderer.try_resize(gpui::size(DevicePixels(w),DevicePixels(h)))?;
                    for scene in frames.iter().take(9) {
                        renderer.render(scene,[0.0;4])?;
                        renderer.present()?;
                    }
                    // Warm-up and final synchronization are excluded from per-frame CPU timings.
                    let mut cpu=Vec::with_capacity(count);
                    let mut post=Vec::with_capacity(count);
                    let (mut sparse,mut area,mut held)=(0,0u64,0);
                    let start=Instant::now();
                    for (n,scene) in frames.iter().skip(9).enumerate() {
                        if let Some(q)=samples.get(n) {q.begin(ctx);}
                        let t=Instant::now();
                        renderer.render(scene,[0.0;4])?;
                        cpu.push(t.elapsed().as_nanos() as u64);
                        if let Some(q)=samples.get(n) {q.end(ctx);}
                        let t=Instant::now();
                        if !renderer.present()? {held+=1;}
                        post.push(t.elapsed().as_nanos() as u64);
                        if renderer.redrawn.len()>1 {sparse+=1;}
                        if renderer.redrawn.is_empty(){area+=w as u64*h as u64;} else {
                            for rect in &renderer.redrawn{
                                area+=((rect.right-rect.left)*(rect.bottom-rect.top)) as u64;
                            }
                        }
                    }
                    let wall=start.elapsed().as_nanos() as u64;
                    // SAFETY: this is the same immediate context used to submit all measured draws.
                    unsafe {ctx.Flush();}
                    let mut times=Vec::with_capacity(samples.len());
                    for q in &samples{
                        let ns=q.ns(ctx).unwrap_or(0);
                        times.push(ns);
                        if ns==0 && times.len()>=4 && times.iter().all(|n|*n==0){break;}
                    }
                    if index>0 {write!(out,",")?;}
                    write!(out,concat!("{{\"scene\":\"{}\",\"mode\":\"{}\",\"run\":{},\"frames\":{},\"sparse\":{},",
                        "\"area\":{},\"held\":{},\"wall_ns\":{},\"cpu_ns\":{:?},\"present_ns\":{:?},\"gpu_ns\":{:?}}}"),
                        label,mode,cycle,count,sparse,area,held,wall,cpu,post,times)?;
                    index+=1;
                }
            }
            println!("Timing series done: {}",label);
        }
        Ok(())
    }

    pub(super) fn run(out: &mut dyn Write) -> Result<()> {
        let gpu = DirectXDevices::new()?;
        // SAFETY: get the description of this renderer's own DXGI adapter.
        let software=is_software_adapter(&unsafe {gpu.adapter.GetDesc1()?});
        write!(out,"\"software\":{},\"depthClear\":{},\"checks\":[",software,supports_depth_clear_view(&gpu.device))?;
        verify(&gpu,out)?;
        write!(out,"],\"timings\":[")?;
        run_samples(&gpu,out,!software)?;
        write!(out,"]")?;
        Ok(())
    }
}

pub fn compare_regions() -> Result<()> {
    use std::io::Write;
    let exe=std::env::current_exe()?;
    let slug=std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH)?.as_nanos() as u32;
    let leaf=format!("RenderTest-{:08x}.json",slug);
    let mut report: Vec<u8>=Vec::new();
    let mut file=std::fs::OpenOptions::new().create_new(true).write(true).open(exe.with_file_name(&leaf))?;
    let ok=window_matrix::run(&mut report);
    if ok.is_ok() {
        file.write_all(b"{\"format\":3,\"complete\":true,")?;
        file.write_all(&report)?;
        file.write_all(b"}\n")?;
        println!("Done.  {}",leaf);
    } else {
        file.write_all(b"{\"format\":3,\"complete\":false}\n")?;
        println!("Could not compare all frames.");
    }
    file.flush()?;
    ok
}
