from pathlib import Path
import sys
root = Path(sys.argv[1]) / "Devkit/gpui/src/desktop"
window = root / "window.rs"
source = window.read_text()
def once(a,b):
    global source
    assert source.count(a)==1,(a,source.count(a))
    source=source.replace(a,b)
# Same compatibility edits in both libraries. TelegramMessenger/Loom 7991c5ce3 (#6299),
# before the pin had a separate guard for private pages. Keep the standard 30 Hz pace.
once("        let is_plain = !window.is_a11y_active();\n        let is_kept = is_plain && !shown.waits;\n        let steps = is_kept.then(|| stage::Steps::between(&shown.scene, &scene, shown.steps.as_deref(), shown.scale, cx)).flatten();","        let steps = (!shown.waits).then(|| stage::Steps::between(&shown.scene, &scene, shown.steps.as_deref(), shown.scale, cx)).flatten();")
once("        let steps = steps.or_else(|| is_plain.then(|| stage::Steps::whole(&scene, shown.steps.as_deref(), shown.scale, cx)).flatten()).map(Rc::new);","        let steps = steps.or_else(|| stage::Steps::whole(&scene, shown.steps.as_deref(), shown.scale, cx)).map(Rc::new);")
once("        .filter(|s| s.window == window.window_handle() && s.scale == window.scale_factor() && s.viewport == page_size(window) && !window.is_a11y_active())","        .filter(|s| s.window == window.window_handle() && s.scale == window.scale_factor() && s.viewport == page_size(window) && !access::is_behind(window))")
once("                    let is_still = !window.is_a11y_active() && scene.is_still();","                    let is_still = scene.is_still();")
window.write_text(source)
access = root/"access.rs"
source = access.read_text()
once("pub fn withdraw(window:","pub fn is_behind(window: &Window) -> bool {\n    TREE.with_borrow(|tree| tree.active != window.is_a11y_active())\n}\n\npub fn withdraw(window:")
access.write_text(source)
if sys.argv[2] == "after":
    runtime = Path(sys.argv[1]) / "rust/runtime/src/page.rs"
    source = runtime.read_text()
    once("        let wake = self.display.drawing().and_then(|s| if turns { s.wake } else { s.next_wake() });","        let scene = self.display.drawing();\n        let wake = scene.and_then(|s| if turns { s.wake } else { s.next_wake() });\n        let this_frame = |delay| delay <= crate::display::FRAME;")
    once("            || self.display.drawing().is_some_and(|s| s.host_physics_moving())\n            || wake.is_some_and(|delay| delay <= 0.0 || self.surface.renders_frames && delay <= crate::display::FRAME);","            || scene.is_some_and(|s| s.host_physics_moving())\n            || wake.is_some_and(|delay| delay <= 0.)\n            || self.surface.renders_frames && scene.is_some_and(|s| {\n                s.wake.is_some_and(this_frame)\n            });")
    once("            self.display.drawing().and_then(|s| s.next(self.surface.now, turns)),","            scene.and_then(|s| s.next(self.surface.now, turns)),")
    once("        self.schedule_without(false)\n    }","        self.schedule(false)\n    }")
    once("    pub fn schedule_without(&self, turns: bool) -> (bool, f64) {\n        let scene = self.display.drawing();","    pub fn schedule_without(&self, turns: bool) -> (bool, f64) {\n        let (moving, due) = self.schedule(turns);\n        let draws = || self.display.drawing().and_then(|s| s.next_wake()).is_some_and(|delay| delay <= crate::display::FRAME);\n        (moving || !turns && self.surface.renders_frames && draws(), due)\n    }\n\n    fn schedule(&self, turns: bool) -> (bool, f64) {\n        let scene = self.display.drawing();")
    runtime.write_text(source)
    gpui=Path(sys.argv[1])/"rust/render/gpui.rs"
    source=gpui.read_text()
    once("            self.turns = !is_refused && (!turns || !next.is_still());","            self.turns = !is_refused && (!turns || next.frame.as_ref().is_some_and(|f| !f.arcs.is_empty() || !f.cycles.is_empty()));")
    gpui.write_text(source)
