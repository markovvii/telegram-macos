import Foundation
import InputDataUI
import LoomApp
import LoomCore
import LoomUI
import TelegramUtils

private let qrProbeTrace = LoomMotionPlan("qr.probe", bundle: .module)
private let qrProbePlace = LoomMotionPlan("qr.username", bundle: .module)

func qrProbeCard(_ link: String, ink: QrStudioColor, plane: LoomPixelImage?, scale: CGFloat) -> LoomPixelImage? {
    let code = qrProbeTrace("make", QRCode.matrix(link, level: "Q", scale: System.backingScale))
    let line = qrProbePlace("place", .string("durov"), .double(300.0), .double(319.0), .double(200.0), .double(Double(System.backingScale)))
    guard let shape = code["shape"], let logo = code["logo"] else { return nil }
    return qrStudioCardImage(["ink": .string(ink.hex), "shape": shape, "logo": logo, "line": .record(line)], height: 319.0, plane: plane, scale: scale)
}

func qrProbeExport(_ card: LoomPixelImage, colors: [QrStudioColor], isGift: Bool, stickers: [LoomPixelImage], size: CGSize, scale: CGFloat) -> LoomPixelImage? {
    let screen = CGSize(width: 400, height: 740)
    let scene = QrStudioExportScene(colors: colors, isGift: isGift, stickers: stickers, card: card, screenSize: screen, screenCard: QrStudioPage.card(on: screen, showsUsername: true))
    return qrStudioExportImage(scene, size: size, scale: scale)
}
