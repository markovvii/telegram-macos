from pathlib import Path
import sys
root = Path(sys.argv[1]) / "Devkit/gpui/src/desktop"
window = root / "window.rs"
source = window.read_text()
def once(a,b):
    global source
    assert source.count(a)==1,(a,source.count(a))
    source=source.replace(a,b)
once("const SOFTWARE_PACE: f64 = 1. / 30.;","const SOFTWARE_PACE: f64 = 1. / 60.;")
window.write_text(source)
if sys.argv[2] == "after":
    runtime = Path(sys.argv[1]) / "rust/runtime/src/page.rs"
    source = runtime.read_text()
    once("        let wake = self.display.drawing().and_then(|s| if turns { s.wake } else { s.next_wake() });","        let scene = self.display.drawing();\n        let wake = scene.and_then(|s| if turns { s.wake } else { s.next_wake() });\n        let this_frame = |delay| delay <= crate::display::FRAME;")
    once("            || self.display.drawing().is_some_and(|s| s.host_physics_moving())\n            || wake.is_some_and(|delay| delay <= 0.0 || self.surface.renders_frames && delay <= crate::display::FRAME);","            || scene.is_some_and(|s| s.host_physics_moving())\n            || wake.is_some_and(|delay| delay <= 0.)\n            || self.surface.renders_frames && scene.is_some_and(|s| {\n                s.wake.is_some_and(this_frame)\n            });")
    once("            self.display.drawing().and_then(|s| s.next(self.surface.now, turns)),","            scene.and_then(|s| s.next(self.surface.now, turns)),")
    runtime.write_text(source)
