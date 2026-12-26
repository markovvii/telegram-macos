import Foundation
import InputDataUI
import LoomCore
import LoomUI
import TelegramTheme
import PlatformServices; import Colors

enum StoryVolumeLoomMenu {
    static let name = "volume"
    private static var active: LoomMenuPresenter?

    static func show(volume: Float, event: PlatformInputEvent, for anchor: PlatformHost, change: @escaping (Float) -> Void) {
        let colors = PresentationTheme.current.colors
        guard let window = anchor.hostWindow, event.hostWindow === window, !LoomMenuPresenter.isShown,
              let document = try? LoomScreenSource.bundled(id: "stories.viewer-volume", bundle: .module).bundledDocument(),
              var context = InputDataUIHooks.shared.loomEnvironment(theme.withUpdatedColors(colors))?.context else { return }

        context.theme.colors["storyVolumeTrack"] = colors.grayIcon.withAlphaComponent(0.14).darker(amount: 0.4).cgColor
        context.theme.colors["storyVolumeThumb"] = colors.text.cgColor
        let presenter = LoomMenuPresenter(entries: [LoomMenuEntry(title: L.voiceOver.commonVolume, enabled: false)], style: LoomMenuDocument.style(colors)) { _ in
            makeContent(document, context: context, value: volume, media: LoomAppMenuHooks.media)
        }
        presenter.name = name
        presenter.blocksParentInput = true
        presenter.onEvent = { event, args in
            if event == "change", let amount = args.first?.asDouble { change(Float(amount)) }
            return false
        }
        presenter.onShow = { [weak anchor] in
            (anchor as? LoomPresentationHost)?.setAccessibilitySelected(true)
        }
        presenter.onClose = { [weak anchor, weak presenter] in
            (anchor as? LoomPresentationHost)?.setAccessibilitySelected(false)
            if active === presenter { active = nil }
        }
        presenter.announceAccessibility = StoryViewerLoomMenus.announce
        Platform.current.cursor.set(.arrow)
        active = presenter
        presenter.show(event: event, fromHost: anchor)
        if presenter.windows.isEmpty { presenter.close() }
    }

    static func makeContent(_ document: Document, context: LoomUIContext, value: Float, media: LoomNativeControlFactory? = nil) -> LoomView {
        LoomView(document: document, context: context, initialState: [
            "volume": .double(Double(value)),
            "volumeLabel": .string(L.voiceOver.commonVolume),
        ], media: media, trust: .app)
    }
}
