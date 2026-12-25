import Foundation
import Postbox
import SwiftSignalKit
import TelegramContext
import TelegramCore
import TelegramMediaImages

func installAssistantPhotoActions() {
    AppActions.register(.localAgentSetPhoto) { assistantPhotoIsSet(uploadAvatarPhoto(context: $0, peerId: $1.0, path: $1.1)) }
    AppActions.register(.localAgentSetContactPhoto) { context, input in
        assistantPhotoIsSet(context.engine.contacts.updateContactPhoto(peerId: input.0, resource: input.1.map(avatarPhotoResource), videoResource: nil, videoStartTimestamp: nil, markup: nil, mode: input.2 ? .suggest : .custom, mapResourceToAvatarSizes: { mapResourceToAvatarSizes(engine: context.engine, resource: $0, representations: $1) }))
    }
}

private func assistantPhotoIsSet(_ update: Signal<UpdatePeerPhotoStatus, UploadPeerPhotoError>) -> Signal<Bool, NoError> {
    let completed = update |> filter { if case .complete = $0 { return true }; return false } |> take(1)
    return (completed |> map { _ in true }) |> `catch` { _ in .single(false) }
}
