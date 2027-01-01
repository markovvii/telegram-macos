import Foundation
import LoomApp; import LoomCore
import XCTest
@testable import PACKAGE

final class QrProbeTests: QrStudioPictureTestCase {
    private func solid(_ side: Int, _ color: LoomColor) throws -> LoomPixelImage {
        var drawing = qrStudioDrawing(width: side, height: side)
        drawing.fill(drawing.bounds, color)
        return try XCTUnwrap(drawing.image())
    }

    func testExports() throws {
        let out = URL(fileURLWithPath: try XCTUnwrap(ProcessInfo.processInfo.environment["QR_PROBE"]))
        let links = ["https://t.me/telegram", "https://t.me/contact/aB3dE6gH9jK2mN5pQ8rS1tU4vW7xY0zC", "https://t.me/a", "https://t.me/" + String(repeating: "longname", count: 12)]
        let blue = QrStudioPalette.profile(id: 1, center: 0x55a6ff, edge: 0x1c4fd8), red = QrStudioPalette.profile(id: 2, center: 0xff9a62, edge: 0xd63a5e)
        let gift = [QrStudioColor(rgb: 0xc58bff), QrStudioColor(rgb: 0x6a2bd9)]
        let stickers = [try solid(84, .loomSRGB(red: 1, green: 0.8, blue: 0, alpha: 1)), try solid(84, .loomSRGB(red: 0, green: 0.6, blue: 0.3, alpha: 0.8))]
        let looks: [(String, [QrStudioColor], QrStudioColor, Bool, [LoomPixelImage])] = [
            ("blue", blue.colors, blue.ink, false, []), ("red", red.colors, red.ink, false, []),
            ("emoji", blue.colors, blue.ink, false, stickers), ("gift", gift, QrStudioColor.ink(center: gift[0], edge: gift[1]), true, stickers),
        ]
        let canvases: [(String, CGSize, CGFloat)] = [("save", CGSize(width: 360, height: 640), 3), ("share1", CGSize(width: 400, height: 740), 1), ("share2", CGSize(width: 400, height: 740), 2)]
        var timings: [String: Double] = [:]
        for (number, link) in links.enumerated() {
            for (look, colors, ink, isGift, files) in looks {
                for (canvas, size, scale) in canvases where canvas == "save" || number == 0 {
                    for middle in [false, true] {
                        let plane = try middle ? solid(Int(64 * scale), .white) : nil
                        let started = ProcessInfo.processInfo.systemUptime
                        let card = try XCTUnwrap(qrProbeCard(link, ink: ink, plane: plane, scale: scale * 1.5))
                        let image = try XCTUnwrap(qrProbeExport(card, colors: colors, isGift: isGift, stickers: files, size: size, scale: scale))
                        let name = "\(number)-\(look)-\(canvas)-\(middle ? "picture" : "plain")"
                        timings[name] = ProcessInfo.processInfo.systemUptime - started
                        try XCTUnwrap(image.qrStudioTestBytes).write(to: out.appendingPathComponent("\(name).\(image.width)x\(image.height).\(image.bytesPerRow).raw"))
                    }
                }
            }
        }
        XCTAssertEqual(timings.count, 48)
        try JSONEncoder().encode(timings).write(to: out.appendingPathComponent("elapsed.json"))
        try Data(links.joined(separator: "\n").utf8).write(to: out.appendingPathComponent("links.txt"))
    }
}
