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
    if d.get("missing") or not d.get("elements"): return None
    return {k:d.get(k) for k in ("elements","missing","emitted","events","actions")}

results={}
for version in ['before','after']:
    if version=='after':sp.run(['git','apply','../checks/pager.patch'],check=True)
    for direction,case in [('ltr',[]),('rtl',['--case','rtl'])]:
        for theme,night in [('day',[]),('night',['--night'])]:
            for what,steps in [('open',[]),('tap',['--steps',json.dumps([{'press':'search-tab.512'}])])]:
                key=direction+'-'+theme+'-'+what
                results[version,key]=check(version+'-'+key,case+night+steps)
mismatches=[key for v,key in results if v=='before' and (not results[v,key] or results[v,key]!=results['after',key])]
print("Differences or unreadable results",mismatches)
assert not mismatches
