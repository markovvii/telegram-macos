import os, json, subprocess as sp, sys, time
r = os.environ["GITHUB_REPOSITORY"]
id = os.environ["NATIVE_ID"]
assert r == "markovvii/telegram-macos" and id.isdigit()
path = f"repos/{r}/actions/runs/{id}"
def api(endpoint):
    return json.loads(sp.check_output(["gh","api",endpoint]))
run = api(path)
assert run["head_sha"] == os.environ["NATIVE_HEAD"] and run["head_branch"] == "codex/qa28-wp-tests-jan01-native"
assert run["event"] == "push" and run["path"] == ".github/workflows/wp-native.yml"
required = {"exact-bridge"} | ({"exact-renderer"} if os.environ["KIND"] == "full" else set())
for i in range(50):
    items = api(path+"/artifacts")["artifacts"]
    ready = [a for a in items if a["name"] in required and not a["expired"]]
    if len(ready) == len(required) and {a["name"] for a in ready} == required:
        for a in ready:
            assert a["workflow_run"]["head_sha"] == run["head_sha"] and a["digest"].startswith("sha256:")
            print(a["id"],a["name"],a["digest"])
        break
    if i%4 == 0:
        print("Waiting on the matching build", id, sorted(required - {a["name"] for a in ready}),flush=True)
        if api(path)["status"] == "completed": sys.exit("Matching artifacts unavailable")
    time.sleep(30)
else:
    sys.exit("The exact dependencies are not ready")
