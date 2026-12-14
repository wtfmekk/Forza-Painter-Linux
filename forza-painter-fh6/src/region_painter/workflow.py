"""Native staged generation with immutable checkpoints and explicit outputs."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import sys
import uuid

from PIL import Image
from app_paths import ROOT

# The shared heatmap utility lives in the project-root scripts package.
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from generator_backend import GENERATOR_EXE, parse_settings
from region_painter.ini_manager import modify_ini
from region_painter.preview_renderer import load_shapes_from_json, prune_shapes_for_region, render_preview_high_quality
from region_painter.state_manager import StateManager


def _write(path, shapes):
    path = Path(path)
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps({'shapes': shapes}, indent=2, allow_nan=False), encoding='utf-8')
    temp.replace(path)


def _load(path):
    shapes = load_shapes_from_json(path)
    if not shapes or shapes[0].get('type') != 1 or len(shapes[0].get('data', [])) != 4:
        raise ValueError('Generation output has no valid canvas background.')
    if any(s.get('type') != 16 or len(s.get('data', [])) != 5 for s in shapes[1:]):
        raise ValueError('Region Paint requires rotated ellipse geometry.')
    return shapes


def _ini(source, output, stop):
    modify_ini(source, output, stop_at=stop, save_at=[stop])
    with Path(output).open('a', encoding='utf-8') as handle:
        handle.write('\nenableMultiPrimitiveShapes=false\n')


def prepare_first_pass(image_path, settings_path, first_layers, output_dir,
                       exe_path='', total_budget=None, on_progress=None):
    image_path, settings_path = Path(image_path).resolve(), Path(settings_path).resolve()
    output_dir = Path(output_dir).resolve()
    exe = Path(exe_path or GENERATOR_EXE).resolve()
    if not exe.is_file():
        return {'error': f'Native generator not found: {exe}'}
    values = parse_settings(settings_path)
    total_budget = int(total_budget if total_budget is not None else values.get('stopAt', 3000))
    if not 1 <= first_layers <= total_budget <= 3000:
        return {'error': 'Use 1–3000 total ellipses and a positive first-pass count within that budget.'}
    output_dir.mkdir(parents=True, exist_ok=True)
    if (output_dir / 'state.json').exists():
        return {'error': 'This workflow already exists. Use a new folder or open its saved session.'}
    profile = output_dir / 'profile.ini'
    shutil.copy2(settings_path, profile)
    maximum = int(values.get('maxResolution', 1200))
    preview_size = int(values.get('maxPreviewSize', 500))
    if not 1 <= maximum <= 8192 or not 1 <= preview_size <= 8192:
        return {'error': 'Resolution and preview size must be between 1 and 8192 pixels.'}
    source = output_dir / 'source.png'
    target = output_dir / 'target.png'
    with Image.open(image_path) as original:
        img = original.convert('RGBA')
    if max(img.size) > maximum:
        ratio = maximum / max(img.size)
        img = img.resize((max(1, int(img.width*ratio)), max(1, int(img.height*ratio))), Image.Resampling.LANCZOS)
    img.save(source)
    mode = values.get('preprocessMode', 'none').strip().lower()
    if mode == 'luma_band':
        from preprocess.luma import luma_band
        luma_band(source, target)
    elif mode in ('', 'none'):
        shutil.copy2(source, target)
    else:
        return {'error': f'Unsupported preprocessing mode: {mode}'}
    state = StateManager(output_dir)
    state.init_first_pass(str(image_path), str(profile), total_budget, img.width, img.height, maximum, preview_size)
    state.target_path = str(target)
    state.base_json = str(output_dir / 'base.json')
    state.preview_path = str(output_dir / 'preview.png')
    state.save()
    ini = output_dir / 'temp.ini'
    _ini(profile, ini, first_layers)
    cmd = [str(exe), str(target), '-settings', str(ini), '-output', str(output_dir / 'base'),
           '-preview', str(output_dir / '_exe_preview.png')]
    _p(on_progress, f'First pass: {first_layers} / {total_budget} ellipses')
    return {'cmd': cmd, 'output_dir': str(output_dir), 'target_png': str(target),
            'preview_png': state.preview_path, 'base_json': state.base_json,
            'max_preview_size': preview_size, 'total_budget': total_budget, 'state': state}


def _checkpoint(prep, shapes, added, mask=None):
    """Build artifacts before publishing the new active geometry/state."""
    from scripts.heatmap import generate_standalone_heatmap
    state = prep['state']
    root = Path(prep['output_dir'])
    parent = state.active_checkpoint_index
    number = state.passes[parent].get('pass_num', parent+1)+1 if parent >= 0 else 1
    attempt = state.next_attempt(number)
    folder = root / 'checkpoints'; folder.mkdir(exist_ok=True)
    prefix = folder / f'pass{number}_attempt{attempt}'
    geometry = prefix.with_suffix('.json')
    preview = prefix.with_name(prefix.name+'_preview.png')
    heatmap = prefix.with_name(prefix.name+'_heatmap.png')
    if geometry.exists():
        # A previous failed artifact render may have reserved this filename.
        # Keep it intact and allocate another attempt.
        while geometry.exists():
            attempt = state.next_attempt(number)
            prefix = folder / f'pass{number}_attempt{attempt}'
            geometry = prefix.with_suffix('.json')
            preview = prefix.with_name(prefix.name+'_preview.png')
            heatmap = prefix.with_name(prefix.name+'_heatmap.png')
    state.save()
    _write(geometry, shapes)
    render_preview_high_quality(state.target_path, shapes, preview, state.max_preview_size)
    generate_standalone_heatmap(geometry, heatmap)
    base = root / 'base.json'
    _write(base, shapes)
    shutil.copy2(preview, root / 'preview.png')
    shutil.copy2(heatmap, root / 'heatmap.png')
    state.base_json = str(base)
    state.preview_path = str(root / 'preview.png')
    state.add_pass(mask_path=mask, layers=added, json_path=str(geometry), pass_num=number, attempt=attempt,
                   preview_path=str(preview), heatmap_path=str(heatmap), total_layers=len(shapes)-1)
    return {'ok': True, 'layers': added, 'new_total': len(shapes)-1,
            'preview_png': str(root/'preview.png'), 'checkpoint_json': str(geometry),
            'checkpoint_preview': str(preview), 'checkpoint_heatmap': str(heatmap)}


def finalize_first_pass(prep):
    path = Path(prep['base_json'])
    if not path.is_file():
        return {'ok': False, 'error': 'The generator did not produce the final base.json file.'}
    shapes = _load(path)
    if len(shapes) < 2:
        return {'ok': False, 'error': 'The generator produced no drawable shapes.'}
    return _checkpoint(prep, shapes, len(shapes)-1)


def prepare_region_pass(output_dir, region_layers, selection_mask, exe_path='', on_progress=None):
    from region_painter.image_processor import apply_selection_mask
    output_dir = Path(output_dir).resolve()
    exe = Path(exe_path or GENERATOR_EXE).resolve()
    state = StateManager(output_dir)
    if not exe.is_file():
        return {'error': f'Native generator not found: {exe}'}
    if not state.is_first_pass_done:
        return {'error': 'Complete or open a first pass before refining a region.'}
    if not 1 <= region_layers <= state.remaining_budget:
        return {'error': f'Region layers must be positive and within the remaining budget ({state.remaining_budget}).'}
    mask = selection_mask.convert('L').resize((state.working_width, state.working_height), Image.Resampling.NEAREST)
    if not mask.getbbox():
        return {'error': 'The selection is empty.'}
    token = uuid.uuid4().hex[:10]
    target = output_dir / f'region_target_{token}.png'
    mask_path = output_dir / f'selection_{token}.png'
    apply_selection_mask(state.target_path, mask, target)
    mask.save(mask_path)
    original = _load(output_dir / 'base.json')
    pruned, retained = prune_shapes_for_region(original, mask, state.working_width, state.working_height)
    resume = output_dir / f'resume_{token}.json'
    backup = output_dir / f'before_{token}.json'
    _write(resume, pruned); _write(backup, original)
    ini = output_dir / f'region_{token}.ini'
    _ini(state._data['original_ini'], ini, retained+region_layers)
    result = output_dir / f'region_result_{token}.json'
    cmd = [str(exe), '--preserve-resume', str(target), '-resume', str(resume),
           '-settings', str(ini), '-output', str(result.with_suffix('')),
           '-preview', str(output_dir / '_exe_preview.png')]
    _p(on_progress, f'Region pass: retain {retained}, add up to {region_layers}, remaining {state.remaining_budget}')
    return {'cmd': cmd, 'output_dir': str(output_dir), 'target_png': state.target_path,
            'preview_png': state.preview_path, 'base_json': str(output_dir/'base.json'),
            'backup_json': str(backup), 'pruned_json': str(resume), 'mask_png': str(mask_path),
            'result_json': str(result), 'region_layers': region_layers, 'num_pruned': retained,
            'new_stop_at': retained+region_layers, 'max_preview_size': state.max_preview_size, 'state': state}


def finalize_region_pass(prep):
    path = Path(prep['result_json'])
    if not path.is_file():
        return {'ok': False, 'error': 'No final region output was produced; active geometry is unchanged.'}
    original, output = _load(prep['backup_json']), _load(path)
    retained = prep['num_pruned']
    prefix = _load(prep['pruned_json'])[1:]
    # Preservation mode disables recycling; losing/reordering the seed prefix
    # would invalidate the extraction of newly generated shapes.
    for expected, actual in zip(prefix, output[1:retained+1]):
        if expected['type'] != actual['type'] or expected['data'] != actual['data'] or expected['color'] != actual['color']:
            return {'ok': False, 'error': 'Resumed geometry changed; active geometry is unchanged.'}
    if len(output)-1 < retained:
        return {'ok': False, 'error': 'Region output lost resumed shapes.'}
    new = output[retained+1:]
    if not new:
        return {'ok': False, 'error': 'No improving shapes found; active geometry and budget are unchanged.'}
    if len(new) > prep['region_layers'] or len(original)+len(new)-1 > prep['state'].total_budget:
        return {'ok': False, 'error': 'Region output exceeds the layer budget.'}
    return _checkpoint(prep, original+new, len(new), prep['mask_png'])


def get_status(output_dir):
    state = StateManager(output_dir)
    return {'total_budget': state.total_budget, 'used_layers': state.used_layers, 'remaining': state.remaining_budget,
            'passes': state.passes, 'is_first_pass_done': state.is_first_pass_done,
            'active_checkpoint_index': state.active_checkpoint_index}


def restore_checkpoint(output_dir, checkpoint_index):
    output_dir = Path(output_dir).resolve()
    state = StateManager(output_dir)
    if not 0 <= checkpoint_index < len(state.passes):
        raise IndexError('Checkpoint index is outside the session history.')
    entry = state.passes[checkpoint_index]
    checkpoint = Path(entry['json'])
    if not checkpoint.is_file():
        return {'ok': False, 'error': 'The checkpoint JSON is missing; the active session is unchanged.'}
    shapes = _load(checkpoint)
    # Validate the checkpoint before changing the active state.
    preview = output_dir / 'preview.png'
    heatmap = output_dir / 'heatmap.png'
    render_preview_high_quality(state.target_path, shapes, preview, state.max_preview_size)
    from scripts.heatmap import generate_standalone_heatmap
    generate_standalone_heatmap(checkpoint, heatmap)
    _write(output_dir/'base.json', shapes)
    state.restore_to_checkpoint(checkpoint_index)
    return {'ok': True, 'preview_png': str(preview), 'heatmap_png': str(heatmap), 'checkpoint': entry}


def finalize(output_dir, dest_path):
    state = StateManager(output_dir)
    source = Path(state.base_json)
    if not source.is_file():
        return {'ok': False, 'error': 'Active geometry is missing.'}
    dest = Path(dest_path); dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, dest)
    return {'ok': True, 'output': str(dest)}


def _p(callback, message):
    if callback:
        callback(message)
