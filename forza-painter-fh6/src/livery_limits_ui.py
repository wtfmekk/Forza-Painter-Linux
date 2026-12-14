"""The native Livery Limits tab; worker operations share the game-action lock."""
import queue
import threading
from pathlib import Path
from tkinter import BOTH, LEFT, X, Button, Entry, Frame, Label, StringVar, ttk
from livery_limits import DEFAULT_LIMIT, STOCK_LIMITS, LimitConfig, LiveryLimitBridge, parse_limit
from ui_preferences import load_ui_preferences, save_ui_preferences
from app_paths import ROOT


class LiveryLimitsUI:
    def _init_livery_limits(self):
        self.livery_session = None
        self.livery_events = queue.Queue()
        self.last_livery_dir = None

    def _build_livery_limits_tab(self):
        area, panel = self._make_vertical_scroll(self.livery_limits_tab)
        area.pack(fill=BOTH, expand=True, padx=18, pady=16)
        Label(panel, text='Livery surface limits', font=('TkDefaultFont', 15, 'bold')).pack(anchor='w')
        Label(panel, text='Raise the Apply Vinyls & Decals limit for all 11 surfaces in this running FH6 session.\n'
              'Start with Scan game limits, then choose Apply selected limit. Nothing is applied automatically.',
              anchor='w', justify=LEFT).pack(fill=X, pady=(10, 16))
        prefs = load_ui_preferences()
        try:
            chosen = parse_limit(prefs.get('livery_surface_limit', DEFAULT_LIMIT))
        except ValueError:
            chosen = DEFAULT_LIMIT
        except RuntimeError:
            chosen = DEFAULT_LIMIT
        self.livery_limit = StringVar(value=str(chosen))
        self.livery_appid = StringVar(value=LimitConfig().appid)
        self.livery_note = StringVar(value='Not scanned. The game limits have not been changed by this tab.')
        self.livery_summary = StringVar(value='Original limits: 1,000 or 3,000, depending on the surface.')
        form = Frame(panel)
        form.pack(fill=X)
        Label(form, text='Layers per surface').grid(row=0, column=0, sticky='w', padx=(0, 14), pady=6)
        self.livery_combo = ttk.Combobox(form, textvariable=self.livery_limit, values=('3000', '5000', '10000', '15000', '20000', '30000'), width=15)
        self.livery_combo.grid(row=0, column=1, sticky='w')
        Label(form, text='Custom whole number: 3,000–30,000').grid(row=1, column=1, sticky='w', pady=4)
        Label(form, text='Steam App ID').grid(row=2, column=0, sticky='w', padx=(0, 14), pady=6)
        self.livery_appid_entry = Entry(form, textvariable=self.livery_appid, width=17)
        self.livery_appid_entry.grid(row=2, column=1, sticky='w')
        self.livery_appid.trace_add('write', self._invalidate_livery_session)
        presets = Frame(panel)
        presets.pack(fill=X, pady=12)
        self.livery_preset_buttons = []
        for title, value in (('10,000', '10000'), ('30,000', '30000')):
            button = Button(presets, text=title, command=lambda v=value: self.livery_limit.set(v))
            button.pack(side=LEFT, padx=(0, 8))
            self.livery_preset_buttons.append(button)
        Label(panel, textvariable=self.livery_summary, anchor='w', justify=LEFT).pack(fill=X, pady=8)
        actions = Frame(panel)
        actions.pack(fill=X, pady=8)
        self.livery_scan_button = Button(actions, text='Scan game limits (read only)', command=lambda: self._start_livery('scan'))
        self.livery_apply_button = Button(actions, text='Apply selected limit', state='disabled', command=lambda: self._start_livery('apply'))
        self.livery_restore_button = Button(actions, text='Restore original surface limits', state='disabled', command=lambda: self._start_livery('restore'))
        for button in (self.livery_scan_button, self.livery_apply_button, self.livery_restore_button):
            button.pack(anchor='w', pady=4)
        Button(panel, text='Open limit reports', command=lambda: self._open_folder(self.last_livery_dir or ROOT / 'runtime/livery-limits')).pack(anchor='w', pady=8)
        Label(panel, textvariable=self.livery_note, anchor='w', justify=LEFT).pack(fill=X, pady=10)
        Label(panel, text='Limits reset when FH6 restarts. Restore changes the limits, not the layers in an existing design.\n'
              'This does not raise Painter’s 3,000-layer generation/import budget. Larger imports need separate validation.',
              anchor='w', justify=LEFT).pack(fill=X, pady=12)
        for child in panel.winfo_children():
            if isinstance(child, Label):
                self._bind_wraplength(child, panel)
        self.root.after(100, self._poll_livery)

    def _invalidate_livery_session(self, *_args):
        self.livery_session = None
        self.livery_note.set('Steam settings changed. Scan the game again.')
        self.livery_summary.set('Not scanned for this Steam App ID.')
        self._refresh_livery_controls()

    def _refresh_livery_controls(self):
        if not hasattr(self, 'livery_scan_button'):
            return
        busy = self.bridge_busy
        state = 'disabled' if busy else 'normal'
        for widget in (self.livery_scan_button, self.livery_combo, self.livery_appid_entry, *self.livery_preset_buttons):
            widget.config(state=state)
        self.livery_apply_button.config(state='normal' if self.livery_session and not busy else 'disabled')
        overridden = self.livery_session and self.livery_session['plan']['tables'][0]['values'] != STOCK_LIMITS
        self.livery_restore_button.config(state='normal' if overridden and not busy else 'disabled')

    def _start_livery(self, action):
        if self.bridge_busy or self.generation_running or self.region_workflow_running:
            self.livery_note.set('Wait for the current operation to finish.')
            return
        try:
            limit = DEFAULT_LIMIT if action == 'restore' else parse_limit(self.livery_limit.get())
            config = LimitConfig(appid=self.livery_appid.get().strip())
            config.validate()
            if action != 'scan' and not self.livery_session:
                raise ValueError('Scan the game limits first.')
        except Exception as exc:
            self.livery_note.set(str(exc))
            return
        session = self.livery_session
        if action == 'scan':
            self.livery_session = None
        self._invalidate_import_plan()
        self._set_bridge_busy(True)
        self.bridge_writing = action != 'scan'
        self.livery_note.set('Scanning the running game (read only). This can take up to a few minutes…' if action == 'scan'
                             else 'Rechecking the game tables, changing the limits, and verifying every value…')
        threading.Thread(target=self._livery_worker, args=(config, action, limit, session), daemon=True).start()

    def _livery_worker(self, config, action, limit, session):
        bridge = LiveryLimitBridge(config, log=lambda line: self.queue.put(('log', line)),
                                   spawn=self._popen_registered, finish=self._unregister_process)
        try:
            result = bridge.run(action, limit, session)
            self.livery_events.put((action, result, None, bridge.last_run_dir))
        except Exception as exc:
            self.livery_events.put((action, None, str(exc), bridge.last_run_dir))

    def _poll_livery(self):
        while not self.livery_events.empty():
            action, result, error, folder = self.livery_events.get_nowait()
            self.last_livery_dir = folder
            self.bridge_writing = False
            self.livery_session = result
            self._set_bridge_busy(False)
            if error:
                self.livery_note.set(f'Livery operation stopped: {error}\nReports: {folder or "none"}')
                self.log_line(f'Livery limits stopped: {error}')
            else:
                plan = result['plan']
                values = plan['tables'][0]['values']
                summary = 'Original 1,000 / 3,000 surface limits' if values == STOCK_LIMITS else f'{values[0]:,} layers on each surface'
                self.livery_summary.set(f'{summary} — {len(plan["tables"])} matching table(s), 11 surfaces each.')
                if action == 'scan':
                    message = 'Scan complete. No game values changed. Apply is now available.'
                elif action == 'restore':
                    message = 'Original surface limits restored and verified in memory.'
                else:
                    message = 'Selected limits applied and verified in memory. Check the surface counter in FH6.'
                    prefs = load_ui_preferences()
                    prefs['livery_surface_limit'] = values[0]
                    save_ui_preferences(prefs)
                self.livery_note.set(f'{message}\nReports: {folder}')
                self.log_line(message)
        if not self.closed:
            self.root.after(100, self._poll_livery)
