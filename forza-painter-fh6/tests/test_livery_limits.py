import copy
import json
import time
from pathlib import Path
from types import SimpleNamespace
import pytest
import livery_limits as limits
from livery_limits import DEFAULT_LIMIT, STOCK_LIMITS, LimitConfig, LiveryLimitBridge, parse_limit, validate_plan
from proton_import import ImportBridgeError, checksum
from livery_limits_ui import LiveryLimitsUI


def plan(values=None):
    return {'format':limits.PLAN_FORMAT,'pid':340,'process_creation':123456789,
            'scanned_at':int(time.time()),'tables':[{'address':'0x10112','values':list(values or STOCK_LIMITS)}]}


@pytest.mark.parametrize('value,expected',[('10000',10000),('30000',30000),(' 17500 ',17500),('3000',3000)])
def test_custom_limits(value,expected):assert parse_limit(value)==expected


@pytest.mark.parametrize('value',['10k','30,000','1.5','-1','2999','30001',True,'１００００'])
def test_invalid_limits(value):
    with pytest.raises(ImportBridgeError):parse_limit(value)


@pytest.mark.parametrize('kind',['old','future','mixed','duplicate','unaligned','overflow','bad_values','bool_pid','missing'])
def test_invalid_plans(kind):
    p=plan()
    if kind=='old':p['scanned_at']-=602
    elif kind=='future':p['scanned_at']+=10
    elif kind=='mixed':p['tables'].append({'address':'0x20112','values':[10000]*11})
    elif kind=='duplicate':p['tables']*=2
    elif kind=='unaligned':p['tables'][0]['address']='0x10113'
    elif kind=='overflow':p['tables'][0]['address']='0xffffffffffffffff'
    elif kind=='bad_values':p['tables'][0]['values']=[True]*11
    elif kind=='bool_pid':p['pid']=True
    else:p.pop('process_creation')
    with pytest.raises(ImportBridgeError):validate_plan(p)


class FakeProcess:
    def __init__(self,command,report,code=0):self.command=command;self.report=report;self.returncode=code
    def communicate(self,**kwargs):
        path=self.command[self.command.index('--report')+1]
        Path(path[2:].replace('\\','/')).write_text(json.dumps(self.report))
        return 'helper output',None


def setup_bridge(tmp_path,monkeypatch,report):
    monkeypatch.setattr(limits,'ROOT',tmp_path)
    helper=tmp_path/'limits helper.exe';helper.write_bytes(b'test fixture only')
    config=LimitConfig(helper=helper)
    monkeypatch.setattr(LimitConfig,'validate',lambda self:None)
    calls=[]
    def spawn(command,**kwargs):
        calls.append((command,kwargs));return FakeProcess(command,report)
    return LiveryLimitBridge(config,spawn=spawn),calls


def test_scan_is_read_only_and_keeps_reports(tmp_path,monkeypatch):
    b,calls=setup_bridge(tmp_path,monkeypatch,{'ok':True,'action':'scan','plan':plan()})
    session=b.run('scan')
    command,kwargs=calls[0]
    assert command[command.index('--action')+1]=='scan'
    assert '--plan' not in command and '--write' not in command
    assert command[:4]==['protontricks-launch','--no-runtime','--appid','2483190']
    assert not kwargs.get('shell')
    assert session['sha256']==checksum(session['path'])
    assert (Path(session['run_dir'])/'request.json').exists()


def test_apply_and_restore_verify_reports(tmp_path,monkeypatch):
    b,_=setup_bridge(tmp_path,monkeypatch,{'ok':True,'action':'scan','plan':plan()})
    session=b.run('scan')
    for action,values in [('apply',[17500]*11),('restore',STOCK_LIMITS)]:
        b.spawn=lambda command,**kwargs:FakeProcess(command,{'ok':True,'action':action,'plan':plan(values)})
        session=b.run(action,17500,session)
        assert session['plan']['tables'][0]['values']==values


@pytest.mark.parametrize('kind',['tampered_file','helper_changed','prefix_changed'])
def test_changed_session_never_starts_write(tmp_path,monkeypatch,kind):
    b,calls=setup_bridge(tmp_path,monkeypatch,{'ok':True,'action':'scan','plan':plan()});s=b.run('scan')
    if kind=='tampered_file':Path(s['path']).write_text('{}')
    elif kind=='helper_changed':b.config.helper.write_bytes(b'changed')
    else:s['appid']='123'
    with pytest.raises(ImportBridgeError):b.run('apply',10000,s)
    assert len(calls)==1


@pytest.mark.parametrize('kind',['wrong_pid','wrong_token','wrong_address','wrong_values','helper_failure'])
def test_incomplete_write_is_not_success(tmp_path,monkeypatch,kind):
    b,_=setup_bridge(tmp_path,monkeypatch,{'ok':True,'action':'scan','plan':plan()});s=b.run('scan')
    report={'ok':True,'action':'apply','plan':plan([10000]*11)}
    if kind=='wrong_pid':report['plan']['pid']+=1
    elif kind=='wrong_token':report['plan']['process_creation']+=1
    elif kind=='wrong_address':report['plan']['tables'][0]['address']='0x20112'
    elif kind=='wrong_values':report['plan']['tables'][0]['values']=[30000]*11
    else:report.update(ok=False,error='recovery is unverified')
    b.spawn=lambda command,**kwargs:FakeProcess(command,report)
    with pytest.raises(ImportBridgeError):b.run('apply',10000,s)


def test_ui_guard_prevents_overlap():
    notes=[]
    fake=SimpleNamespace(bridge_busy=True,generation_running=False,region_workflow_running=False,livery_note=SimpleNamespace(set=notes.append))
    LiveryLimitsUI._start_livery(fake,'apply')
    assert notes==['Wait for the current operation to finish.']


def test_ui_write_requires_scan(monkeypatch):
    notes=[]
    fake=SimpleNamespace(bridge_busy=False,generation_running=False,region_workflow_running=False,livery_note=SimpleNamespace(set=notes.append),
                         livery_limit=SimpleNamespace(get=lambda:'10000'),livery_appid=SimpleNamespace(get=lambda:'2483190'),livery_session=None)
    monkeypatch.setattr(LimitConfig,'validate',lambda self:None)
    LiveryLimitsUI._start_livery(fake,'apply')
    assert notes==['Scan the game limits first.']


def test_restore_does_not_depend_on_editable_target(monkeypatch):
    notes=[];threads=[]
    fake=SimpleNamespace(bridge_busy=False,generation_running=False,region_workflow_running=False,livery_note=SimpleNamespace(set=notes.append),
                         livery_limit=SimpleNamespace(get=lambda:'invalid target'),livery_appid=SimpleNamespace(get=lambda:'2483190'),livery_session={'plan':{}},
                         _invalidate_import_plan=lambda:None,_set_bridge_busy=lambda busy:None,_livery_worker=lambda *a:None)
    monkeypatch.setattr(LimitConfig,'validate',lambda self:None)
    class Thread:
        def __init__(self,**kw):threads.append(kw)
        def start(self):pass
    import livery_limits_ui
    monkeypatch.setattr(livery_limits_ui.threading,'Thread',Thread)
    LiveryLimitsUI._start_livery(fake,'restore')
    assert threads[0]['args'][1:3]==('restore',DEFAULT_LIMIT)
