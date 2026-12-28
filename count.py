from pathlib import Path
import sys
root=Path(sys.argv[1])
def change(path, old, new):
 f=root/path
 s=f.read_text()
 assert s.count(old)==1, (old,path)
 f.write_text(s.replace(old,new))
change("stage.rs","                    #[cfg(test)]\n                    PAINTED.set(PAINTED.get() + 1);", """                    damage::qa_primitive(item);
                    #[cfg(test)]
                    PAINTED.set(PAINTED.get() + 1);""")
change("stage/damage.rs","    pub static SHOWS_DAMAGE:", """    static QA_PAINT: std::cell::RefCell<Vec<(u8, Bounds<Pixels>)>> = const { std::cell::RefCell::new(Vec::new()) };
    static QA_ACTIVE: bool = std::env::var_os("TG_MENU_COUNT").is_some_and(|v| v == "1");
    pub static SHOWS_DAMAGE:""")
change("stage/damage.rs","fn place(item:", """pub(super) fn qa_primitive(item: &Item) {
    if !QA_ACTIVE.with(|flag| *flag) || !SHOWS_DAMAGE.get() { return }
    let kind = match &item.shape {
        Shape::Quad(..) => 1,
        Shape::Path(..) => 2,
        Shape::Text(..) => 3,
        Shape::Image(..) => 4,
        Shape::Group(..) => 5,
        Shape::Shadow(..) => 6,
        Shape::Backdrop(..) => 7,
        Shape::Glass(..) => 8,
        Shape::Turned(..) => 9,
        _ => 0,
    };
    let area = drawn(item).unwrap_or(item.clip);
    QA_PAINT.with_borrow_mut(|values| if values.len() < 16384 { values.push((kind, area)) });
}

fn qa_frame(whole: bool, viewport: Bounds<Pixels>, now: &[Bounds<Pixels>], previous: &[Bounds<Pixels>], marks: &[Bounds<Pixels>]) {
    if !QA_ACTIVE.with(|flag| *flag) { return }
    use std::fmt::Write as _;
    let t = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap_or_default().as_micros();
    let mut line = format!("QA-DRAW {} {}", t, u8::from(whole));
    let mut emit = |kind: u8, rect: Bounds<Pixels>| {
        let _ = write!(line, " {},{:.1},{:.1},{:.1},{:.1}", kind, f32::from(rect.origin.x), f32::from(rect.origin.y), f32::from(rect.size.width), f32::from(rect.size.height));
    };
    emit(10, viewport);
    for area in now { emit(11, *area); }
    for area in previous { emit(12, *area); }
    for area in marks { emit(13, *area); }
    QA_PAINT.with_borrow_mut(|values| {
        for (kind, area) in values.drain(..) { emit(kind, area); }
    });
    eprintln!("{}", line);
}

fn place(item:""")
change("stage/damage.rs","            paint(&joined(places.into_iter().chain(before)), PART, window);","""            let marks = joined(places.iter().chain(&before).copied());
            if let Some(frame) = self.frame.as_deref() { qa_frame(false, frame.viewport, &places, &before, &marks); }
            paint(&marks, PART, window);""")
change("stage/damage.rs","            paint(&[frame.viewport], WHOLE, window);","""            qa_frame(true, frame.viewport, &[], &[], &[frame.viewport]);
            paint(&[frame.viewport], WHOLE, window);""")
change("window.rs","fn restage(window: &mut Window, cx: &mut App) {","""fn restage(window: &mut Window, cx: &mut App) {
    static QA_ONCE: std::sync::Once = std::sync::Once::new();
    if stage::SHOWS_DAMAGE.get() {
        QA_ONCE.call_once(|| eprintln!("QA-STAGE active_at_rest={} a11y={}", stage::SHOWS_DAMAGE.get(), window.is_a11y_active()));
    }""")
