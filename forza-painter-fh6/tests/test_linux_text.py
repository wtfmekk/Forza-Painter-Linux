import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from text import fonts
from proton_import import ImportBridgeError, make_import_payload


@pytest.fixture(autouse=True)
def clear_fonts():
    fonts.clear_font_discovery_cache()
    yield
    fonts.clear_font_discovery_cache()


def test_fontconfig_reads_names_and_paths_with_spaces_and_unicode(tmp_path):
    file = tmp_path / "日本語 font.ttf";file.touch()
    output = f"Test Font\tBold\t{file}\nnot a font record\n"
    assert fonts._parse_fontconfig_entries(output) == {"Test Font Bold": file}


def test_font_discovery_falls_back_when_fontconfig_is_missing(tmp_path, monkeypatch):
    folder = tmp_path / "fonts";folder.mkdir()
    file = folder / "custom.otf";file.touch()
    (folder / "ignore.txt").touch()
    monkeypatch.setattr(fonts, "_linux_font_directories", lambda: (folder,))
    def missing(*args, **kwargs):
        raise FileNotFoundError("fc-list")
    monkeypatch.setattr(fonts.subprocess, "run", missing)
    assert list(fonts._linux_font_entries().values()) == [file]


def test_font_list_is_cached_and_refreshable(tmp_path, monkeypatch):
    file = tmp_path / "font.ttf";file.touch()
    calls=[]
    def listing(*args,**kwargs):
        calls.append(args)
        return SimpleNamespace(returncode=0,stdout=f"DejaVu Sans\tBook\t{file}\n")
    monkeypatch.setattr(fonts.subprocess,"run",listing)
    assert fonts._linux_font_entries()
    assert fonts._linux_font_entries()
    assert len(calls)==1
    fonts.clear_font_discovery_cache()
    assert fonts._linux_font_entries()
    assert len(calls)==2


def test_linux_font_folder_uses_xdg_and_opens_without_a_shell(tmp_path,monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME",str(tmp_path))
    calls=[]
    monkeypatch.setattr(fonts.subprocess,"Popen",lambda *args,**kwargs:calls.append((args,kwargs)))
    fonts.open_system_font_settings()
    assert (tmp_path/'fonts').is_dir()
    assert calls[0][0][0]==['xdg-open',str(tmp_path/'fonts')]
    assert not calls[0][1].get('shell',False)


def text_json(tmp_path, **changes):
    payload={"format":"fh6_text_typecode_v1","coordinate_model":"forza_painter_text_trace_v1",
             "shapes":[{"type":1048677,"data":[20,30,0.5,0.25,45,0,0],"color":[200,100,50,255]}]}
    payload.update(changes)
    path=tmp_path/'text.json';path.write_text(json.dumps(payload));return path


def test_text_coordinates_are_converted_exactly_once(tmp_path):
    from pixel_art_geometry import is_scaled_trace_payload
    payload=make_import_payload(text_json(tmp_path),100)
    assert payload['shapes'][0]['data']==[20,-30,0.5,0.25,315,0,0]
    assert payload['visible_layers']==1
    assert payload['mask_layers']==0
    assert not is_scaled_trace_payload(payload)


def test_text_masks_are_preserved_without_adding_image_bounds(tmp_path):
    path=text_json(tmp_path)
    raw=json.loads(path.read_text())
    mask=dict(raw['shapes'][0],mask=True,mask_role='boundary',data=[1,2,3,4,0,0,1])
    raw['shapes'].append(mask);path.write_text(json.dumps(raw))
    for bounds in (False,True):
        payload=make_import_payload(path,100,include_bounds=bounds)
        assert len(payload['shapes'])==2
        assert payload['visible_layers']==1
        assert payload['bounds_layers']==payload['mask_layers']==1
        assert payload['shapes'][1]['mask']


def test_unsupported_text_coordinate_model_is_rejected(tmp_path):
    with pytest.raises(ImportBridgeError,match='coordinate model'):
        make_import_payload(text_json(tmp_path,coordinate_model='unknown'),100)


def test_text_capacity_is_rejected_without_trimming(tmp_path):
    path=text_json(tmp_path);raw=json.loads(path.read_text());raw['shapes']*=101
    path.write_text(json.dumps(raw))
    with pytest.raises(ImportBridgeError,match='No shapes were trimmed'):
        make_import_payload(path,100)


def test_unknown_text_shape_is_rejected(tmp_path):
    path=text_json(tmp_path);raw=json.loads(path.read_text());raw['shapes'][0]['type']=0x1fffff
    path.write_text(json.dumps(raw))
    with pytest.raises(ImportBridgeError,match='catalog/resources'):
        make_import_payload(path,100)


def test_empty_cjk_font_selection_resolves_without_recursion(tmp_path,monkeypatch):
    file=tmp_path/'font.ttf';file.touch()
    font=fonts.DiscoveredFont('Test',file,('cjk',),1)
    monkeypatch.setattr(fonts,'default_fonts_for_script',lambda script:(font,))
    assert fonts.find_cjk_font()==file


def test_absent_fonts_fail_without_recursive_fallback(monkeypatch):
    monkeypatch.setattr(fonts,'default_fonts_for_script',lambda script:())
    monkeypatch.setattr(fonts,'discover_fonts_for_script_cached',lambda script:())
    with pytest.raises(FileNotFoundError,match='No installed font'):
        fonts.find_cjk_font()


def test_validated_text_codes_enable_the_bridge_override_only_for_text(tmp_path):
    from proton_import import ProtonImportBridge
    plan={'pid':340,'table':'0x1000','count':100,'run_dir':str(tmp_path),'prepared':str(tmp_path/'text.json')}
    bridge=ProtonImportBridge()
    assert '--allow-unknown-low-byte' not in bridge.import_args(plan,'dry-run')
    assert '--allow-unknown-low-byte' in bridge.import_args(dict(plan,prepared_format='linux_text_import_v1'),'dry-run')


def test_text_preview_uses_the_real_ellipse_resource(tmp_path):
    from app import _typecode_preview_shapes
    path=text_json(tmp_path)
    raw=json.loads(path.read_text());raw['shapes'][0]['type']=1048715
    path.write_text(json.dumps(raw))
    shapes=_typecode_preview_shapes(path)
    assert shapes[0]['type_code']==1048715
    # Bundled meshes are triangulated, rather than a single outline polygon.
    assert sum(len(polygon) for polygon in shapes[0]['polygons'])>4


def test_text_cannot_replace_the_selected_design_during_an_import():
    from linux_gui import LinuxApp
    messages=[]
    app=SimpleNamespace(bridge_busy=True,log_line=messages.append)
    assert LinuxApp.add_text_import_paths(app,['different.json'],navigate=True)==0
    assert 'Wait for the current game operation' in messages[0]
