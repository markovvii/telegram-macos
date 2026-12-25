"""Run the real checker and accept only a complete, isolated AIAssistantUI result."""
import json
import os
from pathlib import Path
import subprocess as sp
import sys

package = "AIAssistantUI"
file = "tools/lint-linux.baseline.json"
logs = Path(".trial/logs")
before = json.loads(sp.check_output(["git", "show", "HEAD:" + file]))
if json.loads(Path(file).read_text()) != before:
    sys.exit("The baseline must be untouched before running the checker")
if package not in json.loads(Path("tools/test-linux-packages.json").read_text())["engine"]:
    sys.exit("AIAssistantUI is missing from engine packages")
result = sp.run(["python3", "-B", "tools/lint-linux", "--engine", os.environ["TELEGRAM_ENGINE"],
                 "--update-baseline", "--json", package], stdout=sp.PIPE)
(logs / "lint-linux.json").write_bytes(result.stdout)
try:
    report = json.loads(result.stdout)
except ValueError:
    print(result.stdout[-1600:].decode(errors="replace"))
    sys.exit("Missing JSON report from lint-linux")
rows = report["packages"].get(package, {})
for name, row in rows.items():
    print(name, row["state"], row.get("by", []), *row.get("errors", [])[:8], sep="\n")
for name, errors in report.get("outside", {}).items():
    print(name, *errors[:6], sep="\n")
if result.returncode or report.get("failed") or package not in rows or any(row["state"] != "passed" for row in rows.values()):
    sys.exit("The whole module must pass including its unrecorded sources")
after = json.loads(Path(file).read_text())
if package not in after["packages"] or package not in after["modules"].get(package, []):
    sys.exit("The checker did not record the complete package")
for key in ("packages", "modules"):
    if set(after[key]) != set(before[key]) | {package}:
        sys.exit(f"Unexpected {key} changes: {set(after[key]) ^ (set(before[key]) | {package})}")
for name, modules in before["modules"].items():
    allowed = set(modules) | ({package} if name == package else set())
    if set(after["modules"][name]) != allowed:
        sys.exit(f"Unexpected module changes for {name}: {set(after['modules'][name]) ^ allowed}")
if after["total"] != sum(map(len, after["modules"].values())):
    sys.exit("Invalid total")
sp.run(["git", "diff", "--check", "--", file], check=True)
patch = sp.check_output(["git", "diff", "--", file])
if not patch:
    sys.exit("No new passing module was recorded")
(logs / "baseline.patch").write_bytes(patch)
print(patch.decode())
