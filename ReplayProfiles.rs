#[path = "../app/rust/qr-writer/src/colors.rs"]
mod colors;

fn hex(rgb: colors::Rgb) -> String {
    let [r, g, b] = rgb.map(|channel| (channel.clamp(0.0, 1.0) * 255.0).round() as u8);
    format!("#{r:02x}{g:02x}{b:02x}")
}

fn main() {
    for (id, center, edge) in [(951, 0x55a6ff, 0x1c4fd8), (952, 0xff9a62, 0xd63a5e), (953, 0x7ed957, 0x12805c)] {
        let palette = colors::Palette::profile(center, edge);
        println!("{id} {} {}", hex(palette.ink), palette.colors.map(hex).join(" "));
    }
}
