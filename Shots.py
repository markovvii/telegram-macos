import json, subprocess, sys
from pathlib import Path
import qrcode
app, out = Path(sys.argv[1]), Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
def code(link):
    q = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_Q, border=0)
    q.add_data(link); q.make(fit=True)
    rows = [[bool(v) for v in row] for row in q.get_matrix()]
    n = len(rows)
    logo = lambda x, y: ((x - (n - 1) / 2) ** 2 + (y - (n - 1) / 2) ** 2) ** .5 < n * .135 + .5
    d = "".join(f"M{x*12} {y*12}h12v12h-12Z" for y in range(n) for x in range(n) if rows[y][x] and not logo(x, y))
    return {"rows": rows, "shape": [f"M0 0L0 0M{n*12} {n*12}L{n*12} {n*12}" + d], "logo": 200 * (n * .27 - 1.3) / n}
folder = app / "packages/QrStudioUI/Sources/QrStudioUI/Loom"
path = folder / "qr.studio.mock.json"
saved = path.read_text()
mock = json.loads(saved)
mock["state"]["data"].update(code=code("https://t.me/telegram"), plane="")
second = json.loads(json.dumps(mock["state"]["data"])); second["code"] = code("https://t.me/durov")
mock["scenarios"] = {"changed": {"actions": [{"set": {"data": second}}, {"advance": 100}]}, "after": {"actions": [{"set": {"data": second}}, {"advance": 2300}]}}
try:
    path.write_text(json.dumps(mock))
    for name in (None, "changed", "after"):
        args = ["bash", "tools/loom/loom", "shot", str(path.with_name("qr.studio.loom").relative_to(app))] + (["--scenario", name] if name else []) + [str(out / f"{name or 'code'}.png")]
        r = subprocess.run(args, cwd=app, capture_output=True, text=True)
        print(name, r.returncode, (r.stdout + r.stderr)[-1500:])
finally:
    path.write_text(saved)
