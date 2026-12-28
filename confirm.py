import json,sys
from pathlib import Path
src,phase=sys.argv[1:]
data=json.loads(Path(src).read_text())
failed={t['name']:t['error'] for t in data['tests'] if t.get('error')}
print(phase,data['passed'],'passed',data['failed'],'failed',[(k,v[:185]) for k,v in failed.items()][:6])
assert len(data['tests'])==(18 if phase=='search' else 4)
assert data['failed']==len(failed)
expected={'Shift+Tab wraps to the last section and then goes to the previous one'}
if phase=='before':
 assert set(failed)==expected
else:
 assert not failed
