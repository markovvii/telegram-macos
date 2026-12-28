"""Check the menu key in an authenticated, offline test account. All input is by key or row id."""
from menu import *
import traceback

def markers(log):
    return [l.strip() for l in log.read_text(errors='replace').splitlines() if l.startswith(('QA-KEY ', 'QA-ROW ', 'QA-TAP '))]

def names(nodes):
    return [n['name'] for n in nodes if n['focus']]

def check(base, name, keyname, with_event, row, peer, tap=None):
    mode='calibration-'+name
    os.environ['TG_QA_MENU_EVENT']=str(int(with_event))
    log=out/(mode+'.txt')
    with client(base,mode,tap) as (proc,w):
        if not tap:
            wait(lambda: any(n['name'].startswith(peer+',') for n in scan(proc.pid)),'chat list',17)
        if not tap:
            time.sleep(.65)
            steps=[]
            for step in range(13):
                nodes=scan(proc.pid)
                steps.append([s[:28] for s in names(nodes)])
                if any(s.startswith(peer+',') for s in names(nodes)):break
                if step!=12:
                    keys(w,'shift+Tab')
                    time.sleep(.28)
            record('tab-order',case=name,focus=steps)
            if not any(s.startswith(peer+',') for s in names(nodes)):
                shot(w,'no-focus-'+name)
                dump('no-focus-'+name,nodes)
                raise RuntimeError('No focus on '+peer+' after twelve Shift+Tabs')
            dump('focus-'+name,nodes)
            record('focus',case=name,focus=names(nodes))
            shot(w,'focus-'+name)
            keys(w,keyname)
        labels,_=inspect_menu(proc,w,name,4)
        lines=markers(log)
        record('chain',case=name,peer=peer,control=keyname,with_event=with_event,trace=lines[:8],labels=sorted(labels))
        if tap:
            assert any(line.startswith('QA-TAP end ') for line in lines),lines
        else:
            assert any(line.startswith('QA-KEY stage=true event='+str(with_event).lower()) for line in lines),lines
        present=with_event or bool(tap)
        expect='true' if present else 'false'
        assert 'QA-ROW secondary='+expect+' current='+expect in lines,lines
        if not present:
            assert not labels,labels
            return {}
        assert labels,labels
        keys(w,'Escape')
        time.sleep(.5)
        after=scan(proc.pid)
        dump('escape-'+name,after)
        shot(w,'escape-'+name)
        assert not menu_labels(after),'menu still open'
        record('dismiss',case=name,focus=names(after))
        return labels

def verify():
    bad={}
    result={}
    with tempfile.TemporaryDirectory() as h:
        base=Path(h)
        prepare(base)
        a11y(True)
        Atspi.init()
        try:
            for peer,n,keyname in (('Alice Cooper',5,'Menu'),('Alice Cooper',5,'shift+F10'),('Lab Channel',3,'Menu')):
                for with_event in (False,True):
                    label='-'.join((peer.split()[0],keyname,'event' if with_event else 'control'))
                    try:
                        result[label]=sorted(check(base,label,keyname,with_event,n,peer))
                    except Exception as e:
                        traceback.print_exc()
                        bad[label]=repr(e)[:360]
            try:
                uid=sample_id(base)
                peer,_=row_target(json.loads((out/'rows.json').read_text()))
                assert peer=='Alice Cooper',peer
                result['pointer']=sorted(check(base,'pointer','secondary',False,0,peer,uid))
            except Exception as e:
                traceback.print_exc()
                bad['pointer']=repr(e)[:360]
        finally:
            Atspi.exit()
            a11y(False)
    record('summary',results=result,errors=bad)
    assert not bad,bad
    assert result['pointer']==result['Alice-Menu-event']==result['Alice-shift+F10-event'],result

if __name__=='__main__':
    wm=sp.Popen(['openbox','--sm-disable'],stdout=sp.DEVNULL,stderr=sp.DEVNULL)
    try:verify()
    finally:
        wm.terminate()
        wm.wait(5)
