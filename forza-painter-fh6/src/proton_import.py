"""FH6 import bridge: native orchestration, existing Windows helpers under Proton."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import time
import uuid

from app_paths import ROOT
from geometry_json import load_normalized_geometry


class ImportBridgeError(RuntimeError):
    pass


def windows_path(path):
    """Use Wine's existing Z: mapping; do not change the prefix."""
    return "Z:" + str(Path(path).expanduser().resolve()).replace("/", "\\")


def save_json(path, payload):
    path = Path(path)
    path.write_text(json.dumps(payload, indent=2, allow_nan=False), encoding="utf-8")


def load_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise ImportBridgeError(f"Missing or invalid helper report: {path}: {exc}") from exc


def checksum(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def make_typecode_payload(raw, template_count):
    """Validate memory-space FH6 shapes without dropping or transforming layers."""
    from fh6_shape_catalog import known_type_codes
    from fh6_vinyl_resources import resource_path_for_type_code

    model = raw.get("coordinate_model", raw.get("source", {}).get("coordinate_model") if isinstance(raw.get("source", {}), dict) else None)
    if model not in (None, "fh6_live_layer_offsets"):
        raise ImportBridgeError("Full-shape JSON must use FH6 memory-space coordinates; this coordinate model is unsupported.")
    source = raw.get("shapes")
    if not isinstance(source, list) or not source:
        raise ImportBridgeError("Full-shape JSON contains no shapes.")
    known = known_type_codes()
    shapes = []
    for index, shape in enumerate(source, 1):
        if not isinstance(shape, dict):
            raise ImportBridgeError(f"Invalid full-shape layer {index}.")
        code = shape.get("type")
        if (type(code) is not int or not 0x100000 <= code <= 0x10FFFF
                or (code not in known and resource_path_for_type_code(code) is None)):
            raise ImportBridgeError(f"Layer {index}: shape code {code} is not in the bundled FH6 catalog/resources.")
        word = code - 0x100000
        if "type_word" in shape and (type(shape["type_word"]) is not int or shape["type_word"] != word):
            raise ImportBridgeError(f"Layer {index}: type and type_word disagree.")
        data, color = shape.get("data"), shape.get("color")
        if (not isinstance(data, list) or not 5 <= len(data) <= 7
                or any(type(v) not in (float, int) or not math.isfinite(v) or abs(v) > 1000000 for v in data)):
            raise ImportBridgeError(f"Layer {index}: invalid memory-space geometry.")
        if not isinstance(color, list) or len(color) != 4 or any(type(v) is not int or not 0 <= v <= 255 for v in color):
            raise ImportBridgeError(f"Layer {index}: invalid RGBA color.")
        mask_values = [shape[k] for k in ("mask", "is_mask", "isMask") if k in shape]
        if len(data) == 7:
            mask_values.append(data[6])
        if any(v not in (False, True, 0, 1) for v in mask_values) or len({bool(v) for v in mask_values}) > 1:
            raise ImportBridgeError(f"Layer {index}: invalid or conflicting mask flags.")
        mask = bool(mask_values[0]) if mask_values else False
        fields = data[:6] if len(data) >= 6 else data + [0]
        item = {"type": code, "type_word": word, "data": fields + [int(mask)],
                "color": color[:], "mask": mask}
        if shape.get("mask_role"):
            item["mask_role"] = shape["mask_role"]
        shapes.append(item)
    if len(shapes) > template_count:
        raise ImportBridgeError(f"Full-shape JSON needs {len(shapes)} layers, but template has {template_count}. No shapes were trimmed.")
    masks = sum(s["mask"] for s in shapes)
    return {"format": "linux_typecode_import_v1", "source_format": raw.get("format"),
            "visible_layers": sum(not s["mask"] and s["color"][3] > 0 for s in shapes),
            "bounds_layers": sum(s["mask"] and s.get("mask_role") == "boundary" for s in shapes),
            "mask_layers": masks, "shapes": shapes}


def make_text_import_payload(raw, template_count):
    """Convert native text coordinates once before passing them to Wine."""
    from fh6_shape_catalog import known_type_codes
    from fh6_vinyl_resources import resource_path_for_type_code
    from pixel_art_geometry import SCALED_TRACE_COORDINATE_MODELS, scaled_trace_to_memory_fields

    models = SCALED_TRACE_COORDINATE_MODELS | {"forza_painter_forza_font_v1"}
    if raw.get("coordinate_model") not in models:
        raise ImportBridgeError("Unrecognized text coordinate model. Regenerate this JSON in Text tools.")
    source = raw.get("shapes")
    if not isinstance(source, list) or not source:
        raise ImportBridgeError("Text JSON contains no shapes.")
    known = known_type_codes()
    shapes = []
    boundaries = 0
    for shape in source:
        if not isinstance(shape, dict):
            raise ImportBridgeError("Invalid text shape.")
        code, data, color = shape.get("type"), shape.get("data", []), shape.get("color", [])
        if not isinstance(code, int) or (code not in known and resource_path_for_type_code(code) is None):
            raise ImportBridgeError(f"Text shape type {code} is not in the bundled FH6 catalog/resources.")
        if (not isinstance(data, list) or not 4 <= len(data) <= 7
                or not all(isinstance(v, (int, float)) and math.isfinite(v) and abs(v) <= 1000000 for v in data)):
            raise ImportBridgeError("Text JSON contains invalid geometry.")
        if not isinstance(color, list) or len(color) != 4 or not all(isinstance(v, int) and 0 <= v <= 255 for v in color):
            raise ImportBridgeError("Text JSON contains invalid RGBA colors.")
        mask = bool(shape.get("mask", False)) or (bool(data[6]) if len(data) > 6 else False)
        if color[3] == 0:
            continue
        fields = scaled_trace_to_memory_fields(data)
        item = {"type": code, "type_word": code & 0xFFFF,
                "data": [fields[k] for k in ("x", "y", "sx", "sy", "rotation", "skew")] + [int(mask)],
                "color": color, "mask": mask}
        if shape.get("mask_role"):
            item["mask_role"] = shape["mask_role"]
        if mask and shape.get("mask_role") == "boundary":
            boundaries += 1
        shapes.append(item)
    visible = sum(not s["mask"] for s in shapes)
    if not visible:
        raise ImportBridgeError("Text JSON contains no visible shapes.")
    if len(shapes) > template_count:
        raise ImportBridgeError(f"Text needs {len(shapes)} layers, but template has {template_count}. No shapes were trimmed.")
    # Avoid the text format marker so the Wine helper cannot flip Y twice.
    return {"format": "linux_text_import_v1", "source_format": raw["format"],
            "visible_layers": visible, "bounds_layers": boundaries,
            "mask_layers": len(shapes) - visible, "shapes": shapes}


def make_import_payload(path, template_count, *, include_bounds=True):
    """Match main.py's geometry coordinates, optionally adding boundary masks."""
    if not 100 <= template_count <= 3000:
        raise ImportBridgeError("The ungrouped template must have 100–3000 layers.")
    raw = load_json(path)
    if isinstance(raw, dict) and raw.get("format") == "fh6_text_typecode_v1":
        return make_text_import_payload(raw, template_count)
    if isinstance(raw, dict) and raw.get("format") in ("fh6_typecode_json_export_v1", "fh6_typecode_json_v1", "linux_typecode_import_v1"):
        return make_typecode_payload(raw, template_count)
    raw_shapes = raw.get("shapes", []) if isinstance(raw, dict) else raw
    if (isinstance(raw, dict) and isinstance(raw_shapes, list) and raw_shapes
            and all(isinstance(s, dict) and type(s.get("type")) is int and s["type"] >= 0x100000 for s in raw_shapes)):
        return make_typecode_payload(raw, template_count)
    if not isinstance(raw_shapes, list) or not raw_shapes:
        raise ImportBridgeError("Choose a generated geometry JSON containing shapes.")
    # Do not silently normalize unsupported type-code/text shapes into nothing.
    for shape in raw_shapes:
        if not isinstance(shape, dict) or shape.get("type") not in (1, 16):
            raise ImportBridgeError("This first importer supports generated type 1/16 geometry only.")
        expected = 4 if shape["type"] == 1 else 5
        values = shape.get("data", [])
        color = shape.get("color", [])
        if len(values) != expected or not all(isinstance(v, (int, float)) and math.isfinite(v) for v in values):
            raise ImportBridgeError("Geometry contains invalid coordinates.")
        if len(color) != 4 or not all(isinstance(v, int) and 0 <= v <= 255 for v in color):
            raise ImportBridgeError("Geometry contains invalid RGBA colors.")
    geometry = load_normalized_geometry(path)
    bg = geometry["shapes"][0]
    width, height = bg["data"][2:]
    if not 0 < width <= 8192 or not 0 < height <= 8192:
        raise ImportBridgeError("Invalid canvas dimensions (maximum 8192 pixels).")
    shapes = []

    def add(kind, x, y, w, h, rotation, color, mask=False):
        if w < 0 or h < 0 or any(abs(float(v)) > 1000000 for v in (x, y, w, h, rotation)):
            raise ImportBridgeError("Geometry is outside supported coordinate limits.")
        divisor = 63.0 if kind == 16 else 127.0
        word = 102 if kind == 16 else 101
        shapes.append({"type": 0x100000 + word, "type_word": word,
                       "data": [x, -y, w / divisor, h / divisor, (360 - rotation) % 360, 0, int(mask)],
                       "color": list(color), "mask": mask})

    if bg["color"][3] > 0:
        add(1, int(width // 2), int(height // 2), width, height, 0, bg["color"])
    for shape in geometry["shapes"][1:]:
        if shape["color"][3] <= 0:
            continue
        data = shape["data"]
        add(shape["type"], *data[:4], data[4] if shape["type"] == 16 else 0, shape["color"])
    if not shapes:
        raise ImportBridgeError("The geometry contains no visible shapes.")
    visible = len(shapes)
    bounds = 4 if include_bounds else 0
    if include_bounds:
        add(1, -int(width // 4), int(height // 2), width / 2, height * 1.5, 0, [0, 0, 0, 255], True)
        add(1, width + int(width // 4), int(height // 2), width / 2, height * 1.5, 0, [0, 0, 0, 255], True)
        add(1, int(width // 2), -int(height // 4), width * 2, height / 2, 0, [0, 0, 0, 255], True)
        add(1, int(width // 2), height + int(height // 4), width * 2, height / 2, 0, [0, 0, 0, 255], True)
    if len(shapes) > template_count:
        raise ImportBridgeError(f"Need {len(shapes)} layers ({visible} visible + {bounds} bounds), but template has {template_count}. No shapes were trimmed.")
    return {"format": "linux_geometry_import_v1", "visible_layers": visible, "bounds_layers": bounds, "shapes": shapes}


def select_candidate(report, count, *, require_circles=True):
    if report.get("count") != count or not isinstance(report.get("pid"), int) or report["pid"] <= 0:
        raise ImportBridgeError("The locator report does not match this game/template.")
    process = report.get("process", {}).get("name", "")
    if process.lower() not in ("forzahorizon6.exe", "forzahorizon6-win64-shipping.exe"):
        raise ImportBridgeError(f"The locator attached to an unexpected process: {process}")
    valid = []
    for c in report.get("candidates", []):
        counts = c.get("shape_id_counts_all", {})
        circles = int(counts.get("102", counts.get(102, 0)))
        if (c.get("vector_ok") is True and c.get("vector_count") == count
                and int(c.get("capacity_count", 0)) >= count
                and int(c.get("valid_ptrs", 0)) >= count
                and int(c.get("sample_ok_count", 0)) >= min(8, count)
                and (not require_circles or circles >= math.ceil(count * 0.9))):
            try:
                group, table = int(c["group"], 0), int(c["table"], 0)
            except (ValueError, KeyError, TypeError):
                continue
            if group >= 0x100000000 and table >= 0x10000:
                valid.append(c)
    unique = {(c["group"], c["table"]): c for c in valid}
    if len(unique) != 1:
        raise ImportBridgeError(f"Found {len(unique)} validated {'circle templates' if require_circles else 'editable groups'}; need exactly one. Leave only the intended ungrouped design open, or use a distinctive layer count.")
    return next(iter(unique.values()))


@dataclass(frozen=True)
class BridgeConfig:
    executable: Path = Path.home() / "Downloads/forza-painter-fh6-v1.9.7.exe"
    appid: str = "2483190"
    launcher: str = "protontricks-launch"

    def validate(self):
        if not self.executable.is_file():
            raise ImportBridgeError(f"Painter bridge executable not found: {self.executable}")
        if not self.appid.isdecimal():
            raise ImportBridgeError("Steam App ID must be numeric.")
        if not shutil.which(self.launcher):
            raise ImportBridgeError("protontricks-launch is not available.")


class ProtonImportBridge:
    def __init__(self, config=None, log=None, spawn=None, finish=None):
        self.config = config or BridgeConfig()
        self.log = log or (lambda line: None)
        self.spawn = spawn or subprocess.Popen
        self.finish = finish or (lambda proc: None)
        self.last_run_dir = None

    def run_helper(self, helper, args, run_dir, timeout=180):
        self.config.validate()
        if helper not in ("fh6_typecode_probe", "fh6_typecode_export", "fh6_typecode_import"):
            raise ImportBridgeError("Unsupported bridge helper.")
        command = [self.config.launcher, "--no-runtime", "--appid", self.config.appid,
                   str(self.config.executable.resolve()), "--helper", helper, *map(str, args)]
        env = os.environ.copy()
        env.update(FORZA_PAINTER_NO_ELEVATE="1", FORZA_PAINTER_NO_PAUSE="1", WINEDEBUG="-all")
        self.log(f"Running Proton helper: {helper}")
        proc = self.spawn(command, cwd=ROOT, env=env, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
        if proc is None:
            raise ImportBridgeError("The application is closing.")
        try:
            output, _ = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            proc.terminate()
            try:
                output, _ = proc.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                output, _ = proc.communicate()
            (Path(run_dir) / f"{helper}-timeout.log").write_text(output or "", encoding="utf-8")
            self.finish(proc)
            raise ImportBridgeError("The Proton helper timed out; live game state is unverified. No automatic retry will run.") from exc
        self.finish(proc)
        log_path = Path(run_dir) / f"{helper}-{uuid.uuid4().hex[:6]}.log"
        log_path.write_text(output or "", encoding="utf-8")
        for line in (output or "").splitlines():
            self.log(line)
        if proc.returncode:
            raise ImportBridgeError(f"{helper} exited {proc.returncode}; see {log_path}")

    def prepare(self, geometry_path, count, *, include_bounds=True):
        self.config.validate()
        payload = make_import_payload(geometry_path, count, include_bounds=include_bounds)
        plan = self.locate(count)
        run_dir = Path(plan["run_dir"])
        converted = run_dir / "prepared.json"
        save_json(converted, payload)
        plan.update(prepared=str(converted), sha256=checksum(converted), layers=len(payload["shapes"]),
                    visible_layers=payload["visible_layers"], bounds_layers=payload["bounds_layers"],
                    mask_layers=payload.get("mask_layers", payload["bounds_layers"]), prepared_format=payload["format"])
        self.snapshot(plan, "before")
        plan["backup_sha256"] = checksum(run_dir / "before.json")
        plan["backup_report_sha256"] = checksum(run_dir / "before-report.json")
        self.run_helper("fh6_typecode_import", self.import_args(plan, "dry-run"), run_dir)
        self.validate_import_report(plan, "dry-run", write=False)
        self.validate_backup(plan, run_dir / "dry-run-backup.json")
        save_json(run_dir / "plan.json", plan)
        self.log(f"Read-only preparation complete: {plan['layers']} layers; backup saved in {run_dir}")
        return plan

    def locate(self, count, *, require_circles=True):
        self.config.validate()
        if type(count) is not int or not 100 <= count <= 3000:
            raise ImportBridgeError("The ungrouped group must have 100–3000 layers.")
        run_dir = ROOT / "runtime" / "linux-import" / (datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:8])
        run_dir.mkdir(parents=True)
        self.last_run_dir = run_dir
        self.run_helper("fh6_typecode_probe", ["--count", count, "--max-seconds", 90,
                        "--report-layers", 40, "--out-dir", windows_path(run_dir)], run_dir, 140)
        reports = list(run_dir.glob(f"fh6-group{count}-probe-*.json"))
        if len(reports) != 1:
            raise ImportBridgeError("The locator did not create one fresh report. Is FH6 running in this Steam prefix?")
        probe = load_json(reports[0])
        candidate = select_candidate(probe, count, require_circles=require_circles)
        plan = {"run_dir": str(run_dir), "pid": probe["pid"], "count": count,
                "group": candidate["group"], "table": candidate["table"],
                "probe": str(reports[0]), "appid": self.config.appid,
                "executable": str(self.config.executable.resolve()), "created": time.time()}
        return plan

    def export(self, count, destination):
        """Read an ungrouped editable design; never invoke the write helper."""
        destination = Path(destination).expanduser().resolve()
        if destination.exists():
            raise ImportBridgeError("Export destination already exists. Choose a new filename.")
        plan = self.locate(count, require_circles=False)
        exported = self.snapshot(plan, "export")
        # Validate the round-trip before publishing the export. Unknown codes
        # remain in the raw snapshot for diagnosis but are never silently lost.
        make_typecode_payload(exported, count)
        with destination.open("x", encoding="utf-8") as stream:
            json.dump(exported, stream, indent=2, allow_nan=False)
        save_json(Path(plan["run_dir"]) / "export-verified.json", {"destination": str(destination), "layers": count, "sha256": checksum(destination)})
        self.log(f"Exported {count} layers without changing game memory: {destination}")
        return destination

    def snapshot(self, plan, name):
        run_dir = Path(plan["run_dir"])
        report_file = run_dir / f"{name}-report.json"
        old_stamp = report_file.stat().st_mtime_ns if report_file.exists() else None
        self.run_helper("fh6_typecode_export", ["--pid", plan["pid"], "--group", plan["group"],
                        "--table", plan["table"], "--count", plan["count"], "--probe-report", windows_path(plan["probe"]),
                        "--include-raw", "--out", windows_path(run_dir / f"{name}.json"),
                        "--report", windows_path(run_dir / f"{name}-report.json")], run_dir)
        if not report_file.exists() or report_file.stat().st_mtime_ns == old_stamp:
            raise ImportBridgeError("The helper did not produce a fresh live-template report.")
        report = load_json(report_file)
        if (report.get("refused") or report.get("failure_count") != 0
                or report.get("pid") != plan["pid"]
                or report.get("requested_count") != plan["count"]
                or report.get("group") != plan["group"] or report.get("table") != plan["table"]
                or report.get("read_layer_count") != plan["count"]
                or report.get("exported_shape_count") != plan["count"]
                or report.get("editable_group_check", {}).get("passed") is not True):
            raise ImportBridgeError("Live template validation/backup failed. No import will be started.")
        rows = report.get("layers", [])
        if len(rows) != plan["count"] or any(not r.get("ok") or len(bytes.fromhex(r.get("raw_hex", ""))) < 0x7C for r in rows):
            raise ImportBridgeError("The live backup does not contain every valid template layer.")
        exported = load_json(run_dir / f"{name}.json")
        if len(exported.get("shapes", [])) != plan["count"]:
            raise ImportBridgeError("The restorable backup is incomplete.")
        return exported

    def import_args(self, plan, name, write=False):
        run_dir = Path(plan["run_dir"])
        args = ["--pid", plan["pid"], "--table", plan["table"], "--json", windows_path(plan["prepared"]),
                "--template-count", plan["count"], "--clear-unused", "--compact-supported-layers",
                "--backup", windows_path(run_dir / f"{name}-backup.json"),
                "--report", windows_path(run_dir / f"{name}-report.json")]
        # Native text shapes have already been checked against the bundled
        # catalog/resources; the older helper's primitive whitelist is smaller.
        if plan.get("prepared_format") in ("linux_text_import_v1", "linux_typecode_import_v1"):
            args.append("--allow-unknown-low-byte")
        return args + (["--write"] if write else [])

    def validate_backup(self, plan, path):
        backup = load_json(path)
        rows = backup.get("layers", [])
        if (backup.get("pid") != plan["pid"] or len(rows) != plan["count"]
                or backup.get("table") != plan["table"]
                or {r.get("index") for r in rows} != set(range(plan["count"]))
                or any(len(bytes.fromhex(r.get("raw_hex", ""))) < 0x7C for r in rows)):
            raise ImportBridgeError("The pre-write memory backup is incomplete.")

    def validate_import_report(self, plan, name, write):
        report = load_json(Path(plan["run_dir"]) / f"{name}-report.json")
        if (report.get("pid") != plan["pid"] or report.get("write") is not write
                or report.get("table") != plan["table"]
                or report.get("failure_count") != 0 or report.get("partial_clear_count") != 0
                or report.get("unsupported_shape_count") != 0
                or report.get("imported_layer_count") != plan["layers"]):
            raise ImportBridgeError("The helper did not confirm a complete import. Inspect the saved reports before retrying.")

    def apply(self, plan):
        if (plan["appid"] != self.config.appid or plan["executable"] != str(self.config.executable.resolve())
                or checksum(plan["prepared"]) != plan["sha256"]):
            raise ImportBridgeError("Prepared input or bridge settings changed. Prepare again.")
        run_dir = Path(plan["run_dir"])
        age = time.time() - plan.get("created", (run_dir / "plan.json").stat().st_mtime)
        if not 0 <= age <= 600:
            raise ImportBridgeError("The prepared session is older than ten minutes. Check the template again.")
        if (run_dir / "write-started.json").exists():
            raise ImportBridgeError("This plan was already used. Prepare a fresh template before another write.")
        # A second live snapshot detects template edits since read-only preparation.
        before = load_json(run_dir / "before-report.json")
        self.snapshot(plan, "prewrite")
        now = load_json(run_dir / "prewrite-report.json")
        if [(r["ptr"], r["data"], r["color"], r["type_word"], r["mask"]) for r in before["layers"]] != [(r["ptr"], r["data"], r["color"], r["type_word"], r["mask"]) for r in now["layers"]]:
            raise ImportBridgeError("The template changed since preparation. Prepare again.")
        self.validate_backup(plan, run_dir / "dry-run-backup.json")
        save_json(run_dir / "write-started.json", {"pid": plan["pid"], "prepared_sha256": plan["sha256"]})
        self.run_helper("fh6_typecode_import", self.import_args(plan, "write", write=True), run_dir)
        self.validate_import_report(plan, "write", write=True)
        actual = self.snapshot(plan, "after")
        expected = load_json(plan["prepared"])["shapes"]
        self.verify_shapes(actual["shapes"], expected)
        save_json(run_dir / "verified.json", {"verified": True, "layers": plan["layers"], "template_count": plan["count"]})
        self.log("Import memory read-back verified. Check the design in the editor before saving.")
        return run_dir

    @staticmethod
    def verify_shapes(actual, expected):
        if len(actual) < len(expected):
            raise ImportBridgeError("Read-back returned fewer layers than expected.")
        for index, shape in enumerate(actual):
            if index < len(expected):
                wanted = expected[index]
                if len(shape.get("data", [])) < 6 or len(wanted.get("data", [])) < 6:
                    raise ImportBridgeError(f"Incomplete read-back geometry at layer {index + 1}.")
                if shape["type_word"] != wanted["type_word"] or shape["color"] != wanted["color"] or bool(shape["mask"]) != bool(wanted["mask"]):
                    raise ImportBridgeError(f"Read-back verification failed for layer {index + 1}.")
                if any(not math.isclose(a, b, rel_tol=1e-5, abs_tol=1e-4) for a, b in zip(shape["data"][:6], wanted["data"][:6])):
                    raise ImportBridgeError(f"Read-back geometry mismatch at layer {index + 1}.")
            elif shape["color"][3] != 0:
                raise ImportBridgeError(f"Unused layer {index + 1} was not hidden.")

    def restore(self, plan):
        """Restore the fields this importer changes, while the same group is loaded."""
        if plan["appid"] != self.config.appid or plan["executable"] != str(self.config.executable.resolve()):
            raise ImportBridgeError("Use the original bridge settings to restore this template.")
        run_dir = Path(plan["run_dir"])
        if not (run_dir / "write-started.json").is_file():
            raise ImportBridgeError("This session has not started an import.")
        for filename, key in (("before.json", "backup_sha256"), ("before-report.json", "backup_report_sha256")):
            if key in plan and checksum(run_dir / filename) != plan[key]:
                raise ImportBridgeError("The original backup changed. Restoration was refused.")
        original = load_json(run_dir / "before.json")
        original_report = load_json(run_dir / "before-report.json")
        self.snapshot(plan, "pre-restore")
        current = load_json(run_dir / "pre-restore-report.json")
        if [row["ptr"] for row in original_report["layers"]] != [row["ptr"] for row in current["layers"]]:
            raise ImportBridgeError("The layer pointers changed. This backup cannot be restored to the current template.")
        original = make_typecode_payload(original, plan["count"])
        restore_plan = dict(plan, prepared=str(run_dir / "before.json"), layers=plan["count"], prepared_format="linux_typecode_import_v1")
        self.run_helper("fh6_typecode_import", self.import_args(restore_plan, "restore", write=True), run_dir)
        self.validate_import_report(restore_plan, "restore", write=True)
        restored = self.snapshot(plan, "restored")
        self.verify_shapes(restored["shapes"], original["shapes"])
        # Check exact bytes for every field our helper writes, including hidden
        # layers. Do not rewrite whole blobs containing live game pointers.
        final_report = load_json(run_dir / "restored-report.json")
        offsets = ((0x18, 8), (0x28, 8), (0x50, 4), (0x70, 4), (0x74, 4), (0x78, 1), (0x7A, 2))
        for index, (before, after) in enumerate(zip(original_report["layers"], final_report["layers"]), 1):
            a, b = bytes.fromhex(before["raw_hex"]), bytes.fromhex(after["raw_hex"])
            if any(a[offset:offset+size] != b[offset:offset+size] for offset, size in offsets):
                raise ImportBridgeError(f"Restoration byte verification failed at layer {index}.")
        save_json(run_dir / "restored-verified.json", {"verified": True, "count": plan["count"]})
        self.log("Original template fields restored and verified in memory.")
        return run_dir
