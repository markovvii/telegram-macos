        // Private test executable on an isolated runner. Never retain pixels or read desktop contents.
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
            let mut statistics = [-1_i64; 7];
            if qa == "compare" && ready {
                let read = WindowBackgroundAppearance::Opaque;
                let sample = self.read_render_target(read)?;
                // Use the identical prepared scene. Repeating the reference separates unstable
                // content from a persistent difference between partial and full window painting.
                self.render_region(scene, clear_color, None)?;
                let reference = self.read_render_target(read)?;
                self.render_region(scene, clear_color, None)?;
                let again = self.read_render_target(read)?;
                self.redrawn.clear();
                let mut changed = 0_i64;
                let mut strong = 0_i64;
                let mut background = 0_i64;
                let mut unstable = 0_i64;
                let mut dark = 0_i64;
                let mut peak = 0_u8;
                let mut outside = 0_i64;
                let width = self.width as usize;
                for (i, ((a, b), c)) in sample.pixels().iter().zip(reference.pixels()).zip(again.pixels()).enumerate() {
                    let dist = |p: &[u8; 4], q: &[u8; 4]| {
                        p[0].abs_diff(q[0]).max(p[1].abs_diff(q[1])).max(p[2].abs_diff(q[2]))
                    };
                    if dist(b,c) > 2 {
                        unstable += 1;
                        continue
                    }
                    let e = dist(a,b);
                    peak = peak.max(e);
                    if e > 2 {
                        changed += 1;
                    }
                    if e > 32 {
                        strong += 1;
                        let x = (i % width) as i32;
                        let y = (i / width) as i32;
                        if x < damage.bounds.left || x >= damage.bounds.right || y < damage.bounds.top || y >= damage.bounds.bottom {
                            outside += 1;
                        }
                        if a[0].min(a[1]).min(a[2]) > 220 {
                            background += 1;
                        }
                        if a[0].max(a[1]).max(a[2]) < 45 && b[0].max(b[1]).max(b[2]) > 90 {
                            dark += 1;
                        }
                    }
                }
                statistics = [changed, strong, background, unstable, dark, i64::from(peak), outside];
            }
            if let Ok(mut f) = std::fs::OpenOptions::new().create(true).append(true).open(log) {
                let _ = writeln!(f, "{} {} {} {} {} {} {} {} {} {} {} {} {} {} {} {}",
                    self.width, self.height, buffer_count, u8::from(software), u8::from(sparse),
                    u8::from(blank), clipped, u8::from(ready), damage.bounds.area(),
                    statistics[0], statistics[1], statistics[2], statistics[3], statistics[4],
                    statistics[5], statistics[6]);
            }
        }
