import json,sys
from pathlib import Path
w=Path(sys.argv[1])
rows={}
for side in ('before','after'):
    report=json.loads((w/side/'menu-report.json').read_text())
    assert not report['errors'] and not report['missing']
    rows[side]=report['rows']
    assert len(rows[side])==11
    selected=[r for r in rows[side] if r['dst']=='select chats']
    assert len(selected)==2
    print(side,'select',[(r['frames'],r['whole'],r['left_image_ids']['select chats'],r['path_ids']['select chats'],r['calls']['total'],r['painted']['total']) for r in selected])
    for r in selected:
        assert r['used']>0
        if side=='before':
            assert r['left_image_ids']['select chats']>5
        else:
            assert r['left_image_ids']['select chats']<=1 and r['path_ids']['select chats'] in (1,2)
assert json.loads((w/'before/menu-report.json').read_text())['targets']==json.loads((w/'after/menu-report.json').read_text())['targets']
for a,b in zip(rows['before'],rows['after']):
    assert (a['src'],a['dst'])==(b['src'],b['dst'])
    if a['dst']=='select chats':
        assert b['calls']['total']<a['calls']['total'] and b['painted']['total']<a['painted']['total']
