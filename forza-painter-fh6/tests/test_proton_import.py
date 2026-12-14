import copy
import json
from pathlib import Path

import pytest

from proton_import import (BridgeConfig, ImportBridgeError, ProtonImportBridge,
                           make_import_payload, select_candidate, windows_path)


def geometry(tmp_path, alpha=255):
    path = tmp_path / "geometry.json"
    path.write_text(json.dumps({"shapes": [
        {"type": 1, "data": [0, 0, 128, 64], "color": [1, 2, 3, alpha]},
        {"type": 16, "data": [20, 30, 63, 126, 45], "color": [200, 100, 50, 255]},
    ]}))
    return path


def report():
    return {"pid": 340, "count": 100, "process": {"name": "ForzaHorizon6.exe"}, "candidates": [{
        "group": "0x100010000", "table": "0x100020000", "vector_ok": True,
        "vector_count": 100, "capacity_count": 100, "valid_ptrs": 100,
        "sample_ok_count": 40, "shape_id_counts_all": {"102": 100},
    }]}


def test_coordinate_conversion_matches_existing_importer(tmp_path):
    payload = make_import_payload(geometry(tmp_path), 100)
    bg, ellipse = payload["shapes"][:2]
    assert bg["data"][:4] == [64, -32, 128 / 127, 64 / 127]
    assert ellipse["data"] == [20, -30, 1, 2, 315, 0, 0]
    assert ellipse["type_word"] == 102
    assert payload["visible_layers"] == 2
    assert len(payload["shapes"]) == 6
    assert all(s["mask"] for s in payload["shapes"][-4:])


def test_transparent_canvas_is_not_imported(tmp_path):
    payload = make_import_payload(geometry(tmp_path, alpha=0), 100)
    assert payload["visible_layers"] == 1
    assert len(payload["shapes"]) == 5


def test_omitting_bounds_keeps_only_the_original_geometry(tmp_path):
    path = geometry(tmp_path)
    standard = make_import_payload(path, 100)
    plain = make_import_payload(path, 100, include_bounds=False)
    assert standard["bounds_layers"] == 4
    assert plain["bounds_layers"] == 0
    assert plain["shapes"] == standard["shapes"][:-4]
    assert len(plain["shapes"]) == plain["visible_layers"] == 2
    assert not any(shape["mask"] for shape in plain["shapes"])


def test_no_bounds_uses_the_full_template_capacity(tmp_path):
    path = geometry(tmp_path)
    data = json.loads(path.read_text())
    data["shapes"] += [data["shapes"][1]] * 98
    path.write_text(json.dumps(data))
    assert len(make_import_payload(path, 100, include_bounds=False)["shapes"]) == 100
    with pytest.raises(ImportBridgeError, match="104 layers"):
        make_import_payload(path, 100)


def test_oversized_geometry_is_rejected_without_trimming(tmp_path):
    path = geometry(tmp_path)
    data = json.loads(path.read_text())
    data["shapes"] += [data["shapes"][1]] * 100
    path.write_text(json.dumps(data))
    with pytest.raises(ImportBridgeError, match="No shapes were trimmed"):
        make_import_payload(path, 100)


@pytest.mark.parametrize("value", [float('nan'),float('inf')])
def test_nonfinite_geometry_is_rejected(tmp_path, value):
    path = geometry(tmp_path)
    data = json.loads(path.read_text());data["shapes"][1]["data"][0] = value
    path.write_text(json.dumps(data))
    with pytest.raises(ImportBridgeError, match="invalid coordinates"):
        make_import_payload(path, 100)


def test_typecode_json_is_not_silently_normalized(tmp_path):
    path = geometry(tmp_path)
    data = json.loads(path.read_text());data["shapes"][1]["type"] = 1048678
    path.write_text(json.dumps(data))
    with pytest.raises(ImportBridgeError, match="type 1/16"):
        make_import_payload(path,100)


def test_unique_valid_template_is_selected():
    r = report()
    assert select_candidate(r,100) == r["candidates"][0]


@pytest.mark.parametrize("field,value", [("vector_count",99),("vector_ok",False),("sample_ok_count",7),("valid_ptrs",99),("capacity_count",99),("shape_id_counts_all",{"102":89})])
def test_weak_template_is_rejected(field,value):
    r=report();r["candidates"][0][field]=value
    with pytest.raises(ImportBridgeError,match="exactly one"):
        select_candidate(r,100)


def test_ambiguous_templates_are_rejected():
    r=report();other=copy.deepcopy(r["candidates"][0]);other["group"]="0x200000000";r["candidates"].append(other)
    with pytest.raises(ImportBridgeError,match="Found 2"):
        select_candidate(r,100)


def test_wrong_process_is_rejected():
    r=report();r["process"]["name"]="other.exe"
    with pytest.raises(ImportBridgeError,match="unexpected process"):
        select_candidate(r,100)


def test_wine_path_preserves_spaces_and_unicode(tmp_path):
    path=tmp_path/'my vinyl'/"車.json"
    assert windows_path(path)=="Z:"+str(path).replace('/', '\\')


def test_dry_run_never_contains_write_flag(tmp_path):
    plan={"run_dir":str(tmp_path),"prepared":str(tmp_path/'input.json'),"pid":340,"table":"0x1000","count":100}
    bridge=ProtonImportBridge()
    assert '--write' not in bridge.import_args(plan,'dry-run')
    assert '--write' in bridge.import_args(plan,'write',write=True)


def test_helper_report_failure_is_not_treated_as_success(tmp_path):
    plan={"run_dir":str(tmp_path),"pid":340,"layers":10,"table":"0x1000"}
    (tmp_path/'write-report.json').write_text(json.dumps({"pid":340,"table":"0x1000","write":True,"failure_count":1,"partial_clear_count":0,"unsupported_shape_count":0,"imported_layer_count":10}))
    with pytest.raises(ImportBridgeError,match="complete import"):
        ProtonImportBridge().validate_import_report(plan,'write',True)


def test_readback_detects_wrong_type_and_visible_unused_layers():
    expected=[{"type_word":102,"color":[1,2,3,255],"mask":False,"data":[1,2,3,4,5,0]}]
    actual=copy.deepcopy(expected);actual[0]["type_word"]=101
    with pytest.raises(ImportBridgeError,match="layer 1"):
        ProtonImportBridge.verify_shapes(actual,expected)
    actual=copy.deepcopy(expected)+copy.deepcopy(expected)
    with pytest.raises(ImportBridgeError,match="Unused layer"):
        ProtonImportBridge.verify_shapes(actual,expected)


def test_incomplete_backup_is_rejected(tmp_path):
    path=tmp_path/'backup.json';path.write_text(json.dumps({"pid":340,"layers":[]}))
    with pytest.raises(ImportBridgeError,match="incomplete"):
        ProtonImportBridge().validate_backup({"pid":340,"count":100,"table":"0x1000"},path)


def test_changed_prepared_file_cannot_be_written(tmp_path, monkeypatch):
    config=BridgeConfig(executable=tmp_path/'painter.exe')
    path=tmp_path/'prepared.json';path.write_text('{}')
    plan={"appid":config.appid,"executable":str(config.executable.resolve()),"prepared":str(path),"sha256":"wrong"}
    bridge=ProtonImportBridge(config)
    monkeypatch.setattr(bridge,'run_helper',lambda *a,**k:pytest.fail('must not start a helper'))
    with pytest.raises(ImportBridgeError,match="changed"):
        bridge.apply(plan)


def test_changed_template_is_rejected_before_any_write(tmp_path,monkeypatch):
    from proton_import import checksum
    import time
    path=tmp_path/'prepared.json';path.write_text('{}')
    (tmp_path/'plan.json').write_text('{}')
    config=BridgeConfig(executable=tmp_path/'painter.exe')
    plan={"run_dir":str(tmp_path),"appid":config.appid,"executable":str(config.executable.resolve()),
          "prepared":str(path),"sha256":checksum(path),"created":time.time()}
    row={"ptr":"0x1000","data":[0,0,1,1,0,0],"color":[255]*4,"type_word":102,"mask":False}
    (tmp_path/'before-report.json').write_text(json.dumps({"layers":[row]}))
    def snapshot(*args):
        changed=copy.deepcopy(row);changed['color']=[0,0,0,255]
        (tmp_path/'prewrite-report.json').write_text(json.dumps({"layers":[changed]}))
    bridge=ProtonImportBridge(config)
    monkeypatch.setattr(bridge,'snapshot',snapshot)
    monkeypatch.setattr(bridge,'run_helper',lambda *a,**k:pytest.fail('must not write'))
    with pytest.raises(ImportBridgeError,match="template changed"):
        bridge.apply(plan)
    assert not (tmp_path/'write-started.json').exists()


def test_restore_refuses_changed_layer_pointers(tmp_path,monkeypatch):
    config=BridgeConfig(executable=tmp_path/'painter.exe')
    plan={"run_dir":str(tmp_path),"appid":config.appid,"executable":str(config.executable.resolve())}
    (tmp_path/'write-started.json').write_text('{}')
    (tmp_path/'before.json').write_text('{"shapes":[]}')
    (tmp_path/'before-report.json').write_text('{"layers":[{"ptr":"0x1000"}]}')
    def snapshot(*args):
        (tmp_path/'pre-restore-report.json').write_text('{"layers":[{"ptr":"0x2000"}]}')
    bridge=ProtonImportBridge(config)
    monkeypatch.setattr(bridge,'snapshot',snapshot)
    monkeypatch.setattr(bridge,'run_helper',lambda *a,**k:pytest.fail('must not write stale addresses'))
    with pytest.raises(ImportBridgeError,match="pointers changed"):
        bridge.restore(plan)


def test_import_template_limit(tmp_path):
    path = geometry(tmp_path)
    assert make_import_payload(path, 3000)["visible_layers"] == 2
    with pytest.raises(ImportBridgeError, match="100–3000"):
        make_import_payload(path, 3001)
