from pathlib import Path
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import data_engine
from models import TaggingState
from ui_table import EditableTagTable

TAG_PLACEHOLDER = "Enter new tag column name"


class SDIQueryApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("SDI Query")
        self.root.geometry("1160x720")
        self.root.minsize(960, 580)

        self.state = TaggingState()
        self._is_placeholder_active = False
        self._setup_styles()
        self._build_ui()
        self._bind_sort_status_hook()

    def _setup_styles(self):
        style = ttk.Style()
        if "vista" in style.theme_names():
            style.theme_use("vista")
        elif "clam" in style.theme_names():
            style.theme_use("clam")
        style.configure("Treeview", rowheight=26, font=("Segoe UI", 10))
        style.configure("Treeview.Heading", font=("Segoe UI", 10, "bold"))
        style.configure("TLabelframe.Label", font=("Segoe UI", 10, "bold"))
        style.configure("Placeholder.TEntry", foreground="#888888")
        style.configure("ActiveInput.TEntry", foreground="#111111")

    def _build_ui(self):
        main_frame = ttk.Frame(self.root, padding=12)
        main_frame.pack(fill=tk.BOTH, expand=True)

        # ================= Step 1: Folder Selection & Preview Columns =================
        step1_frame = ttk.LabelFrame(
            main_frame, text="Step 1: Data Source & Preview Columns (Row 1 Values)", padding=10
        )
        step1_frame.pack(fill=tk.X, pady=(0, 8))

        row1 = ttk.Frame(step1_frame)
        row1.pack(fill=tk.X, pady=(0, 6))

        ttk.Button(row1, text="Select Folder (.xlsx)", command=self._on_select_folder).pack(
            side=tk.LEFT
        )
        self.folder_label_var = tk.StringVar(value="No folder selected")
        ttk.Label(row1, textvariable=self.folder_label_var, foreground="#333333").pack(
            side=tk.LEFT, padx=10
        )

        row2 = ttk.Frame(step1_frame)
        row2.pack(fill=tk.X)

        self.btn_add_preview = ttk.Button(
            row2, text="Add Preview Column", command=self._on_add_preview_column, state=tk.DISABLED
        )
        self.btn_add_preview.pack(side=tk.LEFT)

        self.add_preview_var = tk.StringVar()
        self.add_preview_combo = ttk.Combobox(
            row2, textvariable=self.add_preview_var, width=20, state=tk.DISABLED
        )
        self.add_preview_combo.pack(side=tk.LEFT, padx=(4, 14))
        self.add_preview_combo.bind("<Return>", lambda _: self._on_add_preview_column())

        self.btn_remove_preview = ttk.Button(
            row2,
            text="Remove Preview Column",
            command=self._on_remove_preview_column,
            state=tk.DISABLED,
        )
        self.btn_remove_preview.pack(side=tk.LEFT)

        self.remove_preview_var = tk.StringVar()
        self.remove_preview_combo = ttk.Combobox(
            row2,
            textvariable=self.remove_preview_var,
            state="readonly",
            width=18,
        )
        self.remove_preview_combo.pack(side=tk.LEFT, padx=(4, 14))
        self.remove_preview_combo.config(state=tk.DISABLED)

        self.preview_cols_var = tk.StringVar(
            value=f"Preview Columns: {', '.join(self.state.preview_cols)}"
        )
        ttk.Label(row2, textvariable=self.preview_cols_var, foreground="#555555").pack(
            side=tk.LEFT
        )

        # ================= Step 2: File List & Tag Editor =================
        step2_frame = ttk.LabelFrame(
            main_frame,
            text="Step 2: File List & Tag Editor (Click checkbox header for All/None; click column header to sort)",
            padding=10,
        )
        step2_frame.pack(fill=tk.BOTH, expand=True, pady=(0, 8))

        toolbar = ttk.Frame(step2_frame)
        toolbar.pack(fill=tk.X, pady=(0, 6))

        ttk.Button(toolbar, text="Add Tag Column", command=self._on_add_tag_column).pack(
            side=tk.LEFT
        )

        self.tag_name_entry = ttk.Entry(toolbar, width=26)
        self.tag_name_entry.pack(side=tk.LEFT, padx=(4, 14))
        self._set_tag_placeholder()
        self.tag_name_entry.bind("<FocusIn>", self._on_tag_entry_focus_in)
        self.tag_name_entry.bind("<FocusOut>", self._on_tag_entry_focus_out)
        self.tag_name_entry.bind("<Return>", lambda _: self._on_add_tag_column())

        ttk.Button(toolbar, text="Remove Tag Column", command=self._on_remove_tag_column).pack(
            side=tk.LEFT
        )

        self.remove_tag_var = tk.StringVar(
            value=self.state.tag_cols[0] if self.state.tag_cols else ""
        )
        self.remove_tag_combo = ttk.Combobox(
            toolbar,
            textvariable=self.remove_tag_var,
            values=self.state.tag_cols,
            state="readonly",
            width=16,
        )
        self.remove_tag_combo.pack(side=tk.LEFT, padx=(4, 0))

        ttk.Button(toolbar, text="Export Template", command=self._on_export_template).pack(
            side=tk.RIGHT
        )
        ttk.Button(toolbar, text="Import Template", command=self._on_import_template).pack(
            side=tk.RIGHT, padx=6
        )

        self.tag_table = EditableTagTable(step2_frame, self.state)
        self.tag_table.pack(fill=tk.BOTH, expand=True)

        # ================= Step 3: Merge & Export =================
        step3_frame = ttk.LabelFrame(main_frame, text="Step 3: Merge All Files & Export", padding=10)
        step3_frame.pack(fill=tk.X)

        self.btn_merge = ttk.Button(
            step3_frame,
            text="Merge & Export CSV",
            command=self._on_merge_clicked,
            state=tk.DISABLED,
        )
        self.btn_merge.pack(side=tk.RIGHT)

        # ================= Bottom Progress & Status Bar =================
        bottom_bar = ttk.Frame(self.root, relief=tk.SUNKEN, padding=(8, 4))
        bottom_bar.pack(fill=tk.X, side=tk.BOTTOM)

        self.status_var = tk.StringVar(value="Ready. Select a folder containing .xlsx files.")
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

    def _set_tag_placeholder(self):
        self._is_placeholder_active = True
        self.tag_name_entry.configure(style="Placeholder.TEntry")
        self.tag_name_entry.delete(0, tk.END)
        self.tag_name_entry.insert(0, TAG_PLACEHOLDER)

    def _on_tag_entry_focus_in(self, _event: tk.Event):
        if self._is_placeholder_active:
            self._is_placeholder_active = False
            self.tag_name_entry.configure(style="ActiveInput.TEntry")
            self.tag_name_entry.delete(0, tk.END)

    def _on_tag_entry_focus_out(self, _event: tk.Event):
        if not self.tag_name_entry.get().strip():
            self._set_tag_placeholder()

    def _get_tag_entry_value(self) -> str:
        if self._is_placeholder_active:
            return ""
        return self.tag_name_entry.get().strip()

    def _set_progress(self, current: int, total: int, message: str):
        pct = 0.0 if total <= 0 else max(0.0, min(100.0, (current / total) * 100.0))
        self.progress_bar["value"] = pct
        self.pct_var.set(f"{pct:.1f}%")
        self.status_var.set(message)

    def _bind_sort_status_hook(self):
        orig_cycle = self.tag_table.cycle_sort_column

        def wrapped_cycle(col_name: str):
            msg = orig_cycle(col_name)
            self.status_var.set(msg)
            return msg

        self.tag_table.cycle_sort_column = wrapped_cycle  # type: ignore

    def _refresh_column_selectors(self):
        has_files = bool(self.state.data_files)

        candidates = [
            c
            for c in self.state.available_columns
            if c != "Source.Name" and c not in self.state.preview_cols
        ]
        self.add_preview_combo["values"] = candidates
        if has_files:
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

        if has_files and self.state.preview_cols:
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
        if self.state.tag_cols:
            self.remove_tag_combo.config(state="readonly")
            if self.remove_tag_var.get() not in self.state.tag_cols:
                self.remove_tag_var.set(self.state.tag_cols[-1])
        else:
            self.remove_tag_combo.config(state=tk.DISABLED)
            self.remove_tag_var.set("")

    def _sync_ui_after_state_change(self, reset_sort: bool = True):
        self.state.ensure_row_schema()
        if reset_sort:
            self.tag_table.reset_sort_baseline()
        self.tag_table.refresh(keep_sort_baseline=not reset_sort)
        self.preview_cols_var.set(f"Preview Columns: {', '.join(self.state.preview_cols)}")
        self._refresh_column_selectors()
        has_files = bool(self.state.data_files)
        can_merge = bool(self.state.rows_data and has_files)
        self.btn_merge.config(state=tk.NORMAL if can_merge else tk.DISABLED)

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

        self.folder_label_var.set(
            f"{folder} ({len(files)} .xlsx files, {len(headers)} header columns)"
        )
        self._start_fetch_preview_rows(list(files), list(self.state.preview_cols))

    def _start_fetch_preview_rows(self, files_snapshot: list[Path], preview_cols_snapshot: list[str]):
        self.btn_add_preview.config(state=tk.DISABLED)
        self.btn_remove_preview.config(state=tk.DISABLED)
        self.btn_merge.config(state=tk.DISABLED)
        self._set_progress(0, 1, f"Loading first-row values from {len(files_snapshot)} files...")

        def worker():
            try:
                preview_rows, elapsed = data_engine.extract_file_preview_rows(
                    files_snapshot, preview_cols_snapshot
                )
                self.root.after(0, self._on_preview_loaded, preview_rows, elapsed)
            except Exception as e:
                self.root.after(0, self._on_worker_error, f"Failed to load preview rows:\n{e}")

        threading.Thread(target=worker, daemon=True).start()

    def _on_preview_loaded(self, preview_rows: list[dict[str, str]], elapsed: float):
        self.state.set_file_preview_rows(preview_rows)
        self._sync_ui_after_state_change(reset_sort=True)
        self._set_progress(
            len(preview_rows),
            max(1, len(preview_rows)),
            f"Loaded {len(preview_rows)} files in {elapsed:.2f}s. Edit tags or sort columns.",
        )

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
                "Column Not Found in Header",
                f"Column '{col_name}' was not found in row 1 headers of '{self.state.data_files[0].name}'.\n"
                "Add it anyway (missing columns will show empty)?",
            )
            if not proceed:
                return

        try:
            self.state.add_preview_column(col_name)
        except ValueError as e:
            messagebox.showwarning("Duplicate Column", str(e))
            return

        self._start_fetch_preview_rows(list(self.state.data_files), list(self.state.preview_cols))

    def _on_remove_preview_column(self):
        if not self.state.preview_cols:
            messagebox.showinfo("Info", "No preview columns to remove.")
            return

        target = self.remove_preview_var.get().strip()
        if not target or target not in self.state.preview_cols:
            messagebox.showinfo("Info", "Please select a valid preview column to remove.")
            return

        try:
            self.state.remove_preview_column(target)
            self._sync_ui_after_state_change(reset_sort=False)
            self.status_var.set(f"Removed preview column [{target}].")
        except ValueError as e:
            messagebox.showwarning("Cannot Remove", str(e))

    # -------------------- Step 2 Handlers --------------------
    def _on_add_tag_column(self):
        new_col = self._get_tag_entry_value()
        if not new_col:
            self.tag_name_entry.focus_set()
            return

        try:
            self.state.add_tag_column(new_col)
            self._set_tag_placeholder()
            self._sync_ui_after_state_change(reset_sort=False)
            self.status_var.set(f"Added tag column [{new_col}].")
        except ValueError as e:
            messagebox.showwarning("Duplicate Name", str(e))

    def _on_remove_tag_column(self):
        if not self.state.tag_cols:
            messagebox.showinfo("Info", "No tag columns to remove.")
            return

        target = self.remove_tag_var.get().strip()
        if not target or target not in self.state.tag_cols:
            messagebox.showinfo("Info", "Please select a valid tag column to remove.")
            return

        self.state.remove_tag_column(target)
        self._sync_ui_after_state_change(reset_sort=False)
        self.status_var.set(f"Removed tag column [{target}].")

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
                self.status_var.set(f"Template exported to: {save_path}")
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
            self._sync_ui_after_state_change(reset_sort=False)
            self.status_var.set(f"Imported template: {Path(load_path).name}")

            if warnings:
                messagebox.showwarning("Template Import Warning", "\n".join(warnings))

            if should_refetch and self.state.data_files:
                self._start_fetch_preview_rows(
                    list(self.state.data_files), list(self.state.preview_cols)
                )
        except Exception as e:
            messagebox.showerror("Import Error", f"Failed to import template:\n{e}")

    # -------------------- Step 3 Handlers --------------------
    def _on_merge_clicked(self):
        self.tag_table.commit_editor()
        if not self.state.data_files or not self.state.rows_data:
            return

        selected_files = self.state.get_selected_data_files()
        if not selected_files:
            messagebox.showwarning(
                "No Files Selected",
                "Please select at least one file in Step 2 before clicking Merge & Export CSV.",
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

        self.btn_add_preview.config(state=tk.DISABLED)
        self.btn_remove_preview.config(state=tk.DISABLED)
        self.btn_merge.config(state=tk.DISABLED)
        self._set_progress(0, len(selected_files), "Starting merge...")

        files_snap = list(selected_files)
        tags_snap = list(self.state.tag_cols)
        rows_snap = [dict(r) for r in self.state.rows_data]
        out_path = Path(output_path)

        def on_progress(current: int, total: int, msg: str):
            self.root.after(0, self._set_progress, current, total, msg)

        def worker():
            try:
                total_rows, elapsed = data_engine.merge_and_export_csv(
                    files_snap,
                    tags_snap,
                    rows_snap,
                    out_path,
                    progress_callback=on_progress,
                )
                self.root.after(0, self._on_merge_success, total_rows, out_path, elapsed)
            except Exception as e:
                self.root.after(0, self._on_worker_error, f"Merge and export failed:\n{e}")

        threading.Thread(target=worker, daemon=True).start()

    def _on_merge_success(self, total_rows: int, output_path: Path, elapsed: float):
        self._sync_ui_after_state_change(reset_sort=False)
        self._set_progress(1, 1, f"Done: {total_rows:,} rows merged in {elapsed:.2f}s.")
        messagebox.showinfo(
            "Export Complete",
            f"Merge and tag mapping completed.\n\n"
            f"• Total Rows: {total_rows:,}\n"
            f"• Elapsed Time: {elapsed:.2f}s\n"
            f"• Saved To: {output_path}",
        )

    def _on_worker_error(self, err_msg: str):
        self._sync_ui_after_state_change(reset_sort=False)
        self.pct_var.set("Err")
        self.status_var.set("Error occurred. Please check the message dialog.")
        messagebox.showerror("Execution Error", err_msg)