import Foundation
import LoomCore
import LoomUI

#if !os(macOS)
extension LoomColorSpace {
    static let displayP3 = "kCGColorSpaceDisplayP3"
}

extension LoomPixelImage {
    var colorSpace: LoomColorSpace? { nil }
}
#endif

extension AIDuckRemote.Configuration {
    init(width: Int, height: Int, colorSpace: LoomColorSpace?) {
        self.init(width: width, height: height, space: AIDuckRemote.wireSpace(colorSpace), target: colorSpace)
    }
}

extension AIDuckRemote {
    static func wireSpace(_ colorSpace: LoomColorSpace?) -> DuckWire.ColorSpace {
        return colorSpace?.name == LoomColorSpace.displayP3 ? .displayP3 : .sRGB
    }

    static func sameSpace(_ lhs: LoomColorSpace, _ rhs: LoomColorSpace) -> Bool {
        return lhs == rhs || (lhs.name != nil && lhs.name == rhs.name)
    }

    static func cgSpace(_ space: DuckWire.ColorSpace) -> LoomColorSpace? {
        return LoomColorSpace(name: space == .displayP3 ? LoomColorSpace.displayP3 : LoomColorSpace.sRGB)
    }

    static func makeImage(_ pixels: AIDuckPixels, target: LoomColorSpace?) -> LoomPixelImage? {
        guard let source = cgSpace(pixels.space), let image = makeImage(pixels, space: source) else {
            return nil
        }
        guard let target, !sameSpace(source, target) else {
            return image
        }
        var picture = LoomPictureDrawing(size: image.pixelSize, space: target)
        picture.draw(image, in: picture.bounds, quality: .none, blend: .copy)
        return picture.image() ?? image
    }

    private static func makeImage(_ pixels: AIDuckPixels, space: LoomColorSpace) -> LoomPixelImage? {
        LoomBitmap.image([UInt8](pixels.premultipliedBGRA), width: pixels.width, height: pixels.height, bytesPerRow: pixels.width * 4, space: space)
    }
}
