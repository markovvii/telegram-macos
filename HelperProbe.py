"""Compare startup of the isolated services packaged by Linux sample run 52781633894."""
import hashlib
import json
import os
from pathlib import Path
import re
import resource
import signal
import socket
import struct
import subprocess as sp
import sys
import tempfile


RUN = "52781633894"
HEAD = "02b2ebd9559d0c465784b88ba50a4036906f067d"
ARCHIVES = {
    "before": "1fce19c636f898c39778936f3bd5518a56d1b7498a0ccd71d712186c7411c9a6",
    "after": "9c5690892bffa96495f666abedf83066e2bdfb59f89c41a2b9b1a022a453c294",
}
CLIENTS = {
    "before": "06d7a0f044eb4477aa02ef40958d59568313067753d4e73e7224b98ae6fe5583",
    "after": "f6c9e3bfe8eaecef80c84d46a922aa95f12810269ab09de3e76451bd10f2c7b2",
}
ENGINE = "3a2ae01c0ea467889527aca07fdf5fb4dcb21fca49cafe01679a0280ee104ff1"
# The *Service products in a5a15354 packages/TelegramHost/build.py. Never run Telegram or loom-app-host.
TARGET = "LottieRenderService"
SERVICES = (
    TARGET, "ImageDecodeService", "MediaDecodeService", "MediaDecodeStandbyService",
    "AudioDecodeService", "CodeHighlightService", "CallAudioService", "CallPartsService",
    "CallVideoService", "DocumentService", "DocumentFastService", "DocumentRecognitionService",
    "LiveCaptionsService", "LoomAssetService", "LoomCompileService", "ModelPreviewService",
)
QUIET = dict(stdin=sp.DEVNULL, stdout=sp.DEVNULL, stderr=sp.DEVNULL)


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


def digest(path):
    check(path.is_file() and not path.is_symlink(), "Expected an ordinary file")
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify_runner():
    required = dict(GITHUB_ACTIONS="true", GITHUB_REPOSITORY="markovvii/telegram-macos",
                    GITHUB_REF="refs/heads/codex/qa28-probe-lib", RUNNER_ENVIRONMENT="github-hosted",
                    RUNNER_OS="Linux", RUNNER_ARCH="X64")
    check(all(os.getenv(k) == v for k, v in required.items()), "Wrong CI environment")
    check(sys.platform == "linux" and os.geteuid() != 0 and os.uname().machine == "x86_64", "Wrong host")
    check(socket.if_nameindex() == [(1, "lo")], "Expected a new network namespace")
    check(re.search(r"^NoNewPrivs:\s+1$", Path("/proc/self/status").read_text(), re.M), "Privileges")
    root = Path(os.environ["RUNNER_TEMP"])
    check(root.is_absolute() and root.resolve() == root and root.is_dir(), "Bad temporary folder")
    return root


def elf_info(path):
    text = sp.check_output(["/usr/bin/readelf", "-Wd", path], text=True, timeout=10,
                           env={"LC_ALL": "C"}, stderr=sp.DEVNULL)
    addresses = re.findall(r"\(INIT_ARRAY\)\s+(0x[0-9a-fA-F]+)", text)
    sizes = [int(n) for n in re.findall(r"\(INIT_ARRAYSZ\)\s+(\d+)", text)]
    return dict(init_array=addresses, init_array_bytes=sizes, count=len(addresses))


def dependencies(path, env):
    result = sp.run(["/usr/bin/ldd", "-r", path], env=env, stdin=sp.DEVNULL, stdout=sp.PIPE,
                    stderr=sp.STDOUT, text=True, errors="replace", timeout=15)
    text = result.stdout
    missing = sorted(set(re.findall(r"^\s*([\w.+-]+) => not found", text, re.M)))
    swift = re.search(r"libswiftCore\.so => (\S+) \(", text)
    origin = "unresolved"
    if swift:
        origin = "bundle" if Path(swift[1]).resolve().parent == path.parent else "system"
    return dict(code=result.returncode, missing=missing, swift_core=origin,
                undefined=text.count("undefined symbol"), version_errors=text.count("not found (required by"))


def limits():
    # Match the limits relevant to startup in IsolatedProcessNative/linux.c.
    for kind, value in ((resource.RLIMIT_CORE, 0), (resource.RLIMIT_FSIZE, 0),
                        (resource.RLIMIT_AS, 1 << 30), (resource.RLIMIT_NOFILE, 32)):
        resource.setrlimit(kind, (value, value))


def status(code):
    return dict(exit=code if code >= 0 else None, signal=-code if code < 0 else None,
                shell_status=code if code >= 0 else 128 - code)


def no_channel(path, env):
    # At startup the helper must reject a missing channel (exit 1).
    try:
        return status(sp.run([path], env=env, preexec_fn=limits, start_new_session=True,
                             timeout=5, **QUIET).returncode)
    except sp.TimeoutExpired:
        return {"timeout": True}


def frame(kind):
    # IsolatedFrame.swift, version 1. Generation 1, empty START/READY, no media or requests.
    return struct.pack(">IIHBBQQII", 32, 0x54474953, 1, kind, 0, 1, 0, 0, 0)


def handshake(path, env):
    # One single-threaded parent. As in linux.c, fd 3 is a stream socket and fd 4 the report pipe.
    local, remote = socket.socketpair()
    reader, writer = os.pipe2(os.O_NONBLOCK | os.O_CLOEXEC)
    with local, remote, os.fdopen(reader, "rb"), os.fdopen(writer, "wb"):
        def enter():
            os.dup2(remote.fileno(), 3, inheritable=True)
            os.dup2(writer, 4, inheritable=True)
            limits()

        with sp.Popen([path], env=env, preexec_fn=enter, pass_fds=(3, 4),
                      start_new_session=True, **QUIET) as child:
            remote.close()
            local.settimeout(4)
            received = bytearray()
            timed_out = False
            try:
                local.sendall(frame(1))
                while len(received) < 36:
                    chunk = local.recv(36 - len(received))
                    if not chunk:
                        break
                    received.extend(chunk)
            except TimeoutError:
                timed_out = True
            except (BrokenPipeError, ConnectionResetError):
                pass
            finally:
                local.close()
            try:
                code = child.wait(3)
            except sp.TimeoutExpired:
                timed_out = True
                child.kill()
                code = child.wait()
            return dict(**status(code), ready=received == frame(2), bytes=len(received), timeout=timed_out)


def inspect_service(path):
    result = dict(sha256=digest(path), elf=elf_info(path))
    for mode in ("native", "bundle"):
        # linux.c:56 strips LD_LIBRARY_PATH. Add it only in the second, diagnostic run.
        env = {"SWIFT_BACKTRACE": "enable=no"}
        if mode == "bundle":
            env["LD_LIBRARY_PATH"] = str(path.parent)
        observation = dict(link=dependencies(path, env), empty=no_channel(path, env))
        if path.name == TARGET:
            observation["channel"] = handshake(path, env)
        result[mode] = observation
    check(digest(path) == result["sha256"], "Helper changed")
    return result


def classify(service, mode):
    seen = service[mode]
    link, empty, channel = seen["link"], seen["empty"], seen["channel"]
    if any(link[k] for k in ("code", "missing", "undefined", "version_errors")):
        return "loader-error"
    if channel["timeout"] or empty.get("timeout"):
        return "timeout"
    elf = service["elf"]
    if (elf["count"] == 2 and len(elf["init_array_bytes"]) == 2 and not channel["ready"]
            and empty.get("signal") == channel["signal"] == signal.SIGSEGV):
        return "double-init-and-segv"
    if channel["ready"] and channel["exit"] == 0 and empty.get("exit") == 1:
        return "ready"
    return "inconclusive"


def main():
    os.umask(0o077)
    root = verify_runner()
    archives = {side: root / ("archive-" + side) / (side + ".tar.zst") for side in ARCHIVES}
    for side, path in archives.items():
        check(path.resolve() == path and digest(path) == ARCHIVES[side], "Unverified sample archive")
    proof = root / "probe-lib"
    proof.mkdir()
    rows = {}
    with tempfile.TemporaryDirectory(dir=root) as work:
        os.chdir(work)
        for side, archive in archives.items():
            app = Path(work) / side
            app.mkdir()
            sp.run(["/usr/bin/tar", "--zstd", "--no-same-owner", "-xf", archive, "-C", app],
                   check=True, timeout=120, **QUIET)
            check(digest(app / "Telegram") == CLIENTS[side], "Wrong client")
            check(digest(app / "libloom_gpui.so") == ENGINE, "Wrong engine")
            for name in SERVICES:
                file = app / name
                check(file.is_file() and not file.is_symlink() and os.access(file, os.X_OK),
                      "Missing packaged service " + name)
        for name in SERVICES:
            rows[name] = pair = {side: inspect_service(Path(work) / side / name) for side in archives}
            pair["identical"] = pair["before"]["sha256"] == pair["after"]["sha256"]
            print(name, "same" if pair["identical"] else "different",
                  [(side, pair[side]["elf"]["count"], pair[side]["native"]["empty"].get("shell_status"),
                    pair[side]["bundle"]["empty"].get("shell_status")) for side in archives])
        os.chdir(root)
    target = rows[TARGET]
    checks = {side: {mode: classify(target[side], mode) for mode in ("native", "bundle")} for side in archives}
    consistent = target["identical"] and checks["before"] == checks["after"]
    verdict = checks["before"]["native"] if consistent else "pair-mismatch"
    report = dict(run=RUN, head=HEAD, archives=ARCHIVES, telegram=CLIENTS, engine=ENGINE,
                  target=TARGET, observations=checks, verdict=verdict, services=rows)
    (proof / "result.json").write_text(json.dumps(report, indent=2) + "\n")
    print(TARGET, checks, "verdict", verdict)
    check(verdict in {"double-init-and-segv", "ready"}, "Unresolved startup result")


if __name__ == "__main__":
    main()
