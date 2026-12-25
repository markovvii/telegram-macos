import shutil, subprocess, sys
from pathlib import Path
trial, tree = Path(__file__).resolve().parent, Path(sys.argv[1]).resolve()
if sys.platform == "win32":
    shutil.copyfile(trial / "Package.swift", tree / "packages/WidgetRenderXPC/Package.swift")
    shutil.copyfile(trial / "WindowsNames.swift", tree / "third-party/widget-sandbox/packages/ios/Sources/WidgetSandbox/WindowsNames.swift")
config = tree / "packages/ApiCredentials/Sources/ApiCredentials/Config.swift"
text = config.read_text("utf-8")
if "ownFolder" not in text:
    assert text.count("public final class ApiEnvironment {\n") == 1
    config.write_text(text.replace("public final class ApiEnvironment {\n", "public final class ApiEnvironment {\n    public static var ownFolder: URL?\n"), "utf-8", newline="\n")
for folder in (tree, tree / "packages/Loom", tree / "third-party/widget-sandbox"):
    print(folder.name, subprocess.run(["git", "status", "--short"], cwd=folder, capture_output=True, text=True).stdout.replace("\n", "; "))
