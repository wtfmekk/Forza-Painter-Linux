import json
from pathlib import Path
from types import SimpleNamespace
import numpy as np
import pytest
from PIL import Image
from region_painter.image_processor import mask_from_canvas_shapes, apply_selection_mask
from region_painter.preview_renderer import render_preview_high_quality, prune_shapes_for_region
from region_painter.state_manager import StateManager
from region_painter.workflow import finalize_first_pass, prepare_region_pass, finalize_region_pass, restore_checkpoint


def shapes():
    return [{'type':1,'data':[0,0,32,32],'color':[0,0,0,255]}, {'type':16,'data':[12,12,4,8,45],'color':[255,0,0,255]}]

def state(tmp):
    s=StateManager(tmp); profile=tmp/'profile.ini'; profile.write_text('maxResolution=32\nstopAt=40\n')
    target=tmp/'target.png'; Image.new('RGBA',(32,32),'white').save(target)
    s.init_first_pass(str(target),str(profile),40,32,32,32,32)
    s.target_path=str(target);s.base_json=str(tmp/'base.json');s.preview_path=str(tmp/'preview.png');s.save();return s

def first(tmp):
    s=state(tmp);Path(s.base_json).write_text(json.dumps({'shapes':shapes()}))
    result=finalize_first_pass({'state':s,'output_dir':str(tmp),'base_json':s.base_json}); assert result['ok']
    return StateManager(tmp),result

def test_rotated_exclusion_takes_priority():
    a=np.array(mask_from_canvas_shapes([{'tool':'ellipse','coords':[2,2,60,60],'rotation':25},{'tool':'rect','coords':[22,22,40,40],'rotation':45,'exclude':True}],64,64))
    assert a[31,31]==0 and a[12,31]==255 and a[0,0]==0

@pytest.mark.parametrize('shape',[{'tool':'rect','coords':[10,10,40,40]},{'tool':'ellipse','coords':[10,10,40,40]},{'tool':'polygon','coords':[10,10,40,10,25,40]},{'tool':'brush','coords':[10,25,40,25],'brush_size':10}])
def test_tools_and_scale(shape):
    mask=mask_from_canvas_shapes([shape],32,32,scale=2)
    assert mask.getbbox() and mask.getpixel((0,0))==0

def test_selection_multiplies_source_alpha(tmp_path):
    source=tmp_path/'source.png';target=tmp_path/'target.png';Image.new('RGBA',(3,1),(20,30,40,128)).save(source)
    apply_selection_mask(source,Image.fromarray(np.array([[0,128,255]],dtype=np.uint8)),target)
    assert list(Image.open(target).getchannel('A').getdata())==[0,64,128]
    assert Image.open(source).getpixel((0,0))==(20,30,40,128)

def test_preview_has_geometry_not_source_underneath(tmp_path):
    source=tmp_path/'source.png';out=tmp_path/'preview.png';Image.new('RGBA',(32,32),'white').save(source)
    render_preview_high_quality(source,shapes(),out,32)
    assert Image.open(out).getpixel((31,31))==(0,0,0,255)
    assert Image.open(out).getpixel((12,12))==(255,0,0,255)

def test_preview_straight_alpha(tmp_path):
    data=shapes();data[0]['color']=[0,0,0,0];data[1]['color']=[255,0,0,128];out=tmp_path/'alpha.png'
    render_preview_high_quality(tmp_path/'unused.png',data,out,32)
    assert Image.open(out).getpixel((12,12))==(255,0,0,128)

def test_branch_budget_ignores_abandoned_passes(tmp_path):
    s=state(tmp_path);s.add_pass(None,12,'first.json',pass_num=1,total_layers=12);s.add_pass('mask.png',8,'second.json',pass_num=2,total_layers=20)
    s.restore_to_checkpoint(0);s.add_pass('mask.png',5,'branch.json',pass_num=2,attempt=2,total_layers=17)
    s=StateManager(tmp_path)
    assert s.used_layers==17 and s.remaining_budget==23 and s.passes[-1]['parent_checkpoint_index']==0
    assert s.base_json==str(tmp_path/'base.json')

def test_first_pass_requires_exact_final_output(tmp_path):
    s=state(tmp_path);(tmp_path/'stale.json').write_text(json.dumps({'shapes':shapes()}))
    assert not finalize_first_pass({'state':s,'output_dir':str(tmp_path),'base_json':s.base_json})['ok']
    assert not StateManager(tmp_path).is_first_pass_done

def test_explicit_region_output_and_resume_preservation(tmp_path):
    first(tmp_path);prep=prepare_region_pass(tmp_path,3,Image.new('L',(32,32),255),exe_path='/usr/bin/true')
    assert '--preserve-resume' in prep['cmd'] and '-output' in prep['cmd'] and prep['num_pruned']==1
    assert Path(prep['result_json']).stem in prep['cmd'][prep['cmd'].index('-output')+1]

def test_empty_selection_and_excess_budget_rejected(tmp_path):
    first(tmp_path)
    assert 'error' in prepare_region_pass(tmp_path,3,Image.new('L',(32,32)),exe_path='/usr/bin/true')
    assert 'error' in prepare_region_pass(tmp_path,40,Image.new('L',(32,32),255),exe_path='/usr/bin/true')

def test_no_improvement_preserves_budget_and_base(tmp_path):
    s,_=first(tmp_path);before=Path(s.base_json).read_bytes()
    prep=prepare_region_pass(tmp_path,3,Image.new('L',(32,32),255),exe_path='/usr/bin/true')
    Path(prep['result_json']).write_bytes(Path(prep['pruned_json']).read_bytes())
    assert not finalize_region_pass(prep)['ok']
    assert Path(s.base_json).read_bytes()==before and StateManager(tmp_path).used_layers==1

def test_missing_checkpoint_preserves_active_state(tmp_path):
    s,result=first(tmp_path);before=Path(s.base_json).read_bytes();Path(result['checkpoint_json']).unlink()
    assert not restore_checkpoint(tmp_path,0)['ok']
    assert Path(s.base_json).read_bytes()==before and StateManager(tmp_path).used_layers==1

def test_restore_branch_and_checkpoint_immutability(tmp_path):
    s,result=first(tmp_path);first_bytes=Path(result['checkpoint_json']).read_bytes();mask=Image.new('L',(32,32),255)
    def add(x):
        prep=prepare_region_pass(tmp_path,1,mask,exe_path='/usr/bin/true');data=json.loads(Path(prep['pruned_json']).read_text())
        data['shapes'].append({'type':16,'data':[x,20,2,3,0],'color':[0,255,0,255]});Path(prep['result_json']).write_text(json.dumps(data))
        return finalize_region_pass(prep)
    second=add(20);assert second['ok'];second_bytes=Path(second['checkpoint_json']).read_bytes()
    assert restore_checkpoint(tmp_path,0)['ok'];assert add(25)['ok'];s=StateManager(tmp_path)
    assert Path(result['checkpoint_json']).read_bytes()==first_bytes and Path(second['checkpoint_json']).read_bytes()==second_bytes
    assert s.used_layers==2 and s.passes[-1]['parent_checkpoint_index']==0 and s.passes[-1]['pass_num']==2 and s.passes[-1]['attempt']==2

def test_luma_grayscale_and_alpha(tmp_path):
    from preprocess.luma import luma_band
    gray=tmp_path/'gray.png';Image.new('L',(8,8),100).save(gray);assert luma_band(gray).is_file()
    rgba=tmp_path/'rgba.png';a=np.arange(64,dtype=np.uint8).reshape(8,8)*4
    im=Image.new('RGBA',(8,8),(70,90,120,255));im.putalpha(Image.fromarray(a));im.save(rgba)
    out=luma_band(rgba);np.testing.assert_array_equal(np.array(Image.open(out))[:,:,3],a)
    assert not list(out.parent.glob('*.tmp.png'))

def test_canvas_selection_maps_to_working_resolution(tmp_path):
    from linux_gui import LinuxApp
    path=tmp_path/'original.png';Image.new('RGBA',(100,100)).save(path)
    s=StateManager(tmp_path);s.init_first_pass(str(path),'unused.ini',40,50,50,50,50)
    app=SimpleNamespace(region_shapes=[{'tool':'rect','coords':[2,2,52,52]}],region_images=[path],region_current_output_dir=str(tmp_path),_region_get_canvas_scale=lambda:1)
    mask=LinuxApp._region_generate_mask(app)
    assert mask.size==(50,50) and mask.getpixel((0,0))==255 and mask.getpixel((30,30))==0

def test_linux_wheel_both_directions():
    from app import App
    var=SimpleNamespace(set=lambda v:None)
    app=SimpleNamespace(region_selected_index=0,region_shapes=[{'rotation':0}],region_rotation_var=var,region_rotation_display=var,_region_redraw_overlay=lambda:None)
    App._region_on_mousewheel(app,SimpleNamespace(delta=0,num=4,state=0));assert app.region_shapes[0]['rotation']==5
    App._region_on_mousewheel(app,SimpleNamespace(delta=0,num=5,state=0));assert app.region_shapes[0]['rotation']==0

def test_rotated_ellipse_tip_is_not_pruned_by_an_unrotated_box():
    data=[shapes()[0],{'type':16,'data':[10,10,2,10,90],'color':[255,0,0,255]}]
    mask=Image.new('L',(32,32));mask.putpixel((18,10),255)
    kept,count=prune_shapes_for_region(data,mask,32,32)
    assert count==1 and len(kept)==2

def test_retry_preserves_a_partial_checkpoint_and_uses_another_attempt(tmp_path):
    first(tmp_path)
    partial=tmp_path/'checkpoints/pass2_attempt1.json';partial.write_text('partial artifact')
    prep=prepare_region_pass(tmp_path,1,Image.new('L',(32,32),255),exe_path='/usr/bin/true')
    data=json.loads(Path(prep['pruned_json']).read_text())
    data['shapes'].append({'type':16,'data':[24,24,2,2,0],'color':[0,255,0,255]})
    Path(prep['result_json']).write_text(json.dumps(data))
    assert finalize_region_pass(prep)['ok']
    assert partial.read_text()=='partial artifact'
    assert StateManager(tmp_path).passes[-1]['attempt']==2
