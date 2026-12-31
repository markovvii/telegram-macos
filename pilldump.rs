use telegram_particles::qr_pill;
fn main() {
    let s = qr_pill::State { issued: 0., pour_from: 0., lifetime: 60. };
    for t in [0.2, 0.45, 5., 30.] {
        for p in qr_pill::timer(s, 200., 24., t) { println!("timer {t} {} {} {} {} {}", p[0], p[1], p[2], p[3], p[5]); }
        let tick = if t < 0.86 { t } else { (t * 20.).floor() / 20. };
        let x = (tick / 0.36_f64).clamp(0., 1.);
        let front = 210. * ((60. - tick) / 60.).min(0.55 * x + 0.45 * x * x);
        let v = ((tick - 0.36) / 0.15).clamp(0., 1.);
        for p in qr_pill::outline(front, 0., 0., 200., 24., tick, 1. - v * v * (3. - 2. * v)) { println!("cut {t} {} {}", p[0], p[1]); }
    }
    for t in [0.05, 0.3] { for p in qr_pill::shatter(0., 200., 0.5, t) { println!("shatter {t} {} {} {} {} {}", p[0], p[1], p[2], p[3], p[5]); } }
}
