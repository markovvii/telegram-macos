#!/usr/bin/env python3
import argparse
import os
import platform
import plistlib
import shutil
import string
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent
ROOT = PACKAGE.parents[1]
WINDOW = ROOT / "packages/Loom/Devkit/gpui"
LIBRARY = WINDOW / "target/release"
CALLS = ROOT / "core-xprojects/calls/calls.py"
CALL_ENGINE = ROOT / "core-xprojects/calls/build"
FFMPEG = ROOT / "core-xprojects/ffmpeg/build"
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "tools/package-app"))
from package import PROGRAM, SYSTEM, app_information, windows_resource
VISUAL_STUDIO = ["-Xcxx", "-D_ALLOW_COMPILER_AND_STL_VERSION_MISMATCH"] if SYSTEM == "Windows" else []
ARCH = "arm64" if platform.machine().lower() in ("arm64", "aarch64") else "x64"
HELPER_BUILD = ["--build-system", "native"] if SYSTEM == "Windows" else []
HELPERS = {"DocumentXPC": ["DocumentService", "DocumentFastService"], "ImageDecodeXPC": ["ImageDecodeService"], "MediaDecodeXPC": ["MediaDecodeService", "MediaDecodeStandbyService"], "TelegramXPC": ["LottieRenderService"]}


def run(*command, cwd=PACKAGE, output=None, **environment):
    return subprocess.run([str(part) for part in command], cwd=cwd, env=os.environ | environment, check=True, stdout=output, encoding="utf-8").stdout


def call_engine(jobs=os.cpu_count() or 1):
    library = "*/lib/call_engine.dll" if SYSTEM == "Windows" else "*/lib/libcall_engine.so"
    if not any(CALL_ENGINE.glob(library)):
        arch = ["--arch", ARCH] if SYSTEM == "Windows" else []
        run(sys.executable, "-B", CALLS.with_name("calls_windows.py") if SYSTEM == "Windows" else CALLS, CALL_ENGINE, "--jobs", jobs, *arch)
    return next(CALL_ENGINE.glob(library)).parent


def bash():
    if SYSTEM != "Windows":
        return "bash"
    git = shutil.which("git")
    found = [folder / "bin/bash.exe" for folder in Path(git).resolve().parents if (folder / "bin/bash.exe").is_file()] if git else []
    return found[0] if found else sys.exit("Install Git for Windows and put its cmd folder on PATH: its bash builds the library that reads photos")


def build_ffmpeg(jobs):
    if SYSTEM == "Windows":
        run(sys.executable, "-B", FFMPEG.parent / "ffmpeg_windows.py", FFMPEG / ARCH, "--arch", ARCH, "--jobs", jobs)
    else:
        run(sys.executable, "-B", CALLS, FFMPEG, "--ffmpeg", "--jobs", jobs)


def build_helpers(output, jobs):
    for library in ("loom-media", "tlottie"):
        run(bash(), ROOT / "core-xprojects" / library / "build.sh")
    if not any(FFMPEG.glob("*/include/libavformat/avformat.h")):
        build_ffmpeg(jobs)
    flags = ["--manifest-cache", "none", "--jobs", jobs, *VISUAL_STUDIO]
    for package, names in HELPERS.items():
        folder = ROOT / "packages" / package
        built = products("release", *HELPER_BUILD, cwd=folder)
        for name in names:
            run("swift", "build", "--configuration", "release", "--product", name, *HELPER_BUILD, *flags, cwd=folder)
            shutil.copy2(built / PROGRAM(name), output / PROGRAM(name))
        for resources in built.glob("*.resources") if SYSTEM == "Windows" else ():
            shutil.copytree(resources, output / resources.name, dirs_exist_ok=True)


def variables(engine):
    return {"TELEGRAM_ENGINE": str(engine), "LOOM_HOST_LIBRARY": LIBRARY.as_posix(), "CLIENT_CALLS_LIBRARY": call_engine().as_posix()}


def products(configuration, *flags, **options):
    return Path(run("swift", "build", "--configuration", configuration, *flags, "--show-bin-path", output=subprocess.PIPE, **options).strip())


def forget_modules_of_another_path(folder, drive):
    cache, built_on = folder / "out/ModuleCache.noindex", folder / "module-cache-drive"
    if built_on.is_file() and built_on.read_text() == drive:
        return
    if cache.exists():
        shutil.rmtree(cache)
    built_on.write_text(drive)


@contextmanager
def short_folder(folder):
    if SYSTEM != "Windows":
        yield []
        return
    folder.mkdir(parents=True, exist_ok=True)
    free = (f"{letter}:" for letter in reversed(string.ascii_uppercase) if not Path(f"{letter}:/").exists())
    drive = next((drive for drive in free if subprocess.run(["subst", drive, str(folder)]).returncode == 0), None)
    if not drive:
        sys.exit("Free one drive letter: the command that links the app is too long for Windows without it")
    try:
        forget_modules_of_another_path(Path(f"{drive}/"), drive)
        yield ["--scratch-path", f"{drive}\\"]
    finally:
        subprocess.run(["subst", drive, "/d"])


def files(engine):
    found = [ROOT / "Telegram-Mac/en.lproj", *(ROOT / "Resources/tgs").glob("*.tgs"), *(ROOT / "Resources/data" / name for name in ("PhoneCountries.txt", "builtin-wallpaper-svg", "mime-types.txt")), ROOT / "Telegram-Mac/Assets.xcassets/AppIcon.appiconset/Logo_64.png"]
    return found + ([LIBRARY / "loom_gpui.dll", call_engine() / "call_engine.dll", *(engine / "native/target/release").glob("*.dll")] if SYSTEM == "Windows" else [])


def place(file, output):
    if SYSTEM != "Windows":
        if not (output / file.name).exists():
            (output / file.name).symlink_to(file, target_is_directory=file.is_dir())
    elif file.is_dir():
        shutil.copytree(file, output / file.name, dirs_exist_ok=True)
    else:
        shutil.copy2(file, output / file.name)


def main():
    parser = argparse.ArgumentParser(description="Builds Telegram for Linux or Windows from packages/ and prints where it is.")
    parser.add_argument("--engine", type=Path, default=os.environ.get("TELEGRAM_ENGINE"), help="the folder of tools/engine/stage.py (default: TELEGRAM_ENGINE)")
    parser.add_argument("--configuration", choices=("debug", "release"), default="debug")
    parser.add_argument("--jobs", type=int, default=os.cpu_count() or 1)
    parser.add_argument("--test", action="store_true", help="also run the tests")
    options = parser.parse_args()
    if SYSTEM not in ("Linux", "Windows"):
        sys.exit("The window of this app is ready on Linux and Windows only")
    if not options.engine or not (options.engine / "Package.swift").is_file():
        sys.exit("Stage the engine first: python3 -B tools/engine/stage.py <folder>, then pass --engine <folder>")
    engine = options.engine.resolve()
    run("cargo", "build", "--release", "--jobs", options.jobs, cwd=engine / "native")
    run("cargo", "rustc", "--locked", "--release", "--lib", "--crate-type", "cdylib", "--features", "capture", "--jobs", options.jobs, cwd=WINDOW)
    call_engine(options.jobs)
    folders, information = variables(engine), app_information(PACKAGE, options.configuration.capitalize())
    flags = ["--configuration", options.configuration, "--jobs", options.jobs, *VISUAL_STUDIO]
    if SYSTEM == "Windows":
        shutil.copyfile(LIBRARY / "loom_gpui.dll.lib", LIBRARY / "loom_gpui.lib")
        flags += ["-Xlinker", windows_resource(PACKAGE, PACKAGE / ".build", information)]
    else:
        flags += ["-Xswiftc", "-use-ld=lld", "-Xlinker", "-lfreetype", "-Xlinker", "-lfontconfig"]
    with short_folder(PACKAGE / ".build") as short:
        run("swift", "build", *(["--build-tests"] if options.test else ["--product", "Telegram"]), *short, *flags, **folders)
    output = products(options.configuration, **folders)
    build_helpers(output, options.jobs)
    for file in files(engine):
        place(file, output)
    (output / "Info.plist").write_bytes(plistlib.dumps(information))
    if options.test:
        with short_folder(PACKAGE / ".build") as short:
            run("swift", "test", "--skip-build", *short, *flags, **folders)
    print(output / PROGRAM("Telegram"))


if __name__ == "__main__":
    main()
