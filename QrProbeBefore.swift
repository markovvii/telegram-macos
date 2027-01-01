import Foundation
import LoomApp

func qrProbeCard(_ link: String, ink: QrStudioColor, plane: LoomPixelImage?, scale: CGFloat) -> LoomPixelImage? {
    guard let matrix = qrCodeMatrix(string: link, ecl: "Q") else { return nil }
    return qrStudioCardImage(state: QrStudioCardState(size: CGSize(width: 300, height: 319), ink: ink, username: "durov"), code: QrStudioCode(matrix: matrix), plane: plane, scale: scale)
}

func qrProbeExport(_ card: LoomPixelImage, colors: [QrStudioColor], isGift: Bool, stickers: [LoomPixelImage], size: CGSize, scale: CGFloat) -> LoomPixelImage? {
    let files = stickers.map { QrStudioExportSticker(frames: [$0], period: 0.0) }
    let background: QrStudioExportScene.Background = isGift ? .gift(inner: colors[0], outer: colors[1], symbol: stickers.first, model: files.last)
        : files.isEmpty ? .mesh(colors) : .emoji(colors: colors, stickers: files)
    let screen = CGSize(width: 400, height: 740)
    let scene = QrStudioExportScene(background: background, card: card, screenSize: screen, screenCard: QrStudioPage.card(on: screen, showsUsername: true))
    return qrStudioExportImage(scene, canvas: .screen(size: size, scale: scale))
}
