        // Synthetic sessions only. All copies stay in memory. Emit aggregate counts and flags.
        let qa = std::env::var("LOOM_DRAW_CHECK").unwrap_or_default();
        let log = std::env::var_os("LOOM_DRAW_SUMMARY");
        let blank = damage.bounds.is_empty();
        let result = if qa == "full" {
            self.render_region(scene, clear_color, None)
        } else if blank {
            Ok(())
        } else {
            self.render_region(scene, clear_color, Some(&damage))
        };
        if let Some(log) = log.filter(|_| !qa.is_empty()) {
            use std::io::Write;
            let software = self.devices.as_ref().is_some_and(|d| d.is_software);
            let clipped = self.redrawn.len();
            let ready = result.is_ok() && !self.holds_frame && !self.effects.incomplete();
            let sparse = self.supports_sparse_damage();
            let width = self.width as usize;
            let mut statistics = [-1_i64; 12];
            if qa != "measure" && ready {
                let pixels = self.qa_bgra()?;
                let mut dark = 0_i64;
                let mut alpha = 0_i64;
                let mut edges = 0_i64;
                let mut last = 0;
                for (i,p) in pixels.chunks_exact(4).enumerate() {
                    let light = (i32::from(p[0])+2*i32::from(p[1])+i32::from(p[2]))/4;
                    dark += i64::from(light < 45 && p[3] > 220);
                    alpha += i64::from(p[3] < 128);
                    if (light - last).abs() > 60 && i % width != 0 { edges += 1; }
                    last = light;
                }
                statistics[7..10].copy_from_slice(&[dark,alpha,edges]);
                if qa == "compare" {
                    // Render references into an independent texture. Do not repair the window
                    // or clear its dirty rect list. The original Present1 must get the partial draw.
                    let off = DirectXResources::new(self.devices.as_ref().context("missing device")?,
                        self.width, self.height, RenderTargetKind::Offscreen)?;
                    let window = self.resources.replace(off);
                    let original_holds = self.holds_frame;
                    let reference = (|| -> Result<(Vec<u8>, Vec<u8>)> {
                        self.render_region(scene, clear_color, None)?;
                        anyhow::ensure!(!self.holds_frame && !self.effects.incomplete(), "incomplete reference");
                        let reference = self.qa_bgra()?;
                        self.render_region(scene, clear_color, None)?;
                        anyhow::ensure!(!self.holds_frame && !self.effects.incomplete(), "incomplete repetition");
                        Ok((reference,self.qa_bgra()?))
                    })();
                    self.resources = window;
                    self.holds_frame = original_holds;
                    let (reference,again) = reference?;
                    anyhow::ensure!(pixels.len()==reference.len() && again.len()==pixels.len()
                        && self.redrawn.len()==clipped, "frame changed during comparison");
                    let mut changed = 0_i64;
                    let mut strong = 0_i64;
                    let mut white = 0_i64;
                    let mut unstable = 0_i64;
                    let mut black = 0_i64;
                    let mut peak = 0_u8;
                    let mut outside = 0_i64;
                    let mut wrong_alpha = 0_i64;
                    let mut unsent = 0_i64;
                    std::thread_local! {
                        static REFERENCE: std::cell::RefCell<(usize,Vec<u8>)> =
                            const { std::cell::RefCell::new((0,Vec::new())) };
                    }
                    REFERENCE.with(|last| {
                        let mut last = last.borrow_mut();
                        let usable = last.0 == width && last.1.len()==pixels.len();
                        let dist = |p:&[u8], q:&[u8]| {
                            p[0].abs_diff(q[0]).max(p[1].abs_diff(q[1])).max(p[2].abs_diff(q[2]))
                        };
                        for (i, ((a,b),c)) in pixels.chunks_exact(4).zip(reference.chunks_exact(4)).zip(again.chunks_exact(4)).enumerate() {
                            if dist(b,c) > 2 || b[3].abs_diff(c[3]) > 2 {
                                unstable += 1;
                                continue;
                            }
                            let e = dist(a,b);
                            peak = peak.max(e);
                            if e > 2 { changed += 1; }
                            if a[3].abs_diff(b[3]) > 2 { wrong_alpha += 1; }
                            let missed = || {
                                if self.redrawn.is_empty() { return false; }
                                let x = (i % width) as i32;
                                let y = (i / width) as i32;
                                !self.redrawn.iter().any(|r| r.left<=x && x<r.right && r.top<=y && y<r.bottom)
                            };
                            if e > 32 {
                                strong += 1;
                                if missed() { outside += 1; }
                                if a[0].min(a[1]).min(a[2]) > 220 { white += 1; }
                                if a[0].max(a[1]).max(a[2]) < 45 && b[0].max(b[1]).max(b[2]) > 90 { black += 1; }
                            }
                            if usable && !self.redrawn.is_empty() {
                                let prev = &last.1[(i*4)..(i*4+4)];
                                if (dist(prev,b)>2 || prev[3].abs_diff(b[3])>2) && missed() { unsent += 1; }
                            }
                        }
                        *last = (width,reference);
                    });
                    statistics[..7].copy_from_slice(&[changed,strong,white,unstable,black,i64::from(peak),outside]);
                    statistics[10] = wrong_alpha;
                    statistics[11] = unsent;
                }
            }
            if let Ok(mut f) = std::fs::OpenOptions::new().create(true).append(true).open(log) {
                let row = [i64::from(self.width),i64::from(self.height),buffer_count as i64,i64::from(software),
                    i64::from(sparse),i64::from(blank),clipped as i64,i64::from(ready),damage.bounds.area() as i64];
                let items = [scene.quads.len() as i64, scene.monochrome_sprites.len() as i64,
                    scene.subpixel_sprites.len() as i64, scene.polychrome_sprites.len() as i64,
                    scene.customs.len() as i64, i64::from(self.target.uses_direct_composition())];
                let line = row.iter().chain(statistics.iter()).chain(items.iter()).map(|x|x.to_string()).collect::<Vec<_>>().join(" ");
                let _ = writeln!(f,"{line}");
            }
        }
