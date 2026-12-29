from pathlib import Path
import sys
root = Path(sys.argv[1]) / "Devkit/gpui/src/desktop"
window = root / "window.rs"
source = window.read_text()
def once(a,b):
    global source
    assert source.count(a)==1,(a,source.count(a))
    source=source.replace(a,b)
once("fn stage_frame(bounds:", """
std::thread_local! {
    static COST: std::cell::RefCell<([u64; 12], std::time::Instant)> =
        std::cell::RefCell::new(([0; 12], std::time::Instant::now()));
}

fn bill(index: usize, amount: u64) {
    COST.with_borrow_mut(|(values, start)| {
        values[index] += amount;
        if start.elapsed().as_secs_f64() >= 1. {
            eprintln!("STAGE-COST {} {:?}", start.elapsed().as_nanos(), values);
            *start = std::time::Instant::now();
            values.fill(0);
        }
    });
}

fn stage_frame(bounds:""")
def add(lead,extra):
    once(lead,lead+"\n    "+extra)
add("fn advance(window: &mut Window, cx: &mut App) {", "bill(0, 1);")
add("fn turn_scene(window: &mut Window, cx: &mut App) {", "bill(1, 1);\n    if window.is_a11y_active() { bill(2, 1); }")
add("fn restage(window: &mut Window, cx: &mut App) {", "bill(3, 1);")
add("fn stage_frame(bounds: Bounds<Pixels>, window: &mut Window, cx: &mut App) -> Option<stage::Scene> {","bill(4, 1);\n    let measurement = std::time::Instant::now();")
add("stage::sweep(cx, window);\n    }\n    let scene = stage::end();", "bill(5, measurement.elapsed().as_nanos() as u64);")
hook="            (hooks.frame)(w, h, window.scale_factor(), time);"
once(hook,"            let swift_time = std::time::Instant::now();\n"+hook+"\n            bill(6, swift_time.elapsed().as_nanos() as u64);")
add("let Some(scene) = stage::turn_parts(&shown.scene, time, cx, window) else { return restage(window, cx) };","bill(7, 1);\n    if window.is_a11y_active() { bill(8, 1); }")
add("if scene.looks_like(&shown.scene) && !shown.waits && !field::moved() && !access::changed() {","    bill(9, 1);")
add("let is_plain = !window.is_a11y_active();", "    bill(10, 1);")
add("let _stage = stages::enter(stages::Stage::Frame);","if window.is_a11y_active() { bill(11, 1); }")
window.write_text(source)
