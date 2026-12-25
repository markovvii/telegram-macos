import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

import package

APP = Path(__file__).resolve().parents[2] / "packages/TelegramHost"
SCRIPT = APP / "telegram.iss"
WINDOWS = package.SYSTEM == "Windows"
if WINDOWS:
    import winreg

    SOFTWARE = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
    LINKS = ("tg", "org.telegram.LinkHandler.tg")


def value(key, name=""):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as opened:
            return winreg.QueryValueEx(opened, name)[0]
    except OSError:
        return None


def application():
    line = next(line for line in SCRIPT.read_text("utf-8").splitlines() if line.startswith("AppId="))
    return SOFTWARE + "\\" + line.removeprefix("AppId={") + "_is1"


def compiler():
    try:
        return package.setup_compiler()
    except SystemExit:
        return None


@unittest.skipUnless(WINDOWS and compiler(), "needs Windows and Inno Setup 6")
class SetupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if value(application(), "DisplayName") or any(value(rf"Software\Classes\{name}\shell\open\command") for name in LINKS):
            raise unittest.SkipTest("an installed Telegram would be replaced")
        cls.scratch = tempfile.TemporaryDirectory(prefix="Telegram setup ", ignore_cleanup_errors=True)
        cls.folder = Path(cls.scratch.name)
        files = cls.folder / "Telegram-windows"
        (files / "Telegram_Strings.resources").mkdir(parents=True)
        shutil.copy2(package.system_folder() / "cmd.exe", files / "Telegram.exe")
        (files / "Telegram_Strings.resources/en.strings").write_text("strings", "utf-8")
        architecture = package.ARCHITECTURES[os.environ["PROCESSOR_ARCHITECTURE"].lower()]
        cls.setup = package.windows_setup(APP, SCRIPT, files, architecture, "13.5")

    @classmethod
    def tearDownClass(cls):
        cls.scratch.cleanup()

    def setUp(self):
        self.app = self.folder / "app"
        self.menu = Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs/Telegram.lnk"
        self.addCleanup(self.uninstall)

    def install(self, folder=None):
        log = self.folder / "setup.log"
        result = subprocess.run([self.setup, "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", f"/LOG={log}", f"/DIR={folder or self.app}"], timeout=300)
        return result.returncode, log.read_text("utf-8", errors="replace")

    def uninstall(self):
        command = value(application(), "UninstallString")
        if command:
            program = Path(command.strip('"'))
            subprocess.run([program, "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"], check=True, timeout=300)
            end = time.monotonic() + 60
            while (value(application(), "DisplayName") or program.parent.exists()) and time.monotonic() < end:
                time.sleep(0.2)

    def register(self, program):
        for name in LINKS:
            winreg.SetValue(winreg.HKEY_CURRENT_USER, rf"Software\Classes\{name}\shell\open\command", winreg.REG_SZ, f'"{program}" -- "%1"')

    def remove_links(self):
        for name in LINKS:
            for part in (r"\shell\open\command", r"\shell\open", r"\shell", ""):
                try:
                    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, rf"Software\Classes\{name}{part}")
                except OSError:
                    pass

    def test_the_app_is_in_the_menu_and_leaves_nothing_behind(self):
        code, log = self.install()
        self.assertEqual(code, 0, log)
        self.assertTrue((self.app / "Telegram_Strings.resources/en.strings").is_file())
        self.assertTrue(self.menu.is_file())
        self.assertEqual(value(application(), "DisplayName"), "Telegram")
        self.assertEqual(value(application(), "DisplayVersion"), "13.5")
        (self.app / "added-by-an-update.dll").write_bytes(b"new")
        (self.app / ".telegram-update").mkdir()
        self.register(self.app / "Telegram.exe")
        self.addCleanup(self.remove_links)
        self.uninstall()
        self.assertFalse(self.app.exists())
        self.assertFalse(self.menu.exists())
        self.assertIsNone(value(application(), "DisplayName"))
        self.assertEqual([value(rf"Software\Classes\{name}\shell\open\command") for name in LINKS], [None, None])

    def test_links_of_another_copy_stay(self):
        self.assertEqual(self.install()[0], 0)
        other = self.folder / "another/Telegram.exe"
        self.register(other)
        self.addCleanup(self.remove_links)
        self.uninstall()
        self.assertEqual([value(rf"Software\Classes\{name}\shell\open\command") for name in LINKS], [f'"{other}" -- "%1"'] * 2)

    def test_a_running_copy_is_closed_and_replaced(self):
        self.assertEqual(self.install()[0], 0)
        (self.app / ".telegram-update").mkdir()
        running = subprocess.Popen([self.app / "Telegram.exe", "/d", "/q", "/c", "set /p line="], stdin=subprocess.PIPE, creationflags=subprocess.CREATE_NEW_CONSOLE)
        self.addCleanup(running.stdin.close)
        self.addCleanup(running.kill)
        with self.assertRaises(subprocess.TimeoutExpired):
            running.wait(3)
        code, log = self.install()
        self.assertEqual(code, 0, log)
        self.assertIsNotNone(running.wait(30))
        self.assertFalse((self.app / ".telegram-update").exists())

    def test_a_folder_with_other_files_is_refused(self):
        folder = self.folder / "documents"
        folder.mkdir()
        (folder / "letter.txt").write_text("letter", "utf-8")
        self.assertNotEqual(self.install(folder)[0], 0)
        self.assertEqual([path.name for path in folder.iterdir()], ["letter.txt"])
        self.assertIsNone(value(application(), "DisplayName"))


if __name__ == "__main__":
    unittest.main()
