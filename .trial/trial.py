import shutil, subprocess, sys
from pathlib import Path
trial, tree = Path(__file__).resolve().parent, Path(sys.argv[1]).resolve()
shutil.copyfile(trial / "Package.swift", tree / "packages/WidgetRenderXPC/Package.swift")
shutil.copyfile(trial / "WindowsNames.swift", tree / "third-party/widget-sandbox/packages/ios/Sources/WidgetSandbox/WindowsNames.swift")
shutil.copyfile(trial / "StoryTime.swift", tree / "packages/StoriesUI/Sources/StoryContent/WindowsNames.swift")
manifest = tree / "packages/Loom/Devkit/desktop/Package.swift"
text = manifest.read_text("utf-8")
for old, new in (
    ('let services = Context.environment["LOOM_PLATFORM_SERVICES"] ?? Context.packageDirectory + "/../../../PlatformServices"',
     'let services = URL(fileURLWithPath: Context.environment["LOOM_PLATFORM_SERVICES"] ?? Context.packageDirectory + "/../../../PlatformServices").standardized.path'),
    ('path: services + "/../PlatformIsolation")', 'path: URL(fileURLWithPath: services + "/../PlatformIsolation").standardized.path)')):
    if new not in text:
        assert text.count(old) == 1, old
        text = text.replace(old, new)
manifest.write_text(text, "utf-8", newline="\n")
for folder in (tree, tree / "packages/Loom", tree / "third-party/widget-sandbox"):
    print(folder.name, subprocess.run(["git", "status", "--short"], cwd=folder, capture_output=True, text=True).stdout.replace("\n", "; "))
