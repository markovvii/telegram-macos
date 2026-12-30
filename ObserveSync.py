from pathlib import Path
import subprocess as sp, sys, os
HERE=Path(__file__).resolve().parent

def edit(path,pairs):
    src=path.read_text("utf-8")
    for a,b in pairs:
        assert src.count(a)==1,(path.name,a[:120],src.count(a))
        src=src.replace(a,b)
    path.write_text(src,encoding="utf-8",newline="\n")

def start(base):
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
