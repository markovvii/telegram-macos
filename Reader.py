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
