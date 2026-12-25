import LoomCore; import Foundation
import LoomUI; import TelegramTheme; import LoomSignalBridge; import PlatformServices

extension AIAssistantChats {
    public static var tabFooterHeight: CGFloat {
        let floatingAvailable = AIFloatingAssistant.isAvailable
        let floatingShown = AIFloatingAssistant.isShown
        return floatingAvailable && !floatingShown ? 48 : 0
    }

    public static func tabIcons(size: NSSize) -> (normal: LoomPixelImage, selected: LoomPixelImage)? {
        func icon(_ color: PlatformColor) -> LoomPixelImage? { Hosts.current.symbol("sparkles", color: color, size: floor(size.height * 0.62), weight: .medium) }
        guard let normal = icon(theme.colors.text), let selected = icon(theme.colors.accentIcon) else { return nil }
        return (normal, selected)
    }
}
