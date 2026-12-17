from pathlib import Path
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

try:
    import sv_ttk
except ImportError:
    sv_ttk = None

import data_engine
from data_engine import OperationCancelledError
from models import TaggingState
from ui_table import EditableTagTable

TAG_PLACEHOLDER = "New tag name"
FILTER_PLACEHOLDER = "Filter files..."
BATCH_PLACEHOLDER = "Value"


class SDIQueryApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("SDI Query")
        self.root.geometry("1180x740")
        self.root.minsize(960, 600)

        self.state = TaggingState()
        self._theme_mode = "light"
        self._is_busy = False
        self._cancel_event: threading.Event | None = None

        self._tag_placeholder_active = False
        self._filter_placeholder_active = False
        self._batch_placeholder_active = False

        self._build_ui()
        self._apply_theme("light")
        self._bind_sort_status_hook()
        self._sync_ui_after_state_change(reset_sort=True)

    def _apply_theme(self, mode: str):
        self._theme_mode = mode
        style = ttk.Style()

        if sv_ttk is not None:
            sv_ttk.set_theme(mode)
        else:
            if "vista" in style.theme_names():
                style.theme_use("vista")
            elif "clam" in style.theme_names():
                style.theme_use("clam")

        is_dark = mode == "dark"
        muted_fg = "#9CA3AF" if is_dark else "#6E7681"
        badge_fg = "#58A6FF" if is_dark else "#0969DA"
        active_fg = "#E8E8E8" if is_dark else "#1B1F23"
        placeholder_fg = "#6E7681" if is_dark else "#8C959F"

        style.configure("Treeview", rowheight=28, font=("Segoe UI", 10))
        style.configure("Treeview.Heading", font=("Segoe UI", 10, "bold"))
        style.configure("TLabelframe.Label", font=("Segoe UI", 10, "bold"))
        style.configure("Header.TLabel", font=("Segoe UI", 13, "bold"))
        style.configure("Muted.TLabel", foreground=muted_fg)
        style.configure("CountBadge.TLabel", font=("Segoe UI", 9, "bold"), foreground=badge_fg)
        style.configure("Placeholder.TEntry", foreground=placeholder_fg)
        style.configure("ActiveInput.TEntry", foreground=active_fg)

        if hasattr(self, "tag_table"):
            self.tag_table.apply_theme(mode)
        if hasattr(self, "btn_theme"):
            self.btn_theme.configure(text="☀ Light" if is_dark else "🌙 Dark")

    def _toggle_theme(self):
        next_mode = "dark" if self._theme_mode == "light" else "light"
        self._apply_theme(next_mode)

    def _build_ui(self):
        main_frame = ttk.Frame(self.root, padding=(14, 10, 14, 8))
        main_frame.pack(fill=tk.BOTH, expand=True)

        # ================= Header Bar =================
        header_bar = ttk.Frame(main_frame)
        header_bar.pack(fill=tk.X, pady=(0, 8))

        ttk.Label(header_bar, text="SDI Query", style="Header.TLabel").pack(side=tk.LEFT)
        self.btn_theme = ttk.Button(
            header_bar, text="🌙 Dark", width=9, command=self._toggle_theme
        )
        self.btn_theme.pack(side=tk.RIGHT)

        # ================= 1 · Source =================
        step1_frame = ttk.LabelFrame(main_frame, text="1 · Source", padding=(10, 8))
        step1_frame.pack(fill=tk.X, pady=(0, 8))

        row1 = ttk.Frame(step1_frame)
        row1.pack(fill=tk.X, pady=(0, 6))

        self.btn_select_folder = ttk.Button(
            row1, text="Select Folder", command=self._on_select_folder
        )
        self.btn_select_folder.pack(side=tk.LEFT)

        self.folder_label_var = tk.StringVar(value="No folder selected")
        ttk.Label(row1, textvariable=self.folder_label_var, style="Muted.TLabel").pack(
            side=tk.LEFT, padx=10
        )

        row2 = ttk.Frame(step1_frame)
        row2.pack(fill=tk.X)

        ttk.Label(row2, text="Preview:", style="Muted.TLabel").pack(side=tk.LEFT, padx=(0, 8))

        self.btn_add_preview = ttk.Button(
            row2, text="+ Add", command=self._on_add_preview_column, state=tk.DISABLED
        )
        self.btn_add_preview.pack(side=tk.LEFT)

        self.add_preview_var = tk.StringVar()
        self.add_preview_combo = ttk.Combobox(
            row2, textvariable=self.add_preview_var, width=22, state=tk.DISABLED
        )
        self.add_preview_combo.pack(side=tk.LEFT, padx=(4, 14))
        self.add_preview_combo.bind("<Return>", lambda _: self._on_add_preview_column())

        self.btn_remove_preview = ttk.Button(
            row2,
            text="− Remove",
            command=self._on_remove_preview_column,
            state=tk.DISABLED,
        )
        self.btn_remove_preview.pack(side=tk.LEFT)

        self.remove_preview_var = tk.StringVar()
        self.remove_preview_combo = ttk.Combobox(
            row2,
            textvariable=self.remove_preview_var,
            state="readonly",
            width=20,
        )
        self.remove_preview_combo.pack(side=tk.LEFT, padx=(4, 0))
        self.remove_preview_combo.config(state=tk.DISABLED)

        # ================= 2 · Files & Tags =================
        step2_frame = ttk.LabelFrame(main_frame, text="2 · Files & Tags", padding=(10, 8))
        step2_frame.pack(fill=tk.BOTH, expand=True, pady=(0, 8))

        # Toolbar Row 1: Tag columns & JSON templates
        toolbar1 = ttk.Frame(step2_frame)
        toolbar1.pack(fill=tk.X, pady=(0, 6))

        ttk.Button(toolbar1, text="+ Tag", command=self._on_add_tag_column).pack(side=tk.LEFT)

        self.tag_name_entry = ttk.Entry(toolbar1, width=20)
        self.tag_name_entry.pack(side=tk.LEFT, padx=(4, 12))
        self._set_entry_placeholder(self.tag_name_entry, TAG_PLACEHOLDER, "_tag_placeholder_active")
        self.tag_name_entry.bind(
            "<FocusIn>",
            lambda _: self._on_entry_focus_in(self.tag_name_entry, "_tag_placeholder_active"),
        )
        self.tag_name_entry.bind(
            "<FocusOut>",
            lambda _: self._on_entry_focus_out(
                self.tag_name_entry, TAG_PLACEHOLDER, "_tag_placeholder_active"
            ),
        )
        self.tag_name_entry.bind("<Return>", lambda _: self._on_add_tag_column())

        ttk.Button(toolbar1, text="− Tag", command=self._on_remove_tag_column).pack(side=tk.LEFT)

        self.remove_tag_var = tk.StringVar(
            value=self.state.tag_cols[0] if self.state.tag_cols else ""
        )
        self.remove_tag_combo = ttk.Combobox(
            toolbar1,
            textvariable=self.remove_tag_var,
            values=self.state.tag_cols,
            state="readonly",
            width=16,
        )
        self.remove_tag_combo.pack(side=tk.LEFT, padx=(4, 0))

        ttk.Button(toolbar1, text="Export JSON", command=self._on_export_template).pack(
            side=tk.RIGHT
        )
        ttk.Button(toolbar1, text="Import JSON", command=self._on_import_template).pack(
            side=tk.RIGHT, padx=(0, 6)
        )

        # Toolbar Row 2: Filter + live count badge (left) & Batch Fill (right)
        toolbar2 = ttk.Frame(step2_frame)
        toolbar2.pack(fill=tk.X, pady=(0, 6))

        ttk.Label(toolbar2, text="Filter:", style="Muted.TLabel").pack(side=tk.LEFT, padx=(0, 6))
        self.filter_var = tk.StringVar()
        self.filter_entry = ttk.Entry(toolbar2, textvariable=self.filter_var, width=24)
        self.filter_entry.pack(side=tk.LEFT)
        self._set_entry_placeholder(
            self.filter_entry, FILTER_PLACEHOLDER, "_filter_placeholder_active"
        )
        self.filter_entry.bind(
            "<FocusIn>",
            lambda _: self._on_entry_focus_in(self.filter_entry, "_filter_placeholder_active"),
        )
        self.filter_entry.bind(
            "<FocusOut>",
            lambda _: self._on_entry_focus_out(
                self.filter_entry, FILTER_PLACEHOLDER, "_filter_placeholder_active"
            ),
        )
        self.filter_var.trace_add("write", self._on_filter_changed)

        ttk.Button(toolbar2, text="✕", width=3, command=self._clear_filter).pack(
            side=tk.LEFT, padx=(4, 12)
        )

        self.count_badge_var = tk.StringVar(value="0 / 0  ·  0 checked")
        ttk.Label(toolbar2, textvariable=self.count_badge_var, style="CountBadge.TLabel").pack(
            side=tk.LEFT
        )

        # Right side: Batch Fill
        self.btn_batch_apply = ttk.Button(
            toolbar2, text="Apply", command=self._on_batch_fill_clicked
        )
        self.btn_batch_apply.pack(side=tk.RIGHT)

        self.batch_val_entry = ttk.Entry(toolbar2, width=18)
        self.batch_val_entry.pack(side=tk.RIGHT, padx=(4, 6))
        self._set_entry_placeholder(
            self.batch_val_entry, BATCH_PLACEHOLDER, "_batch_placeholder_active"
        )
        self.batch_val_entry.bind(
            "<FocusIn>",
            lambda _: self._on_entry_focus_in(self.batch_val_entry, "_batch_placeholder_active"),
        )
        self.batch_val_entry.bind(
            "<FocusOut>",
            lambda _: self._on_entry_focus_out(
                self.batch_val_entry, BATCH_PLACEHOLDER, "_batch_placeholder_active"
            ),
        )
        self.batch_val_entry.bind("<Return>", lambda _: self._on_batch_fill_clicked())

        self.batch_tag_var = tk.StringVar(
            value=self.state.tag_cols[0] if self.state.tag_cols else ""
        )
        self.batch_tag_combo = ttk.Combobox(
            toolbar2,
            textvariable=self.batch_tag_var,
            values=self.state.tag_cols,
            state="readonly",
            width=14,
        )
        self.batch_tag_combo.pack(side=tk.RIGHT, padx=(4, 0))
        ttk.Label(toolbar2, text="Fill:", style="Muted.TLabel").pack(side=tk.RIGHT, padx=(0, 4))

        self.tag_table = EditableTagTable(
            step2_frame,
            self.state,
            on_selection_changed=self._update_counts_and_merge_button,
            on_status_message=self._set_status,
        )
        self.tag_table.pack(fill=tk.BOTH, expand=True)

        # ================= 3 · Export Bar =================
        export_bar = ttk.Frame(main_frame, padding=(2, 2, 2, 0))
        export_bar.pack(fill=tk.X)

        ttk.Label(export_bar, text="UTF-8 CSV (JMP 16)", style="Muted.TLabel").pack(side=tk.LEFT)

        self.btn_merge = ttk.Button(
            export_bar,
            text="Merge & Export CSV (0)",
            style="Accent.TButton",
            command=self._on_merge_clicked,
            state=tk.DISABLED,
        )
        self.btn_merge.pack(side=tk.RIGHT)

        self.btn_cancel = ttk.Button(
            export_bar,
            text="Cancel",
            command=self._on_cancel_clicked,
            state=tk.DISABLED,
        )
        self.btn_cancel.pack(side=tk.RIGHT, padx=(0, 8))

        # ================= Bottom Progress & Status Bar =================
        bottom_bar = ttk.Frame(self.root, padding=(12, 4, 12, 6))
        bottom_bar.pack(fill=tk.X, side=tk.BOTTOM)

        self.status_var = tk.StringVar(value="Ready.")
        ttk.Label(bottom_bar, textvariable=self.status_var, anchor=tk.W).pack(
            side=tk.LEFT, fill=tk.X, expand=True
        )

        self.pct_var = tk.StringVar(value="0%")
        ttk.Label(
            bottom_bar, textvariable=self.pct_var, width=7, anchor=tk.E, font=("Segoe UI", 9, "bold")
        ).pack(side=tk.RIGHT, padx=(6, 6))

        self.progress_bar = ttk.Progressbar(
            bottom_bar, orient="horizontal", length=180, mode="determinate", maximum=100
        )
        self.progress_bar.pack(side=tk.RIGHT)

    # -------------------- Placeholder Helpers --------------------
    def _set_entry_placeholder(self, entry: ttk.Entry, text: str, flag_attr: str):
        setattr(self, flag_attr, True)
        entry.configure(style="Placeholder.TEntry")
        entry.delete(0, tk.END)
        entry.insert(0, text)

    def _on_entry_focus_in(self, entry: ttk.Entry, flag_attr: str):
        if getattr(self, flag_attr):
            setattr(self, flag_attr, False)
            entry.configure(style="ActiveInput.TEntry")
            entry.delete(0, tk.END)

    def _on_entry_focus_out(self, entry: ttk.Entry, placeholder: str, flag_attr: str):
        if not entry.get().strip():
            self._set_entry_placeholder(entry, placeholder, flag_attr)

    def _get_entry_value(self, entry: ttk.Entry, flag_attr: str) -> str:
        if getattr(self, flag_attr):
            return ""
        return entry.get().strip()

    # -------------------- Status & Progress --------------------
    def _set_status(self, message: str):
        self.status_var.set(message)

    def _set_progress(self, current: int, total: int, message: str):
        pct = 0.0 if total <= 0 else max(0.0, min(100.0, (current / total) * 100.0))
        self.progress_bar["value"] = pct
        self.pct_var.set(f"{pct:.0f}%" if pct in (0.0, 100.0) else f"{pct:.1f}%")
        self.status_var.set(message)

    def _set_busy(self, busy: bool):
        self._is_busy = busy
        self.btn_select_folder.config(state=tk.DISABLED if busy else tk.NORMAL)
        self.btn_cancel.config(state=tk.NORMAL if busy else tk.DISABLED)
        if busy:
            self.btn_add_preview.config(state=tk.DISABLED)
            self.btn_remove_preview.config(state=tk.DISABLED)
            self.btn_merge.config(state=tk.DISABLED)
        else:
            self._refresh_column_selectors()
            self._update_counts_and_merge_button()

    def _bind_sort_status_hook(self):
        orig_cycle = self.tag_table.cycle_sort_column

        def wrapped_cycle(col_name: str):
            msg = orig_cycle(col_name)
            self.status_var.set(msg)
            return msg

        self.tag_table.cycle_sort_column = wrapped_cycle  # type: ignore

    # -------------------- Filter & Count Sync --------------------
    def _on_filter_changed(self, *_args):
        if self._filter_placeholder_active:
            return
        self.tag_table.set_filter(self.filter_var.get())

    def _clear_filter(self):
        self.tag_table.set_filter("")
        if not self._filter_placeholder_active:
            self._set_entry_placeholder(
                self.filter_entry, FILTER_PLACEHOLDER, "_filter_placeholder_active"
            )

    def _update_counts_and_merge_button(self):
        vis = self.tag_table.get_visible_count()
        total = self.tag_table.get_total_count()
        checked = self.tag_table.get_selected_count()
        self.count_badge_var.set(f"{vis} / {total}  ·  {checked} checked")
        self.btn_merge.config(text=f"Merge & Export CSV ({checked})")

        can_merge = (not self._is_busy) and bool(self.state.rows_data and self.state.data_files)
        self.btn_merge.config(state=tk.NORMAL if can_merge else tk.DISABLED)

    def _refresh_column_selectors(self):
        has_files = bool(self.state.data_files)

        candidates = [
            c
            for c in self.state.available_columns
            if c != "Source.Name" and c not in self.state.preview_cols
        ]
        self.add_preview_combo["values"] = candidates
        if has_files and not self._is_busy:
            self.btn_add_preview.config(state=tk.NORMAL)
            self.add_preview_combo.config(state="normal")
            if candidates and self.add_preview_var.get() not in candidates:
                self.add_preview_var.set(candidates[0])
            elif not candidates:
                self.add_preview_var.set("")
        else:
            self.btn_add_preview.config(state=tk.DISABLED)
            self.add_preview_combo.config(state=tk.DISABLED)
            self.add_preview_var.set("")

        if has_files and self.state.preview_cols and not self._is_busy:
            self.btn_remove_preview.config(state=tk.NORMAL)
            self.remove_preview_combo.config(state="readonly")
            self.remove_preview_combo["values"] = self.state.preview_cols
            if self.remove_preview_var.get() not in self.state.preview_cols:
                self.remove_preview_var.set(self.state.preview_cols[-1])
        else:
            self.btn_remove_preview.config(state=tk.DISABLED)
            self.remove_preview_combo.config(state=tk.DISABLED)
            self.remove_preview_combo["values"] = []
            self.remove_preview_var.set("")

        self.remove_tag_combo["values"] = self.state.tag_cols
        self.batch_tag_combo["values"] = self.state.tag_cols
        if self.state.tag_cols:
            self.remove_tag_combo.config(state="readonly")
            self.batch_tag_combo.config(state="readonly")
            if self.remove_tag_var.get() not in self.state.tag_cols:
                self.remove_tag_var.set(self.state.tag_cols[-1])
            if self.batch_tag_var.get() not in self.state.tag_cols:
                self.batch_tag_var.set(self.state.tag_cols[0])
        else:
            self.remove_tag_combo.config(state=tk.DISABLED)
            self.batch_tag_combo.config(state=tk.DISABLED)
            self.remove_tag_var.set("")
            self.batch_tag_var.set("")

    def _sync_ui_after_state_change(self, reset_sort: bool = True):
        self.state.ensure_row_schema()
        if reset_sort:
            self.tag_table.reset_sort_baseline()
        self.tag_table.refresh(keep_sort_baseline=not reset_sort)
        self._refresh_column_selectors()
        self._update_counts_and_merge_button()

    # -------------------- Step 1 Handlers --------------------
    def _on_select_folder(self):
        selected = filedialog.askdirectory(title="Select Folder Containing .xlsx Files")
        if not selected:
            return

        folder = Path(selected)
        try:
            files, headers = data_engine.scan_data_folder(folder)
        except Exception as e:
            messagebox.showwarning("File Scan Warning", str(e))
            return

        self.state.folder_path = folder
        self.state.data_files = files
        self.state.available_columns = headers
        self.state.set_first_row_cache({})

        self.folder_label_var.set(f"{folder}  ·  {len(files)} files, {len(headers)} cols")
        self._start_fetch_preview_rows(list(files))

    def _start_fetch_preview_rows(self, files_snapshot: list[Path]):
        self._cancel_event = threading.Event()
        cancel_ev = self._cancel_event
        self._set_busy(True)
        self._set_progress(0, max(1, len(files_snapshot)), f"Scanning {len(files_snapshot)} files...")

        def on_progress(current: int, total: int, msg: str):
            self.root.after(0, self._set_progress, current, total, msg)

        def worker():
            try:
                cache, elapsed = data_engine.extract_all_first_data_rows(
                    files_snapshot, progress_callback=on_progress, cancel_event=cancel_ev
                )
                self.root.after(0, self._on_preview_cache_loaded, cache, elapsed)
            except OperationCancelledError:
                self.root.after(0, self._on_worker_cancelled)
            except Exception as e:
                self.root.after(0, self._on_worker_error, f"Failed to load preview rows:\n{e}")

        threading.Thread(target=worker, daemon=True).start()

    def _on_preview_cache_loaded(self, cache: dict[str, dict[str, str]], elapsed: float):
        self._cancel_event = None
        self.state.set_first_row_cache(cache)
        self.state.rebuild_preview_rows_from_cache()
        self._set_busy(False)
        self._sync_ui_after_state_change(reset_sort=True)
        count = len(self.state.rows_data)
        self._set_progress(count, max(1, count), f"Loaded {count} files in {elapsed:.2f}s.")

    def _on_add_preview_column(self):
        if not self.state.data_files:
            messagebox.showinfo("Info", "Please select a folder first.")
            return

        col_name = self.add_preview_var.get().strip()
        if not col_name:
            messagebox.showinfo("Info", "Please select or enter a preview column name.")
            return

        if self.state.available_columns and col_name not in self.state.available_columns:
            proceed = messagebox.askyesno(
                "Column Not Found",
                f"Column '{col_name}' was not found in row 1 headers of '{self.state.data_files[0].name}'.\n"
                "Add it anyway?",
            )
            if not proceed:
                return

        try:
            self.state.add_preview_column(col_name)
        except ValueError as e:
            messagebox.showwarning("Duplicate Column", str(e))
            return

        if self.state.rebuild_preview_rows_from_cache():
            self._sync_ui_after_state_change(reset_sort=False)
            self._set_status(f"Added preview column [{col_name}].")
        else:
            self._start_fetch_preview_rows(list(self.state.data_files))

    def _on_remove_preview_column(self):
        if not self.state.preview_cols:
            return

        target = self.remove_preview_var.get().strip()
        if not target or target not in self.state.preview_cols:
            return

        try:
            self.state.remove_preview_column(target)
            self._sync_ui_after_state_change(reset_sort=False)
            self._set_status(f"Removed preview column [{target}].")
        except ValueError as e:
            messagebox.showwarning("Cannot Remove", str(e))

    # -------------------- Step 2 Handlers --------------------
    def _on_add_tag_column(self):
        new_col = self._get_entry_value(self.tag_name_entry, "_tag_placeholder_active")
        if not new_col:
            self.tag_name_entry.focus_set()
            return

        try:
            self.state.add_tag_column(new_col)
            self._set_entry_placeholder(
                self.tag_name_entry, TAG_PLACEHOLDER, "_tag_placeholder_active"
            )
            self._sync_ui_after_state_change(reset_sort=False)
            self._set_status(f"Added tag column [{new_col}].")
        except ValueError as e:
            messagebox.showwarning("Duplicate Name", str(e))

    def _on_remove_tag_column(self):
        if not self.state.tag_cols:
            return

        target = self.remove_tag_var.get().strip()
        if not target or target not in self.state.tag_cols:
            return

        self.state.remove_tag_column(target)
        self._sync_ui_after_state_change(reset_sort=False)
        self._set_status(f"Removed tag column [{target}].")

    def _on_batch_fill_clicked(self):
        target_col = self.batch_tag_var.get().strip()
        if not target_col or target_col not in self.state.tag_cols:
            return
        val = self._get_entry_value(self.batch_val_entry, "_batch_placeholder_active")
        updated = self.tag_table.batch_fill_selected(target_col, val)
        if updated == 0:
            self._set_status("Select one or more rows in the table first.")

    def _on_export_template(self):
        self.tag_table.commit_editor()
        if not self.state.rows_data and not self.state.tag_cols and not self.state.preview_cols:
            messagebox.showinfo("Info", "Nothing to export in template.")
            return

        save_path = filedialog.asksaveasfilename(
            title="Export Template",
            defaultextension=".json",
            filetypes=[("JSON Template", "*.json")],
            initialfile="sdi_query_template.json",
        )
        if save_path:
            try:
                warnings = self.state.save_to_template(Path(save_path))
                self._set_status(f"Template exported: {Path(save_path).name}")
                if warnings:
                    messagebox.showwarning("Template Export Warning", "\n".join(warnings))
            except Exception as e:
                messagebox.showerror("Export Error", f"Failed to export template:\n{e}")

    def _on_import_template(self):
        self.tag_table.commit_editor()
        load_path = filedialog.askopenfilename(
            title="Import Template",
            filetypes=[("JSON Template", "*.json")],
        )
        if not load_path:
            return

        try:
            warnings, should_refetch = self.state.load_from_template(Path(load_path))
            if should_refetch and self.state.data_files:
                if self.state.rebuild_preview_rows_from_cache():
                    should_refetch = False

            self._sync_ui_after_state_change(reset_sort=False)
            self._set_status(f"Imported template: {Path(load_path).name}")

            if warnings:
                messagebox.showwarning("Template Import Warning", "\n".join(warnings))

            if should_refetch and self.state.data_files:
                self._start_fetch_preview_rows(list(self.state.data_files))
        except Exception as e:
            messagebox.showerror("Import Error", f"Failed to import template:\n{e}")

    # -------------------- Step 3 Handlers --------------------
    def _on_cancel_clicked(self):
        if self._cancel_event is not None:
            self._cancel_event.set()
            self.btn_cancel.config(state=tk.DISABLED)
            self._set_status("Cancelling...")

    def _on_merge_clicked(self):
        self.tag_table.commit_editor()
        if not self.state.data_files or not self.state.rows_data:
            return

        selected_files = self.state.get_selected_data_files()
        if not selected_files:
            messagebox.showwarning(
                "No Files Selected",
                "Please check at least one file before exporting.",
            )
            return

        output_path = filedialog.asksaveasfilename(
            title="Save Merged CSV",
            defaultextension=".csv",
            filetypes=[("CSV File", "*.csv")],
            initialfile="merged_for_jmp.csv",
        )
        if not output_path:
            return

        self._cancel_event = threading.Event()
        cancel_ev = self._cancel_event
        self._set_busy(True)
        self._set_progress(0, len(selected_files), "Starting merge...")

        files_snap = list(selected_files)
        tags_snap = list(self.state.tag_cols)
        rows_snap = [dict(r) for r in self.state.rows_data]
        out_path = Path(output_path)

        def on_progress(current: int, total: int, msg: str):
            self.root.after(0, self._set_progress, current, total, msg)

        def worker():
            try:
                total_rows, elapsed, warnings = data_engine.merge_and_export_csv(
                    files_snap,
                    tags_snap,
                    rows_snap,
                    out_path,
                    progress_callback=on_progress,
                    cancel_event=cancel_ev,
                )
                self.root.after(0, self._on_merge_success, total_rows, out_path, elapsed, warnings)
            except OperationCancelledError:
                self.root.after(0, self._on_worker_cancelled)
            except Exception as e:
                self.root.after(0, self._on_worker_error, f"Merge and export failed:\n{e}")

        threading.Thread(target=worker, daemon=True).start()

    def _on_merge_success(
        self, total_rows: int, output_path: Path, elapsed: float, warnings: list[str]
    ):
        self._cancel_event = None
        self._set_busy(False)
        self._sync_ui_after_state_change(reset_sort=False)
        self._set_progress(1, 1, f"Done: {total_rows:,} rows in {elapsed:.2f}s.")

        summary = (
            f"Export complete.\n\n"
            f"• Rows: {total_rows:,}\n"
            f"• Time: {elapsed:.2f}s\n"
            f"• File: {output_path}"
        )
        if warnings:
            shown = warnings[:5]
            extra = f"\n...and {len(warnings) - 5} more." if len(warnings) > 5 else ""
            summary += "\n\nSchema notices:\n• " + "\n• ".join(shown) + extra

        messagebox.showinfo("Export Complete", summary)

    def _on_worker_cancelled(self):
        self._cancel_event = None
        self._set_busy(False)
        self._sync_ui_after_state_change(reset_sort=False)
        self._set_progress(0, 1, "Cancelled.")

    def _on_worker_error(self, err_msg: str):
        self._cancel_event = None
        self._set_busy(False)
        self._sync_ui_after_state_change(reset_sort=False)
        self.pct_var.set("Err")
        self._set_status("Error occurred.")
        messagebox.showerror("Execution Error", err_msg)
