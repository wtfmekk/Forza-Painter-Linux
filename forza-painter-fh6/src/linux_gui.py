"""Native generation/preview GUI with a validated Proton import bridge."""
from __future__ import annotations

import argparse
import queue
import threading
from pathlib import Path
import subprocess
from tkinter import BOTH, LEFT, RIGHT, X, BooleanVar, Button, Canvas, Checkbutton, Entry, Frame, Label, Listbox, StringVar, TclError, filedialog, simpledialog, ttk

from app import App, LANGUAGES
from app_config import GENERATED_OUTPUT_DIR, Theme
from app_paths import ROOT
from generator_backend import (GENERATOR_EXE, USER_SETTINGS_DIR, build_generator_env,
                               merged_settings_values, validate_generation_layers)
from i18n import tr
from ui_preferences import load_ui_preferences, save_ui_preferences
from proton_import import BridgeConfig, ProtonImportBridge
from linux_desktop import install_wheel_routing
from livery_limits_ui import LiveryLimitsUI


class LinuxApp(LiveryLimitsUI, App):
    _default_generate_preset_filename = "g. Sharp Decals.ini"

    def __init__(self, initial_images=(), *, ui_scale=1.0):
        if not 0.75 <= ui_scale <= 2.5:
            raise ValueError("UI scale must be between 0.75 and 2.5.")
        self._init_livery_limits()
        self.ui_scale = ui_scale
        self.bridge_events = queue.Queue()
        self.compact_results = queue.Queue()
        self.bridge_busy = False
        self.bridge_writing = False
        self.import_plan = None
        self.restore_plan = None
        self.last_import_dir = None
        super().__init__(initial_images)
        self.root.title("Forza Painter Linux")
        width = min(1420, max(640, self.root.winfo_screenwidth() - 80))
        height = min(900, max(480, self.root.winfo_screenheight() - 100))
        self.root.minsize(min(720, width), min(480, height))
        self.root.geometry(f"{width}x{height}+40+40")
        self.wheel_router = install_wheel_routing(self.root, (self.region_canvas_left, self.region_canvas_right))
        self.update_state = {"status": "disabled"}
        self.log_line("Native generation and previews; FH6 import uses the existing Proton bridge.")
        if self.images:
            self.image_list.selection_set(0)
            self.show_source_preview(self.images[0])

    def _build(self):
        if self.ui_scale != 1.0:
            self.root.tk.call("tk", "scaling", float(self.root.tk.call("tk", "scaling")) * self.ui_scale)
        self._configure_styles()
        header = Frame(self.root)
        header.pack(fill=X, padx=14, pady=(12, 8))
        Label(header, text="Forza Painter Linux", font=("TkDefaultFont", 18, "bold"),
              bg=Theme.BG, fg=Theme.TEXT).pack(side=LEFT)
        self.lang_combo = ttk.Combobox(header, values=list(LANGUAGES), state="readonly", width=12)
        self.lang_combo.set(next((name for name, code in LANGUAGES.items() if code == self.lang), "English"))
        self.lang_combo.pack(side=RIGHT)
        self.lang_combo.bind("<<ComboboxSelected>>", self._on_language)
        Label(self.root, text="Create vinyl JSON and image previews",
              bg=Theme.BG, fg=Theme.MUTED, anchor="w").pack(fill=X, padx=14, pady=(0, 8))
        self.tabs = ttk.Notebook(self.root, style="Primary.TNotebook")
        self.generate_tab = Frame(self.tabs)
        # Keep the upstream preview/list attribute names for the shared pipeline.
        self.import_tab = Frame(self.tabs)
        self.game_import_tab = Frame(self.tabs)
        self.text_vinyl_tab = Frame(self.tabs)
        self.region_paint_tab = Frame(self.tabs)
        self.livery_limits_tab = Frame(self.tabs)
        self.tabs.add(self.generate_tab, text=tr(self.lang, "generate_tab"))
        self.tabs.add(self.import_tab, text=tr(self.lang, "preview"))
        self.tabs.add(self.game_import_tab, text="Game Import (Proton)")
        self.tabs.add(self.livery_limits_tab, text="Livery Limits")
        self.tabs.add(self.text_vinyl_tab, text=tr(self.lang, "text_tab"))
        self.tabs.add(self.region_paint_tab, text=tr(self.lang, "region_paint_tab"))
        self._build_generate_tab()
        self._build_preview_tab()
        self._build_game_import_tab()
        self._build_livery_limits_tab()
        self._build_text_vinyl_tab()
        self._build_region_paint_tab()
        self._build_log()
        self.full_shape_report_button.pack_forget()
        self.tabs.pack(fill=BOTH, expand=True, padx=14, pady=(0, 8))
        Label(self.root, textvariable=self.status, anchor="w", bg=Theme.BG,
              fg=Theme.MUTED).pack(fill=X, padx=14)
        self._apply_dark_theme_recursive(self.root)
        self.tabs.bind("<<NotebookTabChanged>>", self._on_main_tab_changed)
        self.text_vinyl.refresh_fonts(full_rescan=False)
        self.root.after(100, self._poll_bridge)

    def _build_game_import_tab(self):
        scroll, panel = self._make_vertical_scroll(self.game_import_tab)
        scroll.pack(fill=BOTH, expand=True, padx=18, pady=16)
        Label(panel, text="Import into the FH6 vinyl editor", font=("TkDefaultFont", 15, "bold")).pack(anchor="w")
        Label(panel, text="Open your disposable, ungrouped circle template in Create Vinyl Group and leave it open.\n"
              "Check template first. Import replaces its layers; review the result in the game before saving.",
              justify=LEFT, anchor="w", wraplength=1100).pack(fill=X, pady=(8, 16))
        form = Frame(panel)
        form.pack(fill=X)
        self.bridge_json = StringVar()
        self.bridge_count = StringVar(value="100")
        self.bridge_exe = StringVar(value=str(BridgeConfig().executable))
        self.bridge_appid = StringVar(value=BridgeConfig().appid)
        self.bridge_note = StringVar(value="No game changes have been made. Choose generated JSON, then check the template.")
        self.bridge_controls = []
        for row, (text, variable) in enumerate((("Vinyl JSON", self.bridge_json),
                                               ("Ungrouped template layers", self.bridge_count),
                                               ("Existing Windows Painter", self.bridge_exe),
                                               ("Steam App ID", self.bridge_appid))):
            Label(form, text=text, anchor="w").grid(row=row, column=0, sticky="w", padx=(0, 12), pady=6)
            entry = Entry(form, textvariable=variable)
            entry.grid(row=row, column=1, sticky="ew", pady=6)
            self.bridge_controls.append(entry)
            variable.trace_add("write", self._invalidate_import_plan)
        form.columnconfigure(1, weight=1)
        choose = Button(form, text="Choose JSON…", command=self._choose_bridge_json)
        choose.grid(row=0, column=2, padx=8)
        exe = Button(form, text="Choose Painter…", command=self._choose_bridge_exe)
        exe.grid(row=2, column=2, padx=8)
        self.bridge_controls.extend((choose, exe))
        self.bridge_bounds = BooleanVar(value=bool(self._ui_prefs.get("import_boundary_masks", True)))
        self.bridge_bounds_check = Checkbutton(panel, text="Add 4 boundary masks to image imports", variable=self.bridge_bounds)
        self.bridge_bounds_check.pack(anchor="w", pady=(12, 0))
        self.bridge_bounds.trace_add("write", self._bounds_changed)
        self.bridge_controls.append(self.bridge_bounds_check)
        Label(panel, text="Boundary masks help FH6 calculate saved group bounds. Text imports use the masks chosen in Text tools.",
              anchor="w", justify=LEFT, wraplength=1100).pack(fill=X, pady=(2, 0))
        actions = Frame(panel)
        actions.pack(fill=X, pady=16)
        selected = Button(actions, text="Use selected preview JSON", command=self._use_preview_for_import)
        selected.pack(anchor="w", pady=3)
        self.bridge_prepare_button = Button(actions, text="Check template (read only)", command=self._prepare_bridge)
        self.bridge_prepare_button.pack(anchor="w", pady=3)
        self.bridge_write_button = Button(actions, text="Import prepared JSON", state="disabled", command=self._write_bridge)
        self.bridge_write_button.pack(anchor="w", pady=3)
        secondary = Frame(panel)
        secondary.pack(fill=X, pady=(0, 8))
        self.bridge_restore_button = Button(secondary, text="Restore template backup", state="disabled", command=self._restore_bridge)
        self.bridge_restore_button.pack(side=LEFT, padx=10)
        Button(secondary, text="Open import reports", command=self._open_import_reports).pack(side=LEFT, padx=10)
        self.bridge_controls.extend((selected, self.bridge_prepare_button))
        export_row = Frame(panel)
        export_row.pack(fill=X)
        export_button = Button(export_row, text="Export open group JSON… (read only)", command=self._export_bridge)
        export_button.pack(side=LEFT)
        self.bridge_controls.append(export_button)
        Label(export_row, text="Uses the layer count above. Keep your own editable group open and ungrouped.",
              wraplength=700, anchor="w", justify=LEFT).pack(fill=X, pady=6)
        Label(panel, textvariable=self.bridge_note, justify=LEFT, anchor="nw", wraplength=1100).pack(fill=X, pady=10)
        for child in panel.winfo_children():
            if isinstance(child, Label):
                self._bind_wraplength(child, panel)

    def _invalidate_import_plan(self, *_args):
        if self.bridge_busy:
            return
        self.import_plan = None
        if hasattr(self, "bridge_write_button"):
            self.bridge_write_button.config(state="disabled")
            self.bridge_note.set("Settings changed. Check the template again before importing.")

    def _bounds_changed(self, *_args):
        self._invalidate_import_plan()
        prefs = load_ui_preferences()
        prefs["import_boundary_masks"] = bool(self.bridge_bounds.get())
        save_ui_preferences(prefs)

    def _choose_bridge_json(self):
        path = filedialog.askopenfilename(parent=self.root, title="Vinyl JSON", filetypes=[("Vinyl JSON", "*.json")])
        if path:
            self.bridge_json.set(path)

    def _choose_bridge_exe(self):
        path = filedialog.askopenfilename(parent=self.root, title="Existing Windows Painter executable", filetypes=[("Painter executable", "*.exe")])
        if path:
            self.bridge_exe.set(path)

    def _use_preview_for_import(self):
        selected = self.json_list.curselection()
        path = self.json_files[selected[0]] if selected else (self.outputs[-1] if self.outputs else None)
        if path:
            self.bridge_json.set(str(path))
        else:
            self.bridge_note.set("Add a JSON file on the Preview tab, or generate an image first.")

    def _bridge_config(self):
        return BridgeConfig(executable=Path(self.bridge_exe.get()).expanduser(), appid=self.bridge_appid.get().strip())

    def _set_bridge_busy(self, busy):
        self.bridge_busy = busy
        self._refresh_livery_controls()
        for widget in self.bridge_controls:
            widget.config(state="disabled" if busy else "normal")
        self.bridge_write_button.config(state="normal" if self.import_plan and not busy else "disabled")
        restorable = self.restore_plan and (Path(self.restore_plan["run_dir"]) / "write-started.json").is_file()
        self.bridge_restore_button.config(state="normal" if restorable and not busy else "disabled")
        self.generate_button.config(state="disabled" if busy else "normal")

    def _prepare_bridge(self):
        if self.bridge_busy or self.generation_running or self.region_workflow_running:
            self.bridge_note.set("Wait for the current operation to finish.")
            return
        try:
            config = self._bridge_config()
            count = int(self.bridge_count.get())
            source = Path(self.bridge_json.get()).expanduser().resolve()
            config.validate()
        except Exception as exc:
            self.bridge_note.set(str(exc))
            return
        self.import_plan = None
        self._set_bridge_busy(True)
        self.bridge_note.set("Locating the game template and saving a read-only backup. This can take a few minutes…")
        threading.Thread(target=self._bridge_worker, args=(config, source, count, None, "import", bool(self.bridge_bounds.get())), daemon=True).start()

    def _write_bridge(self):
        if self.bridge_busy or not self.import_plan:
            return
        self._set_bridge_busy(True)
        self.bridge_writing = True
        self.restore_plan = self.import_plan
        self.bridge_note.set("Rechecking the template, importing, and verifying memory. Leave the editor unchanged…")
        threading.Thread(target=self._bridge_worker, args=(self._bridge_config(), None, None, self.import_plan), daemon=True).start()

    def _restore_bridge(self):
        if self.bridge_busy or not self.restore_plan:
            return
        self._set_bridge_busy(True)
        self.bridge_writing = True
        self.bridge_note.set("Restoring the original template fields and verifying them. Leave the editor unchanged…")
        config = BridgeConfig(executable=Path(self.restore_plan["executable"]), appid=self.restore_plan["appid"])
        threading.Thread(target=self._bridge_worker, args=(config, None, None, self.restore_plan, "restore"), daemon=True).start()

    def _export_bridge(self):
        if self.bridge_busy or self.generation_running or self.region_workflow_running:
            self.bridge_note.set("Wait for the current operation to finish.")
            return
        try:
            config = self._bridge_config()
            config.validate()
            count = int(self.bridge_count.get())
            if not 100 <= count <= 3000:
                raise ValueError("The ungrouped group must have 100–3000 layers.")
        except Exception as exc:
            self.bridge_note.set(str(exc))
            return
        path = filedialog.asksaveasfilename(parent=self.root, title="Export editable vinyl group",
                    defaultextension=".json", filetypes=[("Vinyl JSON", "*.json")], initialfile="vinyl-export.json")
        if not path:
            return
        self.import_plan = None
        self._set_bridge_busy(True)
        self.bridge_note.set("Locating and exporting the open editable group. Leave the editor unchanged…")
        threading.Thread(target=self._bridge_worker, args=(config, Path(path), count, None, "export"), daemon=True).start()

    def _bridge_worker(self, config, source, count, plan, mode="import", include_bounds=True):
        bridge = ProtonImportBridge(config, log=lambda line: self.queue.put(("log", line)),
                                    spawn=self._popen_registered, finish=self._unregister_process)
        try:
            if mode == "export":
                destination = bridge.export(count, source)
                self.bridge_events.put(("exported", destination, bridge.last_run_dir))
            elif mode == "restore":
                folder = bridge.restore(plan)
                self.bridge_events.put(("restored", None, folder))
            elif plan is None:
                prepared = bridge.prepare(source, count, include_bounds=include_bounds)
                self.bridge_events.put(("prepared", prepared, Path(prepared["run_dir"])))
            else:
                folder = bridge.apply(plan)
                self.bridge_events.put(("imported", None, folder))
        except Exception as exc:
            self.bridge_events.put(("error", str(exc), bridge.last_run_dir or (Path(plan["run_dir"]) if plan else None)))

    def _poll_bridge(self):
        while not self.bridge_events.empty():
            kind, value, folder = self.bridge_events.get_nowait()
            self.last_import_dir = folder
            self.bridge_writing = False
            if kind == "restored":
                self.restore_plan = None
            self.import_plan = value if kind == "prepared" else None
            self._set_bridge_busy(False)
            if kind == "prepared":
                self.bridge_note.set(f"Template checked: {value['visible_layers']} visible + {value.get('mask_layers', value.get('bounds_layers', 4))} mask layers / {value['count']} template layers.\n"
                                     f"Backup saved: {folder}\nLeave the template unchanged, then click Import prepared JSON.")
            elif kind == "imported":
                self.bridge_note.set(f"Import verified in game memory. Review the design in the editor before saving.\nBackup and reports: {folder}")
            elif kind == "restored":
                self.bridge_note.set(f"The original template fields were restored and verified in memory.\nReports: {folder}")
            elif kind == "exported":
                self.bridge_json.set(str(value))
                self.bridge_note.set(f"Full-shape JSON exported without changing the game: {value}\nReports: {folder}")
            else:
                self.bridge_note.set(f"Import stopped: {value}\nReports: {folder or 'none'}")
                self.log_line(f"Import stopped: {value}")
        if not self.closed:
            self.root.after(100, self._poll_bridge)

    def _open_import_reports(self):
        self._open_folder(self.last_import_dir or (ROOT / "runtime" / "linux-import"))

    def on_close(self):
        if self.bridge_writing:
            self.bridge_note.set("Wait for the active game operation to finish before closing the app.")
            self.livery_note.set("Wait for the active game operation to finish before closing the app.")
            return
        super().on_close()

    def _build_preview_tab(self):
        left = Frame(self.import_tab)
        left.pack(side=LEFT, fill=BOTH, expand=True, padx=(0, 10), pady=10)
        right = Frame(self.import_tab)
        right.pack(side=RIGHT, fill=BOTH, expand=True, pady=10)
        self._label(left, "json_files", font=("TkDefaultFont", 12, "bold")).pack(fill=X)
        actions = Frame(left)
        actions.pack(fill=X, pady=8)
        self._button(actions, "add_json", self.add_json).pack(side=LEFT)
        self._button(actions, "remove_json", self.remove_selected_json).pack(side=LEFT, padx=8)
        self._button(actions, "use_outputs", self.use_generated_outputs).pack(side=LEFT)
        self.compact_button = Button(left, text="Fit to layer budget…", command=self._compact_selected_json)
        self.compact_button.pack(anchor="w", pady=(0, 8))
        shell = Frame(left)
        shell.pack(fill=BOTH, expand=True)
        self.json_list = Listbox(shell, height=12)
        self.json_list.pack(side=LEFT, fill=BOTH, expand=True)
        self._attach_listbox_scrollbar(shell, self.json_list)
        self.json_list.bind("<<ListboxSelect>>", self._preview_selected_json)
        self._button(left, "open_output", self.open_output_folder).pack(anchor="w", pady=8)
        self._label(right, "preview", font=("TkDefaultFont", 12, "bold")).pack(fill=X)
        self._label(right, "preview_accuracy_note", wraplength=500, fg=Theme.WARN).pack(fill=X)
        self.import_preview_label = Label(right, text=tr(self.lang, "preview_hint"),
                                          bg="#202020", fg="#dddddd", width=56, height=20)
        self.import_preview_label.pack(fill=BOTH, expand=True, pady=6)
        self.import_preview_label.bind("<Configure>", self._schedule_preview_refresh)

    def _compact_selected_json(self):
        selected = self.json_list.curselection()
        if not selected:
            self.log_line("Select a detailed generated JSON in Preview first.")
            return
        source = Path(self.json_files[selected[0]]).resolve()
        image = filedialog.askopenfilename(
            parent=self.root, title="Choose the original image used to generate this JSON",
            filetypes=[("Images", "*.png *.jpg *.jpeg"), ("All files", "*")],
        )
        if not image:
            return
        budget = simpledialog.askinteger(
            "Fit to layer budget", "Drawable layers in the new JSON:",
            parent=self.root, initialvalue=1000, minvalue=1, maxvalue=3000,
        )
        if budget is None:
            return
        destination = filedialog.asksaveasfilename(
            parent=self.root, title="Save as a new vinyl JSON", initialdir=source.parent,
            initialfile=f"{source.stem}.fit-{budget}.json", defaultextension=".json",
            filetypes=[("Vinyl JSON", "*.json")], confirmoverwrite=False,
        )
        if not destination:
            return
        output = Path(destination).resolve()
        if output.exists():
            self.log_line("Choose a new filename for the fitted design.")
            return
        self.compact_button.config(state="disabled")
        self.log_line(f"Fitting {source.name} to {budget:,} drawable layers…")
        threading.Thread(target=self._compact_worker, args=(source, image, budget, output), daemon=True).start()

    def _compact_worker(self, source, image, budget, output):
        process = None
        try:
            command = [str(GENERATOR_EXE), "--compact-from", str(source), "--compact-to", str(budget),
                       "--output", str(output), image]
            process = self._popen_registered(command, cwd=ROOT, env=build_generator_env(),
                                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                             text=True, encoding="utf-8", errors="replace")
            if process is None:
                return
            report, _ = process.communicate()
            if process.returncode or not output.is_file():
                raise RuntimeError(report.strip() or "The generator did not save the fitted design.")
            self.compact_results.put((output, None))
        except Exception as exc:
            self.compact_results.put((None, str(exc)))
        finally:
            if process is not None:
                self._unregister_process(process)

    def _poll_queue(self):
        super()._poll_queue()
        while not self.compact_results.empty():
            output, error = self.compact_results.get_nowait()
            self.compact_button.config(state="normal")
            if error:
                self.log_line(f"Layer budget fit failed: {error}")
                continue
            if output not in self.json_files:
                self.json_files.append(output)
            self._render_lists()
            index = self.json_files.index(output)
            self.json_list.selection_clear(0, "end")
            self.json_list.selection_set(index)
            self.json_list.see(index)
            self._preview_selected_json()
            self.log_line(f"Saved fitted design: {output}")

    def _build_market_banner(self, parent):
        pass

    def _build_region_paint_tab(self):
        toolbar = Frame(self.region_paint_tab)
        toolbar.pack(fill=X, pady=(8, 0))
        Button(toolbar, text="Open saved session…", command=self._open_region_session).pack(side=LEFT, padx=6)
        Button(toolbar, text="Send current result to import", command=self._region_send_to_import).pack(side=LEFT)
        super()._build_region_paint_tab()

    def _region_open_result_folder(self):
        if self.region_current_output_dir:
            self._open_folder(self.region_current_output_dir)

    def _region_send_to_import(self):
        if self.region_workflow_running or self.bridge_busy:
            self.log_line("Wait for the current operation before sending Region Paint to import.")
            return
        path = Path(self.region_current_output_dir) / "base.json"
        if path.is_file():
            self.add_text_import_paths([path], navigate=True)
        else:
            self.log_line("Complete a region workflow or open a saved session first.")

    def _open_region_session(self, folder=None):
        if self.region_workflow_running or self.bridge_busy or self.generation_running:
            self.log_line("Wait for the current operation before opening another session.")
            return
        folder = folder or filedialog.askdirectory(parent=self.root, title="Open Region Paint session", initialdir=ROOT / "runtime")
        if not folder:
            return
        try:
            from region_painter.state_manager import StateManager
            from region_painter.workflow import restore_checkpoint
            root = Path(folder).resolve()
            if not (root / "state.json").is_file():
                raise ValueError("Choose a Region Paint folder containing state.json.")
            state = StateManager(root)
            if not state.is_first_pass_done or not Path(state.target_path).is_file():
                raise ValueError("The session has no completed first pass or its target image is missing.")
            restored = restore_checkpoint(root, state.active_checkpoint_index)
            if not restored.get("ok"):
                raise ValueError(restored.get("error", "Cannot open session."))
            self.region_current_output_dir = str(root)
            self.region_images = [root / "source.png" if (root / "source.png").is_file() else Path(state.target_path)]
            self._region_cached_pil = None
            self._region_update_image_label()
            self._region_clear_mask()
            self.region_total_var.set(str(state.total_budget))
            self.region_remaining_var.set(str(state.remaining_budget))
            self.region_pass_list.delete(0, "end")
            self._region_active_checkpoint_index = state.active_checkpoint_index
            self._region_checkpoint_data = []
            for index, item in enumerate(state.passes):
                active = index == state.active_checkpoint_index
                self.region_pass_list.insert("end", f"Pass {item.get('pass_num', index+1)} (att {item.get('attempt', 1)}): {item['layers']} layers" + (" ◀" if active else ""))
                self._region_checkpoint_data.append(dict(item, is_active=active, json_path=item['json']))
                if active:
                    self.region_pass_list.selection_set(index)
            self._region_display_preview(Path(restored['preview_png']))
            self._region_heatmap_showing = restored['heatmap_png']
            self.region_status.set("Session opened")
            self._region_update_button_states()
        except Exception as exc:
            self.log_line(f"Cannot open Region Paint session: {exc}")

    def region_add_image(self):
        if self.region_workflow_running:
            return
        before = list(self.region_images)
        super().region_add_image()
        if before != self.region_images:
            self.region_current_output_dir = ""
            self.region_pass_list.delete(0, "end")
            self._region_checkpoint_data = []
            self._region_update_button_states()

    def _region_generate_mask(self):
        if not self.region_shapes or not self.region_images:
            return None
        from PIL import Image
        from region_painter.image_processor import mask_from_canvas_shapes
        with Image.open(self.region_images[0]) as image:
            width, height = image.size
        # Images are drawn at (2, 2); selection coordinates are canvas-relative.
        shapes = [dict(shape, coords=[value-2 for value in shape['coords']]) for shape in self.region_shapes]
        mask = mask_from_canvas_shapes(shapes, width, height, self._region_get_canvas_scale())
        if self.region_current_output_dir:
            from region_painter.state_manager import StateManager
            state = StateManager(self.region_current_output_dir)
            if state.working_width and state.working_height:
                mask = mask.resize((state.working_width, state.working_height), Image.Resampling.NEAREST)
        return mask

    def _region_start_first_pass(self):
        if self.bridge_busy or self.generation_running:
            self.log_line("Wait for the current operation before starting Region Paint.")
            return
        super()._region_start_first_pass()

    def _region_start_pass(self):
        if self.bridge_busy or self.generation_running:
            self.log_line("Wait for the current operation before refining a region.")
            return
        super()._region_start_pass()

    def _region_stop(self):
        self.shutdown_event.set()
        self.region_status.set("Stopping…")
        self.region_stop_btn.config(state="disabled")

    def start_generate(self):
        if self.region_workflow_running or self.bridge_busy:
            self.log_line("Wait for the current operation before starting image generation.")
            return
        profile = self._selected_setting()
        if profile:
            custom = self._custom_values() if self.use_custom_settings.get() == "1" else {}
            values = merged_settings_values(profile, custom)
            try:
                validate_generation_layers(values.get("stopAt", "3000"))
            except ValueError as exc:
                self.log_line(str(exc))
                self.status.set(str(exc))
                return
        super().start_generate()


    def _label(self, parent, key, **kwargs):
        if key == "generate_step_run_hint":
            kwargs.setdefault("bg", self._parent_bg(parent))
            kwargs.setdefault("fg", Theme.TEXT)
            return Label(parent, text="Choose 1–3000 layers. Allow 4 slots for boundary masks and 1 for a visible background when importing.", **kwargs)
        return super()._label(parent, key, **kwargs)

    def log_line(self, message):
        message = str(message)
        if "FH6 probe cache:" in message:
            message = f"Output folder: {GENERATED_OUTPUT_DIR}"
        message = message.replace("added it to Import.", "added it to Preview.")
        message = message.replace("to import list.", "to preview list.")
        super().log_line(message)

    def _on_main_tab_changed(self, _event=None):
        self._schedule_preview_refresh()
        self._on_text_tab_changed()

    def add_text_import_paths(self, paths, *, navigate=False):
        if self.bridge_busy:
            self.log_line("Wait for the current game operation before sending another text design to import.")
            return 0
        added = 0
        for raw in paths:
            path = Path(raw)
            if path.is_file() and path not in self.json_files:
                self.json_files.append(path)
                if path not in self.outputs:
                    self.outputs.append(path)
                added += 1
        self._render_lists()
        if paths:
            self.bridge_json.set(str(paths[-1]))
        if navigate:
            self.tabs.select(self.game_import_tab)
        return added

    def _on_language(self, _event=None):
        self.lang = LANGUAGES.get(self.lang_combo.get(), "en")
        prefs = load_ui_preferences()
        prefs["ui_language"] = self.lang
        save_ui_preferences(prefs)
        for widget, key, option in self.translated:
            try:
                widget.config(**{option: tr(self.lang, key)})
            except TclError:
                pass
        self.tabs.tab(self.generate_tab, text=tr(self.lang, "generate_tab"))
        self.tabs.tab(self.import_tab, text=tr(self.lang, "preview"))
        self.tabs.tab(self.text_vinyl_tab, text=tr(self.lang, "text_tab"))
        self.tabs.tab(self.region_paint_tab, text=tr(self.lang, "region_paint_tab"))
        self.text_vinyl.on_language_changed()
        self.text_vinyl.update_theme_hints()
        self._refresh_gpu_combo()
        if self.photo is None:
            for label in self._preview_labels():
                label.config(text=tr(self.lang, "preview_hint"))

    def refresh_processes(self):
        self.processes = []
        self.selected_pid.set("")

    def start_update_check(self):
        # Upstream updates distribute the Windows application, not this port.
        self.wheel_router = install_wheel_routing(self.root, (self.region_canvas_left, self.region_canvas_right))
        self.update_state = {"status": "disabled"}

    def ensure_live_game_pid(self):
        self.log_line("Use the Game Import tab for game actions.")
        return None

    def run_subprocess(self, cmd, timeout=None):
        self.log_line("Direct game helpers are disabled. Use the Game Import tab.")
        return 1

    def _open_folder(self, folder):
        folder = Path(folder).resolve()
        folder.mkdir(parents=True, exist_ok=True)
        try:
            subprocess.Popen(["xdg-open", str(folder)], stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError as exc:
            self.log_line(f"Unable to open folder: {exc}")

    def open_output_folder(self):
        self._open_folder(self.outputs[-1].parent if self.outputs else GENERATED_OUTPUT_DIR)

    def open_preset_folder(self):
        self._open_folder(USER_SETTINGS_DIR)

    def open_runtime_folder(self):
        self._open_folder(ROOT)


def main():
    parser = argparse.ArgumentParser(description="Forza Painter Linux GUI with Proton game import")
    parser.add_argument("images", nargs="*", help="Optional image or vinyl JSON files to open")
    parser.add_argument("--ui-scale", type=float, default=1.0, help="Font scale multiplier (0.75–2.5); default uses desktop DPI")
    args = parser.parse_args()
    if not 0.75 <= args.ui_scale <= 2.5:
        parser.error("--ui-scale must be between 0.75 and 2.5")
    json_paths = [Path(p) for p in args.images if Path(p).suffix.lower() == ".json"]
    images = [p for p in args.images if Path(p).suffix.lower() != ".json"]
    app = LinuxApp(images, ui_scale=args.ui_scale)
    if json_paths:
        app.add_text_import_paths(json_paths, navigate=True)
    app.run()


if __name__ == "__main__":
    main()
