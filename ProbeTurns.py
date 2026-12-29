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
    static COST: std::cell::RefCell<([u64; 23], std::time::Instant)> =
        std::cell::RefCell::new(([0; 23], std::time::Instant::now()));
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
once("    if (pending.redraw || pending.redraw_alone) && surface::request_redraw() {", """
    bill(12, 1);
    if pending.redraw { bill(13, 1); }
    if pending.redraw_alone { bill(14, 1); }
    if pending.wake.is_some_and(|delay| delay <= 0.02) { bill(15, 1); }
    if pending.pace.is_some() { bill(16, 1); }
    if pending.link.is_some_and(f64::is_finite) { bill(17, 1); }
    if next_look().is_some() { bill(18, 1); }
    if next_turn().is_some() { bill(19, 1); }
    if (pending.redraw || pending.redraw_alone) && surface::request_redraw() {""")
add("fn request_frame(window: &mut Window, cx: &App) {", "bill(20, 1);")
add("fn queue_frame(window: &mut Window, cx: &App) {", "bill(21, 1);")
add("fn stage_frame(bounds: Bounds<Pixels>, window: &mut Window, cx: &mut App) -> Option<stage::Scene> {", "if glass::loom_renderer_is_software() { bill(22, 1); }")
window.write_text(source)

bridge=Path(sys.argv[1]) / "rust/bridge/src/page.rs"
source=bridge.read_text()
prefix="""std::thread_local! {
    static PAGE_OBSERVATIONS: std::cell::RefCell<(std::collections::BTreeMap<u64, [u64; 10]>, std::time::Instant)> =
        std::cell::RefCell::new((std::collections::BTreeMap::new(), std::time::Instant::now()));
}

fn note_page_work(id: u64, read: bool, turns: bool, normal: (bool, f64), minimal: (bool, f64), moving: bool) {
    PAGE_OBSERVATIONS.with_borrow_mut(|(pages, start)| {
        let row = pages.entry(id).or_default();
        let base = if read { 0 } else { 5 };
        row[base] += 1;
        row[base+1] += u64::from(normal.0);
        row[base+2] += u64::from(minimal.0);
        row[base+3] += u64::from(if read { normal.1 != minimal.1 } else { turns });
        row[base+4] += u64::from(moving);
        if start.elapsed().as_secs_f64() >= 1. {
            for (key, entry) in pages.iter() {
                if entry[1] > 0 || entry[6] > 0 || entry[3] > 0 || entry[8] > 0 {
                    eprintln!("PAGE-WORK {} {} {:?}", start.elapsed().as_nanos(), key, entry);
                }
            }
            eprintln!("PAGE-BIN {} {}", start.elapsed().as_nanos(), pages.len());
            pages.clear();
            *start = std::time::Instant::now();
        }
    });
}

"""
once("pub(crate) fn motion(id: u64) -> LoomBridgeAnswer {", prefix+"pub(crate) fn motion(id: u64) -> LoomBridgeAnswer {")
add("        let (moving, due) = live.page.motion_schedule();", "    note_page_work(id, true, false, live.page.schedule_without(false), live.page.schedule_without(true), moving);")
add("    let (moving, due) = live.page.schedule_without(turns);", "note_page_work(id, false, turns, live.page.schedule_without(false), live.page.schedule_without(true), moving);")
if sys.argv[2] == "after":
    once("        let (moving, due) = live.page.motion_schedule();","        let (moving, due) = live.page.schedule_without(true);")
bridge.write_text(source)
