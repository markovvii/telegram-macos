        let qa_index = swap_chain.cast::<windows::Win32::Graphics::Dxgi::IDXGISwapChain3>().ok();
        let index = || qa_index.as_ref().map(|s| unsafe { s.GetCurrentBackBufferIndex() as i64 }).unwrap_or(-1);
        let before = index();
        let result = unsafe { swap_chain.Present1(0, DXGI_PRESENT(0), &parameters) };
        let after = index();
        if let Some(log) = std::env::var_os("LOOM_SHOW_COUNTS") {
            use std::io::Write;
            if let Ok(mut f) = std::fs::OpenOptions::new().create(true).append(true).open(log) {
                let _ = writeln!(f, "{} {} {} {} {} {}", self.width,self.height,before,after,parameters.DirtyRectsCount,result.0);
            }
        }
