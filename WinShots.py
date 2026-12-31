"""Open QR Studio of the offline sample account on Windows and keep its pictures."""
import json, os, subprocess, sys, tempfile
from pathlib import Path
app, out = Path(sys.argv[1]), Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
failed = 0
CASES = [("settings", ["--wait", "9"], {}),
         ("studio", ["--wait", "9", "--tap", "account-qr-code", "--wait", "6"], {}),
         ("changed", ["--wait", "9", "--tap", "account-qr-code", "--wait", "9"], {"TG_QR_LINK": "https://t.me/telegram", "TG_QR_DELAY": "3"})]
for theme in ("day", "night"):
    for name, steps, extra in CASES:
        with tempfile.TemporaryDirectory(prefix="qr-", ignore_cleanup_errors=True) as folder:
            folder = Path(folder)
            (folder / "sample").mkdir()
            env = os.environ | {"SWIFT_BACKTRACE": "enable=no", "HOME": str(folder), "XDG_CONFIG_HOME": str(folder), "XDG_DATA_HOME": str(folder), "XDG_CACHE_HOME": str(folder)} | extra
            shot, elements = out / f"{theme}-{name}.png", out / f"{theme}-{name}.json"
            command = [app, "--root", folder / "root", "--sample", folder / "sample", "--open", "settings.root", f"--{theme}", "--size", "1000x860", *steps, "--shot", shot, "--tree", elements]
            try:
                done = subprocess.run([str(p) for p in command], stdin=subprocess.DEVNULL, capture_output=True, env=env, encoding="utf-8", errors="replace", timeout=180)
                code, said = done.returncode, done.stderr
            except subprocess.TimeoutExpired as error:
                code, said = "timeout", str(error.stderr or "")
            ids = []
            if elements.exists():
                ids = sorted({str(e.get("id")) for e in json.loads(elements.read_text(encoding="utf-8")) if e.get("id")})
            print(theme, name, "exit", code, "picture", shot.exists(), "ids", len(ids), "fixture", said.count("QrFixture"), flush=True)
            if not shot.exists() or code != 0:
                failed += 1
                print("\n".join(l[:300] for l in said.splitlines()[-25:]))
            if name != "settings":
                print([i for i in ids if "code" in i or "pill" in i or "card" in i][:30])
sys.exit(1 if failed else 0)
