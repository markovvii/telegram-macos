import json, os, subprocess as sp
from pathlib import Path
w=Path(os.environ['RUNNER_TEMP'])/'driver'

def check(name, flags):
    proc=sp.run(['tools/loom/loom','drive','chatlist.search-tabs',*flags,'--json'],capture_output=True,timeout=85)
    (w/(name+'.json')).write_bytes(proc.stdout)
    (w/(name+'.log')).write_bytes(proc.stderr)
    print(name,proc.returncode,proc.stdout[:120],proc.stderr[-195:],flush=True)
    if proc.returncode: return None
    d=json.loads(proc.stdout)
    if d.get("missing"): return None
    if name.endswith("-tap"):
        if [step["action"] for step in d.get("steps", [])]!=["press"]:return None
        if d["steps"][0]["effects"]!=[{"events":["selectTab"]}]:return None
    else:
        if [row["id"] for row in d.get("elements", []) if row["role"]=="radioButton"]!=["search-tab.-4","search-tab.256","search-tab.512"]:return None
    for hit in d.get("findings",[]):
        file,line,column=hit["source"].rsplit(":",2)
        if name.startswith("after-") and file.endswith("chatlist.search-tabs.loom") and int(line)>=109:
            hit["source"]=f"{file}:{int(line)-10}:{column}"
    return d

results={}
for version in ['before','after']:
    if version=='after':sp.run(['git','apply','../checks/pager-focus.patch'],check=True)
    for direction,case in [('ltr',[]),('rtl',['--case','rtl'])]:
        for theme,night in [('day',[]),('night',['--night'])]:
            for what,steps in [('open',[]),('tap',['--steps',json.dumps([{'press':'search-tab.512'}])])]:
                key=direction+'-'+theme+'-'+what
                results[version,key]=check(version+'-'+key,case+night+steps)
mismatches=[key for v,key in results if v=='before' and (not results[v,key] or results[v,key]!=results['after',key])]
print("Differences or unreadable results",mismatches)
assert not mismatches
