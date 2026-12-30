from pathlib import Path
import subprocess as sp, sys, os
HERE=Path(__file__).resolve().parent

def edit(path,pairs):
    src=path.read_text("utf-8")
    for a,b in pairs:
        assert src.count(a)==1,(path.name,a[:120],src.count(a))
        src=src.replace(a,b)
    path.write_text(src,encoding="utf-8",newline="\n")

NATIVE="#include <windows.h>\n#include <stdint.h>\n#include \"SessionNotice.h\"\n\n// An opt-in last-chance notification to the launcher of this process only.\n// Keep heap, Swift runtime, path resolution and file I/O off the faulting thread.\nstatic HANDLE reportReady, finished;\nstatic volatile uint64_t *mailbox;\nstatic volatile LONG entered;\nstatic LPTOP_LEVEL_EXCEPTION_FILTER previous;\n\nstatic LONG WINAPI LastChance(EXCEPTION_POINTERS *xp) {\n    if (xp && xp->ExceptionRecord && InterlockedCompareExchange(&entered, 1, 0) == 0) {\n        LARGE_INTEGER qpc;\n        QueryPerformanceCounter(&qpc);\n        mailbox[1] = GetCurrentThreadId();\n        mailbox[2] = xp->ExceptionRecord->ExceptionCode;\n        mailbox[3] = (uint64_t)(uintptr_t)xp->ExceptionRecord->ExceptionAddress;\n        mailbox[4] = (uint64_t)(uintptr_t)xp;\n        mailbox[5] = (uint64_t)qpc.QuadPart;\n        if (SetEvent(reportReady)) WaitForSingleObject(finished, 3800);\n    }\n    if (previous && previous != LastChance) return previous(xp);\n    return EXCEPTION_CONTINUE_SEARCH;\n}\n\nint SessionWatchStart(void) {\n    wchar_t name[64] = L\"Local\\\\LoomTrace-\";\n    const DWORD start = 16;\n    if (mailbox || GetEnvironmentVariableW(L\"LOOM_TIMES_RUN\", name + start, 33) != 32) return 0;\n    for (DWORD i = start; i < start + 32; ++i) {\n        wchar_t c = name[i];\n        if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'))) return 0;\n    }\n    name[start+32] = L'M';\n    HANDLE map = OpenFileMappingW(FILE_MAP_WRITE, FALSE, name);\n    if (!map) return 0;\n    volatile uint64_t *view = (volatile uint64_t *)MapViewOfFile(map, FILE_MAP_WRITE, 0, 0, 64);\n    CloseHandle(map);\n    if (!view) return 0;\n    name[start+32] = L'R';\n    reportReady = OpenEventW(EVENT_MODIFY_STATE, FALSE, name);\n    name[start+32] = L'D';\n    finished = OpenEventW(SYNCHRONIZE, FALSE, name);\n    if (!reportReady || !finished) {\n        if (reportReady) CloseHandle(reportReady);\n        if (finished) CloseHandle(finished);\n        UnmapViewOfFile((const void *)view);\n        return 0;\n    }\n    mailbox = view;\n    previous = SetUnhandledExceptionFilter(LastChance);\n    mailbox[0] = GetCurrentProcessId();\n    return 1;\n}\n"

def add_notice(base):
    package=base/"packages/TelegramHost"
    edit(package/"Package.swift",[
        ('.target(name: "TelegramStart", dependencies: [', '.target(name: "SessionNotice"),\n        .target(name: "TelegramStart", dependencies: [\n            "SessionNotice",'),
        ('let linkerFlags: [String] = link.flatMap', 'let linkerFlags: [String] = (link + ["/MAP:C:/tg30/client.map"]).flatMap'),
    ])
    folder=package/"Sources/SessionNotice"
    (folder/"include").mkdir(parents=True)
    (folder/"include/SessionNotice.h").write_text("#pragma once\nint SessionWatchStart(void);\n")
    (folder/"SessionNotice.c").write_text(NATIVE)
    folder=package/"Sources/TelegramStart"
    edit(folder/"TelegramStart.swift", [
        ("import TelegramCore\n","import TelegramCore\nimport SessionNotice\n"),
        ("ApiEnvironment.ownFolder = folder", """WindowSyncMeter.mark(23, Int(SessionWatchStart()))
        ApiEnvironment.ownFolder = folder"""),
        ("window = PortableWindow(size: size)", "WindowSyncMeter.mark(24)\n        window = PortableWindow(size: size)"),
    ])
    edit(folder/"StartApp.swift",[
        ('func start(first screen: String? = nil, peer: Int? = nil, sample: String? = nil, story: Int64? = nil) {','func start(first screen: String? = nil, peer: Int? = nil, sample: String? = nil, story: Int64? = nil) {\n        WindowSyncMeter.mark(25)'),
        ('private func show(_ request: OpenAccounts.SignInRequest?) {','private func show(_ request: OpenAccounts.SignInRequest?) {\n        WindowSyncMeter.mark(26, request == nil ? 0 : 1)'),
        ('private func show(_ account: Account?, restricted isRestricted: Bool, first screen: String?, peer: Int?) {','private func show(_ account: Account?, restricted isRestricted: Bool, first screen: String?, peer: Int?) {\n        WindowSyncMeter.mark(27, account == nil ? 0 : (isRestricted ? 2 : 1))'),
        ('if context != nil { AppHooks.prepareMenuIcons() }','WindowSyncMeter.mark(28, main == nil ? 0 : 1)\n        if context != nil { AppHooks.prepareMenuIcons() }'),
        ('private func saveBeforeExit() {','private func saveBeforeExit() {\n        WindowSyncMeter.mark(29)'),
        ('finishUnsent(deadline)','finishUnsent(deadline)\n        WindowSyncMeter.mark(30)\n        WindowSyncMeter.closing()'),
    ])
    edit(folder/"WindowInput.swift",[
        ('import Foundation\n','import Foundation\nimport TelegramCore\n'),
        ('let desktopEvent = Self.event(event)', """switch event.eventKind {
            case .primaryDown: WindowSyncMeter.mark(31, 1)
            case .primaryUp: WindowSyncMeter.mark(31, 2)
            case .secondaryDown, .otherDown: WindowSyncMeter.mark(31, 3)
            case .secondaryUp, .otherUp: WindowSyncMeter.mark(31, 4)
            case .primaryDragged, .secondaryDragged, .otherDragged: WindowSyncMeter.mark(31, 5)
            case .moved: WindowSyncMeter.mark(31, 6)
            case .scroll: WindowSyncMeter.mark(31, 7)
            case .swipe, .rotate, .magnify: WindowSyncMeter.mark(31, 8)
            case .keyDown: WindowSyncMeter.activity()
            default: break
            }
            let desktopEvent = Self.event(event)""")
    ])
    auth=base/"packages/AuthUI/Sources/AuthUI/SignInRequests.swift"
    def sign(kind,anchor):
        return anchor,anchor+'\n        WindowSyncMeter.mark(33, '+str(kind)+')'
    edit(auth,[
        sign(1,'private func refreshToken() {'),
        sign(2,'private func sendCode(_ phoneNumber: String) {'),
        sign(3,'private func submitCodeEntry(_ code: String) {'),
        sign(4,'private func submitPassword(_ password: String) {'),
        sign(5,'private func cancelLogin() {'),
        sign(6,'private func performPasskeyLogin(challengeData: PasskeyChallengeData) {'),
        sign(7,'func receiveSendCodeError(_ error: AuthorizationCodeRequestError, phoneNumber: String) {'),
        ('case .authOpenProxy:', 'case .authOpenProxy:\n            WindowSyncMeter.mark(33, 8)')
    ])
    ui=base/"packages/ChatUI/Sources/ChatUI"
    edit(ui/"ChatHistoryLoader.swift",[
        ('((customAnswers?(input) ?? answers(to: input)) |> deliverOnMainQueue).start(next: { [weak self] answer in',"""let traceOperation = WindowSyncMeter.startOperation(34, 0)
        return ((customAnswers?(input) ?? answers(to: input)) |> deliverOnMainQueue).start(next: { [weak self] answer in
            WindowSyncMeter.mark(35, 0, traceOperation)"""),
        ('let step = projector.project(frame, after: previous, visible: visible,',"""let work = WindowSyncMeter.startOperation(36, 0)
            let step = projector.project(frame, after: previous, visible: visible,"""),
        ('DispatchQueue.main.async { self?.apply(step, token: token) }', """WindowSyncMeter.mark(37, 0, work)
            DispatchQueue.main.async {
                WindowSyncMeter.mark(38, 0, work)
                self?.apply(step, token: token)
                WindowSyncMeter.mark(39, 0, work)
            }"""),
        ('private func cancelProjection() {','private func cancelProjection() {\n        WindowSyncMeter.mark(49)'),
        ('if !step.isUnchanged { host?.applyHistory(step) }','WindowSyncMeter.mark(50, (step.isLast ? 1 : 0) + (step.isUnchanged ? 2 : 0))\n        if !step.isUnchanged { host?.applyHistory(step) }'),
    ])
    edit(ui/"ChatController.swift",[
        ('public func pageLoaded() {','public func pageLoaded() {\n        WindowSyncMeter.mark(51)'),
        ('public func readyToDetach() {','public func readyToDetach() {\n        WindowSyncMeter.mark(52)'),
        ('func applyTransition(_ step: ChatHistoryStep) {','func applyTransition(_ step: ChatHistoryStep) {\n        let traceTransition = WindowSyncMeter.startOperation(53, 0)\n        defer { WindowSyncMeter.mark(54, 0, traceTransition) }')
    ])
    edit(base/"packages/ChatListUI/Sources/ChatListUI/ChatListLoomBody.swift",[
        ('private func publishStateRows() {','private func publishStateRows() {\n        let traceRows = WindowSyncMeter.startOperation(55, 0)\n        defer { WindowSyncMeter.mark(56, 0, traceRows) }'),
        ('func scrollToTop(animated: Bool = true) {','func scrollToTop(animated: Bool = true) {\n        WindowSyncMeter.mark(57, animated ? 1 : 0)'),
    ])
    def media(i,call):
        anchor='{ backend.'+call+' }'
        return anchor, '{ WindowSyncMeter.mark(58, '+str(i)+'); backend.'+call+' }'
    edit(base/"packages/GalleryUI/Sources/GalleryPlayer/NativeMediaPlayer.swift",[
        media(i,s) for i,s in enumerate(['play()','pause()','togglePlayPause()','seek(timestamp)','seek(timestamp, play: play)','setBaseRate(baseRate)'],1)
    ])

def add_network(folder):
    root=folder/"Sources"/"TelegramCore"
    source=root/"Network/Network.swift"
    text=source.read_text()
    start=text.index('    func requestWithAdditionalInfo<T>(')
    end=text.index('    /// The first launch',start)
    part=text[start:end]
    def sub(a,b,freq=2):
        nonlocal part
        assert part.count(a)==freq,(a,part.count(a))
        part=part.replace(a,b)
    sub('let request = NetworkEngineRequest(','''let trace = WindowSyncMeter.startOperation(40, localTestGroup(data.0.name))
            let request = NetworkEngineRequest(''')
    sub('if let result = data.2.parse(Buffer(data: response)) {','''let parseWork = WindowSyncMeter.startOperation(47, localTestGroup(data.0.name))
                    defer { WindowSyncMeter.mark(48, 0, parseWork) }
                    if let result = data.2.parse(Buffer(data: response)) {''')
    sub('case let .success(response):','case let .success(response):\n                        WindowSyncMeter.mark(41, 0, trace)')
    sub('case let .failure(failure):','case let .failure(failure):\n                        WindowSyncMeter.mark(42, localTestStatus(Int(failure.error.errorCode)), trace)')
    sub('if info.contains(.acknowledgement) {','WindowSyncMeter.mark(43, 0, trace)\n                    if info.contains(.acknowledgement) {',1)
    sub('return requestGate.add(request, to: requestService)','''WindowSyncMeter.mark(44, 0, trace)
            return requestGate.add(request, to: requestService)''')
    text=text[:start]+part+text[end:]
    source.write_text(text+'''
private func localTestStatus(_ code: Int) -> Int {
    switch code {
    case 303: return 1
    case 400: return 2
    case 401: return 3
    case 403: return 4
    case 404: return 5
    case 406: return 6
    case 420: return 7
    case 500...599: return 8
    case ..<0: return 9
    default: return 0
    }
}
private func localTestGroup(_ name: String) -> Int {
    switch name {
    case "updates.getState": return 1
    case "updates.getDifference": return 2
    case "updates.getChannelDifference": return 3
    case "messages.getDialogs", "messages.getPeerDialogs", "messages.getPinnedDialogs": return 4
    case "messages.getHistory", "messages.getReplies", "messages.getMessages", "channels.getMessages": return 5
    case "messages.sendMessage": return 6
    case "messages.sendMedia", "messages.sendMultiMedia", "messages.forwardMessages": return 7
    case "messages.getDialogFilters", "messages.getForumTopics", "channels.getForumTopics": return 8
    case "messages.search", "messages.searchGlobal", "contacts.search": return 9
    case "messages.setTyping", "messages.readHistory", "channels.readHistory": return 10
    case "messages.editMessage", "messages.sendReaction": return 11
    case "messages.uploadMedia", "upload.saveFilePart", "upload.saveBigFilePart": return 12
    case "upload.getFile", "upload.getCdnFile": return 13
    default:
        if name.hasPrefix("auth.") { return 14 }
        if name.hasPrefix("help.") { return 15 }
        if name.hasPrefix("account.") { return 16 }
        if name.hasPrefix("messages.") { return 17 }
        if name.hasPrefix("channels.") { return 18 }
        if name.hasPrefix("contacts.") || name.hasPrefix("users.") { return 19 }
        if name.hasPrefix("stories.") { return 20 }
        if name.hasPrefix("phone.") { return 21 }
        return 0
    }
}
''',encoding='utf-8',newline='\n')
    edit(source,[
        ('return { errorContext in','''return { errorContext in
        WindowSyncMeter.mark(45, errorContext.floodWaitSeconds > 0 ? 1 : (errorContext.internalServerErrorCount > 0 ? 2 : 0))'''),
        ('public func dropConnectionStatus() {','public func dropConnectionStatus() {\n        WindowSyncMeter.mark(46)'),
        ('-> NetworkEngineRequest {\n    return NetworkEngineRequest(','''-> NetworkEngineRequest {
    let metric = WindowSyncMeter.startOperation(59, localTestGroup(data.0.name))
    return NetworkEngineRequest('''),
        ('completed(.value(value, response.info))','WindowSyncMeter.mark(60, 0, metric)\n                    completed(.value(value, response.info))'),
        ('completed(.error(failure.error))','WindowSyncMeter.mark(61, localTestStatus(Int(failure.error.errorCode)), metric)\n                completed(.error(failure.error))'),
    ])
    edit(root/"State/PendingMessageManager.swift",[
        ('private func beginSendingMessages(_ ids: [MessageId]) {','private func beginSendingMessages(_ ids: [MessageId]) {\n        WindowSyncMeter.mark(62, Swift.min(255, ids.count))'),
        ('messageContext.state = .waitingToBeSent(groupId: groupId, content: content)','WindowSyncMeter.mark(63)\n            messageContext.state = .waitingToBeSent(groupId: groupId, content: content)'),
        ('messageContext.state = .uploading(groupId: groupId)','WindowSyncMeter.mark(64)\n        messageContext.state = .uploading(groupId: groupId)'),
    ])
    edit(root/"State/AccountStateManager.swift",[
        ('self.channelResetCoordinator.addAsyncResetChannels(peers: peers)','WindowSyncMeter.mark(65, Swift.min(255, peers.count))\n        self.channelResetCoordinator.addAsyncResetChannels(peers: peers)'),
        ('func fetchAndApplyDifference(policy: DifferencePolicy) -> Signal<DifferenceOutcome, NoError> {','func fetchAndApplyDifference(policy: DifferencePolicy) -> Signal<DifferenceOutcome, NoError> {\n        WindowSyncMeter.mark(66)'),
    ])

def start(base):
    add_notice(base)
    start=base/"packages/TelegramHost/Sources/TelegramStart/StartAccounts.swift"
    edit(start, [("Logger.setSharedLogger(logger)", "Logger.setSharedLogger(logger)\n        WindowSyncMeter.mark(1)")])
    backend=base/"packages/TelegramCoreBackend/Sources/TelegramEngineBackend/LoomAppDataAccountBackend.swift"
    edit(backend, [
        ("case .connection:\n            let updating = engine.account.stateManager.isUpdating", """case .connection:
            WindowSyncMeter.mark(2, Int(engine.account.stateManager.syncCoreVariant.rawValue))
            let updating = engine.account.stateManager.isUpdating"""),
        ("busy ? .single(true) |> delay(1, queue: .mainQueue()) : .single(false)", """WindowSyncMeter.mark(3, busy ? 1 : 0)
                return busy ? .single(true) |> delay(1, queue: .mainQueue()) : .single(false)"""),
        ("if case .online = state { return .single(state) }", """switch state {
                case .online: WindowSyncMeter.mark(4, 0)
                case .waitingForNetwork: WindowSyncMeter.mark(4, 1)
                case .connecting: WindowSyncMeter.mark(4, 2)
                case .updating: WindowSyncMeter.mark(4, 3)
                }
                if case .online = state { return .single(state) }"""),
        ("case .online: return LoomAppDataUpdate(busy && network.mockConnectionStatus == nil ? updating : .null)", """case .online:
                    let shown = busy && network.mockConnectionStatus == nil
                    WindowSyncMeter.mark(5, shown ? 3 : 0)
                    return LoomAppDataUpdate(shown ? updating : .null)"""),
        ("case let .updating(proxy): return LoomAppDataUpdate(busy ? updating : connecting(proxy != nil))", """case let .updating(proxy):
                    WindowSyncMeter.mark(5, busy ? 3 : 2)
                    return LoomAppDataUpdate(busy ? updating : connecting(proxy != nil))"""),
        ("case let .connecting(proxy, _): return LoomAppDataUpdate(connecting(proxy != nil))", "case let .connecting(proxy, _): WindowSyncMeter.mark(5, 2); return LoomAppDataUpdate(connecting(proxy != nil))"),
        ('case .waitingForNetwork: return LoomAppDataUpdate(["state": "waitingForNetwork"])','case .waitingForNetwork: WindowSyncMeter.mark(5, 1); return LoomAppDataUpdate(["state": "waitingForNetwork"])'),
    ])

def inject(folder):
    core=folder/"Sources"/"TelegramCore"/"State"
    meter=core/"WindowSyncMeter.swift"
    assert not meter.exists()
    meter.write_bytes((HERE/"WindowSyncMeter.swift").read_bytes())
    # Only codes and small enumerations reach the writer. No logging of
    # parameters, message data, account keys, errors or network replies.
    edit(core/"LaunchSyncTimeline.swift",[
        ('func notePollQueued() {','func notePollQueued() {\n        WindowSyncMeter.mark(6)'),
        ('func notePollAnswered() {','func notePollAnswered() {\n        WindowSyncMeter.mark(7)'),
        ('func noteChatListUpdating(_ on: Bool) {','func noteChatListUpdating(_ on: Bool) {\n        WindowSyncMeter.mark(8, on ? 1 : 0)'),
        ('func noteNetworkState(_ state: String) {','''func noteNetworkState(_ state: String) {
        WindowSyncMeter.mark(9, state == "online" ? 0 : (state == "waitingForNetwork" ? 1 : (state == "connecting" ? 2 : 3)))'''),
        ('func noteChainStart(_ cause: LaunchSyncChainCause) {','''func noteChainStart(_ cause: LaunchSyncChainCause) {
        switch cause {
        case .launch: WindowSyncMeter.mark(10, 0)
        case .sessionReset: WindowSyncMeter.mark(10, 1)
        case .pushGap: WindowSyncMeter.mark(10, 2)
        case .restart: WindowSyncMeter.mark(10, 3)
        }'''),
        ('    func setPath(_ path: String) {','''    func setPath(_ path: String) {
        WindowSyncMeter.mark(11, path == "old" ? 0 : (path == "core" ? 1 : 2))'''),
        ('func mark(_ milestone: LaunchSyncMilestone) {', '''func mark(_ milestone: LaunchSyncMilestone) {
        WindowSyncMeter.mark(12, LaunchSyncMilestone.allCases.firstIndex(of: milestone) ?? 255)'''),
    ])
    edit(core/"AccountStateManager.swift",[
        ('self.isUpdatingValue.set(self.currentIsUpdatingValue)', 'WindowSyncMeter.mark(13, self.currentIsUpdatingValue ? 1 : 0)\n                    self.isUpdatingValue.set(self.currentIsUpdatingValue)'),
        ('self.chatListCatchingUpValue.set(self.currentChatListCatchingUp)', 'WindowSyncMeter.mark(14, self.currentChatListCatchingUp ? 1 : 0)\n                    self.chatListCatchingUpValue.set(self.currentChatListCatchingUp)'),
        ('if !self.channelResetCoordinator.endDifferenceChain(events: events) {','WindowSyncMeter.mark(15)\n            if !self.channelResetCoordinator.endDifferenceChain(events: events) {'),
        ('private func channelResetsEnded(events: AccountFinalStateEvents?, startsFirstOperation: Bool) {','private func channelResetsEnded(events: AccountFinalStateEvents?, startsFirstOperation: Bool) {\n            WindowSyncMeter.mark(16)'),
    ])
    def before(event,anchor):
        return anchor,'WindowSyncMeter.mark('+str(event)+')\n                            '+anchor
    edit(core/"PendingMessageManager.swift",[
        ('self._pendingMessageCount.set(pendingMessageCount)','WindowSyncMeter.mark(17, Swift.min(255, self.pendingMessageIds.count))\n            self._pendingMessageCount.set(pendingMessageCount)'),
        before(18,'sendMessageRequest = network.requestWithAdditionalInfo(Api.functions.messages.sendMessage('),
        before(19,'return strongSelf.applyAcknowledgedMessage(postbox: postbox, message: message)'),
        before(20,'return strongSelf.applySentMessage(postbox: postbox, stateManager: stateManager,'),
        before(21,'strongSelf.notifyMessageFailure(ids: [messageId], code: error.errorDescription)'),
        before(22,'return strongSelf.applySentGroupMessages(postbox: postbox, stateManager: stateManager,')
    ])
    add_network(folder)
    print("Window timing points installed",flush=True)

if __name__=="__main__":
    if sys.argv[1]=="stage":
        inject(Path(sys.argv[2]))
    else:
        root=Path(sys.argv[1]).resolve()
        start(root)
        helper=root/"tools/engine/stage.py"
        anchor='        digest = patch(base, cache / "base")'
        edit(helper,[(anchor,anchor+'\n        subprocess.run([sys.executable, "-B", '+repr(str(Path(__file__).resolve()))+', "stage", str(base)], check=True)')])
