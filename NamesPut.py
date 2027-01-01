"""Put pages that differ from the shipped ones into the build. Use: NamesPut.py <work> <state> <base>."""
import sys
from pathlib import Path
work, state, base = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3])
for page in sorted((work / state).rglob("*.loomb")):
    package = page.parent.name if page.parent.name != "Loom" else page.parent.parent.name
    plain = work / "before" / page.relative_to(work / state)
    data = page.read_bytes()
    if plain.exists() and plain.read_bytes() == data:
        continue
    places = [base / f"{package}_{package}.bundle/Loom" / page.name] if page.name != "sessions.restricted.loomb" else list(base.rglob(page.name))
    only = sys.argv[4:]
    if page.name == "sessions.restricted.loomb" and package not in only:
        continue
    assert places and all(p.exists() for p in places), (page.name, places)
    for place in places:
        same = plain.exists() and place.read_bytes() == plain.read_bytes()
        place.write_bytes(data)
        print(state, package, page.name, "the page in the build was the same as compiled here" if same else "the page in the build differed", flush=True)
