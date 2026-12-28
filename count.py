"""Inject a Show Redraws probe. Use --check to try all substitutions in memory.

QA-DRAW keeps count.py's format. Entries 0..9 give nonempty masked bounds
at shape paint dispatch. These are CPU calls, not exact GPU pixel coverage.
QA-ART has the same timestamp and separate kind,id,x,y,w,h tuples for
small paths and images. An ID identifies a resource within this process.
"""
import argparse
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("root", type=Path)
parser.add_argument("--check", action="store_true")
args = parser.parse_args()
sources = {}


def change(name, old, new):
    path = args.root / name
    src = sources[path] if path in sources else path.read_text()
    if src.count(old) != 1:
        raise ValueError(f"{path}: expected one occurrence of {old[:80]!r}")
    sources[path] = src.replace(old, new)


# Shape::paint runs inside every hidden::around strip and again for the
# actual children of Shape::Masked. Cycling paths bypass it directly.
change("stage.rs", """        match self {
            Shape::Masked(shape, bands) => {
                let clip = window.content_mask().bounds;""", """        damage::qa_primitive(self, window);
        match self {
            Shape::Masked(shape, bands) => {
                let clip = window.content_mask().bounds;""")
change("stage.rs", """=> outline.paint(&Fill::Solid(color), stops, window),""", """=> {
                            damage::qa_primitive(&item.shape, window);
                            outline.paint(&Fill::Solid(color), stops, window)
                        },""")
change("stage/damage.rs", "    pub static SHOWS_DAMAGE:", """    static QA_PAINT: std::cell::RefCell<Vec<(u8, Bounds<Pixels>, Option<u64>)>> = const { std::cell::RefCell::new(Vec::new()) };
    static QA_ACTIVE: bool = std::env::var_os("TG_MENU_COUNT").is_some_and(|v| v == "1");
    pub static SHOWS_DAMAGE:""")
change("stage/damage.rs", "fn place(item:", """pub(super) fn qa_primitive(shape: &Shape, window: &mut Window) {
    if !QA_ACTIVE.with(|flag| *flag) || !SHOWS_DAMAGE.get() { return }
    let scale = window.scale_factor();
    let mask = window.content_mask().bounds;
    let snapped = |bounds| super::settled(super::keep_thin(bounds, scale), scale);
    let (kind, area, key) = match shape {
        Shape::Masked(..) => return,
        Shape::Quad(bounds, ..) => (1, snapped(*bounds), None),
        Shape::Path(outline, _) => (2, outline.area, Some(outline.key)),
        Shape::Text(id, line, x, baseline, s, ..) => {
            let Some(area) = super::text::block(*id).and_then(|block| block.area(*line as usize, *x, *baseline, *s)) else { return };
            (3, area, None)
        }
        Shape::Image(draw) => (4, super::settled(draw.bounds, scale).intersect(&super::settled(draw.image, scale)), Some(draw.data.id.0 as u64)),
        Shape::Group(_, bounds) => (5, *bounds, None),
        Shape::Shadow(bounds, _, shadow) => {
            let area = if shadow.inset { super::settled(*bounds, scale) } else {
                (*bounds + shadow.offset).dilate(shadow.spread_radius + shadow.blur_radius * crate::desktop::blur::REACH)
            };
            (6, area, None)
        }
        Shape::Backdrop(backdrop) => (7, backdrop.bounds, None),
        Shape::Glass(glass) => (8, glass.painted(scale).unwrap_or(mask), None),
        Shape::Turned(turned) => (9, turned.bounds(), None),
        Shape::Pattern(pattern) => (0, pattern.bounds, None),
        Shape::Blend(_, bounds, ..) => (0, super::keep_thin(*bounds, scale), None),
        Shape::Specks(specks) => {
            let Some(area) = specks.iter().map(|s| snapped(s.bounds()).intersect(&mask))
                .filter(|b| !b.is_empty()).reduce(|a, b| a.union(&b)) else { return };
            (0, area, None)
        }
    };
    let area = area.intersect(&mask);
    if !area.is_empty() {
        QA_PAINT.with_borrow_mut(|values| values.push((kind, area, key)));
    }
}

fn qa_frame(whole: bool, viewport: Bounds<Pixels>, now: &[Bounds<Pixels>], previous: &[Bounds<Pixels>], marks: &[Bounds<Pixels>]) {
    if !QA_ACTIVE.with(|flag| *flag) { return }
    use std::fmt::Write as _;
    let t = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap_or_default().as_micros();
    let mut line = format!("QA-DRAW {} {}", t, u8::from(whole));
    let mut art = String::new();
    let coords = |line: &mut String, rect: Bounds<Pixels>| {
        let _ = write!(line, ",{:.1},{:.1},{:.1},{:.1}", f32::from(rect.origin.x), f32::from(rect.origin.y), f32::from(rect.size.width), f32::from(rect.size.height));
    };
    let mut emit = |kind: u8, rect: Bounds<Pixels>| {
        let _ = write!(line, " {}", kind);
        coords(&mut line, rect);
    };
    emit(10, viewport);
    for area in now { emit(11, *area); }
    for area in previous { emit(12, *area); }
    for area in marks { emit(13, *area); }
    QA_PAINT.with_borrow_mut(|values| {
        for (kind, area, key) in values.drain(..) {
            emit(kind, area);
            if let Some(id) = key.filter(|_| area.size.width <= px(64.) && area.size.height <= px(64.)) {
                let _ = write!(art, " {},{}", kind, id);
                coords(&mut art, area);
            }
        }
    });
    eprintln!("{}", line);
    if !art.is_empty() { eprintln!("QA-ART {}{}", t, art); }
}

fn place(item:""")
if 'places.chain(moved).chain(before)' in sources[args.root / 'stage/damage.rs']:
    change("stage/damage.rs", "            paint(&joined(places.chain(moved).chain(before)), PART, window);", """            let now: Vec<_> = places.chain(moved).collect();
            let marks = joined(now.iter().chain(&before).copied());
            if let Some(frame) = self.frame.as_deref() { qa_frame(false, frame.viewport, &now, &before, &marks); }
            paint(&marks, PART, window);""")
else:
    change("stage/damage.rs", "            paint(&joined(places.into_iter().chain(before)), PART, window);", """            let marks = joined(places.iter().chain(&before).copied());
            if let Some(frame) = self.frame.as_deref() { qa_frame(false, frame.viewport, &places, &before, &marks); }
            paint(&marks, PART, window);""")
change("stage/damage.rs", "            paint(&[frame.viewport], WHOLE, window);", """            qa_frame(true, frame.viewport, &[], &[], &[frame.viewport]);
            paint(&[frame.viewport], WHOLE, window);""")
change("window.rs", "fn restage(window: &mut Window, cx: &mut App) {", """fn restage(window: &mut Window, cx: &mut App) {
    if stage::SHOWS_DAMAGE.get() {
        thread_local! { static QA_A11Y: std::cell::Cell<Option<bool>> = const { std::cell::Cell::new(None) }; }
        let active = window.is_a11y_active();
        if QA_A11Y.replace(Some(active)) != Some(active) {
            eprintln!("QA-STAGE active_at_rest=true a11y={}", active);
        }
    }""")

for path, src in sources.items():
    if args.check:
        print(f"OK {path}")
    else:
        path.write_text(src)
