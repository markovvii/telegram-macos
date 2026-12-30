#[path="SessionTimings.rs"]
mod timing;
fn main() {
    let count: u64=std::env::args().nth(1).expect("n").parse().unwrap();
    for _ in 0..count {
        timing::enter(0);
        timing::enter(1);
        timing::enter(2);
        timing::leave();
        timing::leave();
        timing::enter(3);
        timing::point(|v| {v[10]=1366;v[11]=768;v[12]=2;v[15]=4;v[16]=95;v[17]=83;});
        timing::enter(6);
        let t=timing::tick();
        timing::point(|v| {v[19]=1;v[20]=2;v[21]=0;v[24]=t;v[25]=timing::tick();});
        timing::leave();
        timing::leave();
        timing::leave();
    }
}