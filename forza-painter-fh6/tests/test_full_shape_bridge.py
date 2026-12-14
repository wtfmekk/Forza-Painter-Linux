"""Lossless full-shape bridge validation and read-only export orchestration."""
import ctypes
import importlib.util
import json
from pathlib import Path
import pytest
from proton_import import (BridgeConfig, ImportBridgeError, ProtonImportBridge,
                          make_import_payload, make_typecode_payload, select_candidate)
from fh6_vinyl_resources import VINYL_TYPE_BASES, vinyl_resource_roots
def report():
    return {'pid':340,'count':100,'process':{'name':'ForzaHorizon6.exe'},'candidates':[{
        'group':'0x100010000','table':'0x100020000','vector_ok':True,'vector_count':100,
        'capacity_count':100,'valid_ptrs':100,'sample_ok_count':40,'shape_id_counts_all':{'102':100}}]}


def payload():
    return {'format':'fh6_typecode_json_export_v1','shapes':[
        {'type':1048697,'type_word':121,'data':[10,-20,-1.2,2.5,37,-0.3,0],'color':[255,128,0,255],'mask':False},
        {'type':1050477,'data':[4,7,1,1,-30,0.2,1],'color':[0,255,255,220],'mask':True},
        {'type':1048677,'data':[0,0,0,0,0,0,0],'color':[0,0,0,0]}]}


def test_roundtrip_keeps_transparency_masks_signed_scale_skew_and_order(tmp_path):
    raw=payload(); path=tmp_path/'shapes.json';path.write_text(json.dumps(raw))
    converted=make_import_payload(path,100,include_bounds=True)
    assert len(converted['shapes'])==3
    assert converted['bounds_layers']==0 and converted['mask_layers']==1 and converted['visible_layers']==1
    for a,b in zip(converted['shapes'],raw['shapes']):
        assert a['data']==b['data'] and a['color']==b['color'] and a['type']==b['type']
    assert make_typecode_payload(converted,100)['shapes']==converted['shapes']


@pytest.mark.parametrize('change', [
    {'type':0x10ffff}, {'type':True}, {'type_word':102}, {'type_word':True},
    {'data':[0,0,1,1,float('nan')]}, {'data':[0,0,1,1,float('inf')]},
    {'data':[True,0,1,1,0]}, {'data':[0,0,1,1,0,0,2]},
    {'data':[0,0,1,1,0,0,1], 'mask':False}, {'color':[0,0,256,255]},
    {'color':[True,0,0,255]}, {'data':[0,0,1,1]},
])
def test_invalid_full_shapes_rejected(tmp_path,change):
    raw=payload();raw['shapes'][0].update(change)
    path=tmp_path/'bad.json';path.write_text(json.dumps(raw))
    with pytest.raises(ImportBridgeError):make_import_payload(path,100)


def test_capacity_preserves_transparent_layers():
    raw=payload();raw['shapes']*=34
    with pytest.raises(ImportBridgeError,match='102 layers'):make_typecode_payload(raw,100)


def test_export_candidate_can_be_non_circle_but_must_be_unique():
    r=report();r['candidates'][0]['shape_id_counts_all']={'121':100}
    assert select_candidate(r,100,require_circles=False)==r['candidates'][0]
    with pytest.raises(ImportBridgeError):select_candidate(r,100)
    r['candidates'].append(dict(r['candidates'][0],group='0x200000000'))
    with pytest.raises(ImportBridgeError,match='Found 2'):select_candidate(r,100,require_circles=False)


def test_export_is_read_only_and_cannot_overwrite(tmp_path,monkeypatch):
    b=ProtonImportBridge(); calls=[]
    monkeypatch.setattr(b,'locate',lambda count,**kw: {'run_dir':str(tmp_path),'count':count})
    def snapshot(plan,name):calls.append(name); return payload()
    monkeypatch.setattr(b,'snapshot',snapshot)
    monkeypatch.setattr(b,'run_helper',lambda *a,**kw:pytest.fail('write helper called'))
    path=b.export(100,tmp_path/'export.json')
    assert json.loads(path.read_text())==payload() and calls==['export']
    with pytest.raises(ImportBridgeError,match='already exists'):b.export(100,path)
    assert calls==['export']


def test_all_bundled_resources_survive_helper_parser(tmp_path,monkeypatch):
    shapes=[]
    for root in vinyl_resource_roots():
        if not root.exists():continue
        for family,base in VINYL_TYPE_BASES.items():
            for path in sorted((root/family).glob('*')):
                if path.name.isdigit() and 1<=int(path.name)<=80:
                    shapes.append({'type':base+int(path.name)-1,'data':[1,-2,-0.5,1.5,27,-0.25,1], 'color':[4,8,12,64], 'mask':True})
        break
    assert len(shapes)>1000
    converted=make_typecode_payload({'shapes':shapes},3000)
    path=tmp_path/'all.json';path.write_text(json.dumps(converted))
    class DLL:
        def __getattr__(self,name):return lambda *a:pytest.fail('Windows memory API called')
    monkeypatch.setattr(ctypes,'WinDLL',lambda *a,**k:DLL(),raising=False)
    spec=importlib.util.spec_from_file_location('helper_parser',Path(__file__).resolve().parents[1]/'src/fh6_typecode_import.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    parsed,skipped=module.load_shapes(path,allow_unknown_low_byte=True)
    assert not skipped and len(parsed)==len(shapes)
    for a,b in zip(parsed,shapes):
        assert a['shape_word']==b['type']-0x100000
        assert [a[k] for k in ('x','y','sx','sy','rotation','skew')]==b['data'][:6]
        assert a['color']==b['color'] and a['mask'] is True


def test_restore_uses_full_typecodes_and_verifies_all_layers(tmp_path,monkeypatch):
    cfg=BridgeConfig(executable=tmp_path/'painter.exe')
    plan={'run_dir':str(tmp_path),'count':3,'pid':9,'table':'0x1000','appid':cfg.appid,'executable':str(cfg.executable.resolve()),'prepared_format':'linux_geometry_import_v1'}
    (tmp_path/'write-started.json').write_text('{}')
    (tmp_path/'before.json').write_text(json.dumps(payload()))
    rows=[{'ptr':hex(0x2000+i*0x140),'raw_hex':'00'*0x140} for i in range(3)]
    (tmp_path/'before-report.json').write_text(json.dumps({'layers':rows}))
    b=ProtonImportBridge(cfg);calls=[]
    def snapshot(plan,name):
        (tmp_path/f'{name}-report.json').write_text(json.dumps({'layers':rows}))
        return make_typecode_payload(payload(),3)
    monkeypatch.setattr(b,'snapshot',snapshot)
    monkeypatch.setattr(b,'run_helper',lambda h,args,d:calls.append(args))
    monkeypatch.setattr(b,'validate_import_report',lambda *a,**k:None)
    b.restore(plan)
    assert '--allow-unknown-low-byte' in calls[0] and '--write' in calls[0]
    assert (tmp_path/'restored-verified.json').exists()


def test_unmarked_memory_shapes_supported_but_unknown_coordinates_rejected(tmp_path):
    raw=payload();raw.pop('format')
    path=tmp_path/'handmade.json';path.write_text(json.dumps(raw))
    assert len(make_import_payload(path,100)['shapes'])==3
    raw['coordinate_model']='unknown_pixel_coordinates'
    path.write_text(json.dumps(raw))
    with pytest.raises(ImportBridgeError,match='coordinate model'):make_import_payload(path,100)


def test_restore_rejects_tampered_backup_before_live_read(tmp_path,monkeypatch):
    cfg=BridgeConfig(executable=tmp_path/'painter.exe')
    plan={'run_dir':str(tmp_path),'appid':cfg.appid,'executable':str(cfg.executable.resolve()),'backup_sha256':'wrong'}
    (tmp_path/'write-started.json').write_text('{}');(tmp_path/'before.json').write_text('{}')
    b=ProtonImportBridge(cfg)
    monkeypatch.setattr(b,'snapshot',lambda *a:pytest.fail('must stop before live read'))
    with pytest.raises(ImportBridgeError,match='backup changed'):b.restore(plan)
