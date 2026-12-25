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

private func avatarPhotoResource(_ path: String) -> EngineMediaResource {
    EngineMediaResource(LocalFileReferenceMediaResource(localFilePath: path, randomId: Int64.random(in: .min ... .max)))
}

public func uploadAvatarPhoto(context: any AccountContextProtocol, peerId: PeerId?, path: String) -> Signal<UpdatePeerPhotoStatus, UploadPeerPhotoError> {
    let resource = avatarPhotoResource(path)
    let sizes: (EngineMediaResource, [TelegramMediaImageRepresentation]) -> Signal<[Int: Data], NoError> = { mapResourceToAvatarSizes(engine: context.engine, resource: $0, representations: $1) }
    if let peerId {
        return context.engine.peers.updatePeerPhoto(peerId: peerId, photo: context.engine.peers.uploadedPeerPhoto(resource: resource), mapResourceToAvatarSizes: sizes)
    }
    return context.engine.accountData.updateAccountPhoto(resource: resource, videoResource: nil, videoStartTimestamp: nil, markup: nil, mapResourceToAvatarSizes: sizes)
}

private func assistantPhotoIsSet(_ update: Signal<UpdatePeerPhotoStatus, UploadPeerPhotoError>) -> Signal<Bool, NoError> {
    let completed = update |> filter { if case .complete = $0 { return true }; return false } |> take(1)
    return (completed |> map { _ in true }) |> `catch` { _ in .single(false) }
}
