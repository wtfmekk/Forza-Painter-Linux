"""Native orchestration for the narrow Proton livery-limit data helper."""
from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
import json
import os
import subprocess
import time
import uuid

from app_paths import ROOT
from proton_import import BridgeConfig, ImportBridgeError, checksum, load_json, save_json, windows_path

STOCK_LIMITS = [1000, 1000, 3000, 3000, 3000, 1000, 1000, 1000, 1000, 1000, 1000]
DEFAULT_LIMIT = 10000
PLAN_FORMAT = 'fh6_livery_limits_plan_v1'


def parse_limit(value):
    text = str(value).strip()
    if not text.isascii() or not text.isdecimal() or not 3000 <= int(text) <= 30000:
        raise ImportBridgeError('Enter a whole-number limit from 3000 to 30000.')
    return int(text)


def validate_plan(plan):
    if (not isinstance(plan, dict) or plan.get('format') != PLAN_FORMAT
            or type(plan.get('pid')) is not int or plan['pid'] <= 0
            or type(plan.get('process_creation')) is not int or plan['process_creation'] <= 0
            or type(plan.get('scanned_at')) is not int
            or not 0 <= time.time() - plan['scanned_at'] <= 601):
        raise ImportBridgeError('Invalid or expired livery scan. Scan the game again.')
    tables = plan.get('tables')
    if not isinstance(tables, list) or not 1 <= len(tables) <= 16:
        raise ImportBridgeError('The scan did not identify a usable set of livery tables.')
    seen, first = set(), None
    for table in tables:
        try:
            address = int(table['address'], 0)
            values = table['values']
        except (ValueError, TypeError, KeyError) as exc:
            raise ImportBridgeError('Invalid livery table.') from exc
        if address < 0x10000 or address > 0x7FFFFFFFFFFF or (address - 0x112) % 16 or address in seen:
            raise ImportBridgeError('Invalid or duplicate livery table address.')
        if (not isinstance(values, list) or len(values) != 11
                or any(type(v) is not int for v in values)
                or (values != STOCK_LIMITS and not (3000 <= values[0] <= 30000 and len(set(values)) == 1))):
            raise ImportBridgeError('Unrecognized livery table values.')
        if first is not None and values != first:
            raise ImportBridgeError('Mixed livery table states. Restart FH6 and scan again.')
        seen.add(address)
        first = values
    return plan


@dataclass(frozen=True)
class LimitConfig:
    appid: str = '2483190'
    launcher: str = 'protontricks-launch'
    helper: Path = ROOT / 'bin' / 'livery-limits-helper.exe'

    def validate(self):
        BridgeConfig(executable=self.helper, appid=self.appid, launcher=self.launcher).validate()


class LiveryLimitBridge:
    def __init__(self, config=None, *, log=None, spawn=None, finish=None):
        self.config = config or LimitConfig()
        self.log = log or (lambda line: None)
        self.spawn = spawn or subprocess.Popen
        self.finish = finish or (lambda proc: None)
        self.last_run_dir = None

    def run(self, action, limit=DEFAULT_LIMIT, session=None):
        if action not in ('scan', 'apply', 'restore'):
            raise ImportBridgeError('Unknown livery action.')
        limit = parse_limit(limit)
        self.config.validate()
        args = ['--action', action, '--limit', str(limit)]
        previous = None
        if action != 'scan':
            if not session or session.get('appid') != self.config.appid or session.get('helper_sha256') != checksum(self.config.helper):
                raise ImportBridgeError('Livery session or helper changed. Scan again.')
            path = Path(session['path'])
            if checksum(path) != session['sha256']:
                raise ImportBridgeError('Saved livery scan changed. Scan again.')
            previous = validate_plan(load_json(path))
            args += ['--plan', windows_path(path)]
        run_dir = ROOT / 'runtime' / 'livery-limits' / (time.strftime('%Y%m%d-%H%M%S-') + uuid.uuid4().hex[:8])
        run_dir.mkdir(parents=True)
        self.last_run_dir = run_dir
        report_file = run_dir / 'report.json'
        args += ['--report', windows_path(report_file)]
        command = [self.config.launcher, '--no-runtime', '--appid', self.config.appid, str(self.config.helper.resolve()), *args]
        env = os.environ.copy()
        env.update(WINEDEBUG='-all', FORZA_PAINTER_NO_ELEVATE='1')
        self.log(f'Livery limits: {action} ({limit:,}); reports: {run_dir}')
        # Keep the intent/previous state even if the helper is interrupted.
        save_json(run_dir / 'request.json', {'action': action, 'limit': limit, 'previous_session': session})
        proc = self.spawn(command, cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, encoding='utf-8', errors='replace')
        if proc is None:
            raise ImportBridgeError('The application is closing.')
        try:
            try:
                output, _ = proc.communicate(timeout=180)
            except subprocess.TimeoutExpired as exc:
                proc.terminate()
                try:
                    output, _ = proc.communicate(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    output, _ = proc.communicate()
                (run_dir / 'helper.log').write_text(output or '', encoding='utf-8')
                message = ('Read-only livery scan timed out. No game values were written.' if action == 'scan' else
                           'Livery write timed out. Restart FH6 before continuing; recovery is unverified.')
                raise ImportBridgeError(message) from exc
        finally:
            self.finish(proc)
        (run_dir / 'helper.log').write_text(output or '', encoding='utf-8')
        report = load_json(report_file)
        if proc.returncode or report.get('ok') is not True or report.get('action') != action:
            raise ImportBridgeError(report.get('error') or f'Livery helper exited {proc.returncode}; inspect {run_dir}.')
        plan = validate_plan(report.get('plan'))
        if previous is not None:
            if (plan['pid'] != previous['pid'] or plan['process_creation'] != previous['process_creation']
                    or [t['address'] for t in plan['tables']] != [t['address'] for t in previous['tables']]):
                raise ImportBridgeError('The helper returned a different process/table set. Recovery is unverified.')
            wanted = STOCK_LIMITS if action == 'restore' else [limit] * 11
            if any(t['values'] != wanted for t in plan['tables']):
                raise ImportBridgeError('Livery write verification did not match the requested limits.')
        path = run_dir / 'plan.json'
        save_json(path, plan)
        return {'path': str(path), 'sha256': checksum(path), 'helper_sha256': checksum(self.config.helper),
                'appid': self.config.appid, 'plan': plan, 'run_dir': str(run_dir)}
