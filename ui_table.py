import tkinter as tk
from tkinter import ttk
from models import TaggingState


def _sort_key(val: str):
    """Sort numeric strings numerically when possible, otherwise case-insensitively."""
    text = (val or "").strip()
    if text == "":
        return (2, "")
    try:
        return (0, float(text))
    except ValueError:
        return (1, text.lower())


class EditableTagTable(ttk.Frame):
    """Sortable, checkable, and tag-editable table widget with keyboard and clipboard support."""

    def __init__(self, parent: tk.Widget, state: TaggingState):
        super().__init__(parent)
        self.state = state
        self.active_editor: tk.Entry | None = None
        self.active_cell: tuple[int, str] | None = None
        self._ignore_next_focus_out = False
        self.sort_col: str | None = None
        self.sort_direction: str | None = None  # None | "desc" | "asc"
        self._original_order: list[dict[str, str]] = []
        self._build_widgets()

    def _build_widgets(self):
        self.tree = ttk.Treeview(self, show="tree headings", selectmode="extended")
        vsb = ttk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        hsb = ttk.Scrollbar(self, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)

        self.tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")

        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=1)

        self.tree.column("#0", width=82, minwidth=72, stretch=False, anchor=tk.CENTER)
        self.tree.heading("#0", text="☑ All", command=self.toggle_select_all)

        self.tree.bind("<Double-1>", self._on_double_click)
        self.tree.bind("<Button-1>", self._on_single_click)
        self.tree.bind("<Return>", self._on_tree_return)
        self.tree.bind("<space>", self._on_tree_space)
        self.tree.bind("<Control-c>", self._on_tree_copy)
        self.tree.bind("<Control-C>", self._on_tree_copy)

    def _all_rows_selected(self) -> bool:
        if not self.state.rows_data:
            return False
        valid_names = [
            str(r.get("Source.Name", "")).strip()
            for r in self.state.rows_data
            if str(r.get("Source.Name", "")).strip()
        ]
        if not valid_names:
            return False
        return all(name in self.state.selected_files for name in valid_names)

    def _update_select_all_header(self) -> None:
        if self._all_rows_selected():
            self.tree.heading("#0", text="☑ All", command=self.toggle_select_all)
        else:
            self.tree.heading("#0", text="☐ All", command=self.toggle_select_all)

    def toggle_select_all(self) -> None:
        """Toggle select-all / deselect-all across all file rows."""
        self.commit_editor()
        if not self.state.rows_data:
            return

        select_all = not self._all_rows_selected()
        for idx, row in enumerate(self.state.rows_data):
            self.state.set_row_selected(row, select_all)
            iid = str(idx)
            if self.tree.exists(iid):
                self.tree.item(iid, text="☑" if select_all else "☐")

        self._update_select_all_header()

    def _toggle_row_checkbox(self, row_idx: int) -> None:
        if not (0 <= row_idx < len(self.state.rows_data)):
            return
        row = self.state.rows_data[row_idx]
        new_state = not self.state.is_row_selected(row)
        self.state.set_row_selected(row, new_state)
        iid = str(row_idx)
        if self.tree.exists(iid):
            self.tree.item(iid, text="☑" if new_state else "☐")
        self._update_select_all_header()

    def _on_tree_space(self, _event: tk.Event) -> str:
        if self.active_editor is not None:
            return ""
        selected = self.tree.selection()
        if not selected:
            return ""
        target_state = not self.state.is_row_selected(self.state.rows_data[int(selected[0])])
        for iid in selected:
            idx = int(iid)
            if 0 <= idx < len(self.state.rows_data):
                self.state.set_row_selected(self.state.rows_data[idx], target_state)
                if self.tree.exists(iid):
                    self.tree.item(iid, text="☑" if target_state else "☐")
        self._update_select_all_header()
        return "break"

    def reset_sort_baseline(self) -> None:
        """Reset sort state and original row order baseline."""
        self.sort_col = None
        self.sort_direction = None
        self._original_order = list(self.state.rows_data)

    def cycle_sort_column(self, col_name: str) -> str:
        """Cycle sort state: Descending -> Ascending -> None, returning a status message."""
        self.commit_editor()

        if not self._original_order and self.state.rows_data:
            self._original_order = list(self.state.rows_data)

        if self.sort_col != col_name:
            self.sort_col = col_name
            self.sort_direction = "desc"
        else:
            if self.sort_direction == "desc":
                self.sort_direction = "asc"
            elif self.sort_direction == "asc":
                self.sort_col = None
                self.sort_direction = None
            else:
                self.sort_direction = "desc"

        self._apply_current_sort()
        self.refresh(keep_sort_baseline=True)

        if self.sort_col is None or self.sort_direction is None:
            return f"Sort cleared (None) for [{col_name}]"
        direction_label = "Descending" if self.sort_direction == "desc" else "Ascending"
        return f"Sorting [{col_name}]: {direction_label}"

    def _apply_current_sort(self) -> None:
        if self.sort_col is None or self.sort_direction is None:
            if self._original_order:
                current_map = {id(r): r for r in self.state.rows_data}
                self.state.rows_data = [
                    current_map[id(r)] for r in self._original_order if id(r) in current_map
                ]
            return

        reverse = self.sort_direction == "desc"
        target = self.sort_col
        self.state.rows_data.sort(key=lambda r: _sort_key(r.get(target, "")), reverse=reverse)

    def _format_header_text(self, col_name: str, is_first_col: bool) -> str:
        if col_name == "Source.Name" or col_name in self.state.preview_cols:
            prefix = "📌 "
        elif col_name in self.state.tag_cols:
            prefix = "🏷️ "
        else:
            prefix = "📌 " if is_first_col else ""

        arrow = ""
        if self.sort_col == col_name and self.sort_direction == "desc":
            arrow = " ▼"
        elif self.sort_col == col_name and self.sort_direction == "asc":
            arrow = " ▲"

        return f"{prefix}{col_name}{arrow}"

    def refresh(self, keep_sort_baseline: bool = False) -> None:
        """Render columns and rows from TaggingState."""
        self.commit_editor()
        self.tree.delete(*self.tree.get_children())

        if not keep_sort_baseline:
            self._original_order = list(self.state.rows_data)

        display_cols = self.state.get_display_columns()
        if not display_cols:
            self._update_select_all_header()
            return

        self.tree["columns"] = display_cols

        for idx, col in enumerate(display_cols):
            header_text = self._format_header_text(col, is_first_col=(idx == 0))
            self.tree.heading(col, text=header_text, command=lambda c=col: self.cycle_sort_column(c))
            width = 220 if col == "Source.Name" or idx == 0 else 150
            self.tree.column(col, width=width, minwidth=95, anchor=tk.W)

        for idx, row in enumerate(self.state.rows_data):
            values = [row.get(c, "") for c in display_cols]
            check_glyph = "☑" if self.state.is_row_selected(row) else "☐"
            self.tree.insert("", tk.END, iid=str(idx), text=check_glyph, values=values)

        self._update_select_all_header()

    def _resolve_cell_from_xy(self, x: int, y: int) -> tuple[int, str] | None:
        """Resolve (row_idx, col_name) from Treeview (x, y) coordinates."""
        region = self.tree.identify("region", x, y)
        if region != "cell":
            return None

        row_id = self.tree.identify_row(y)
        col_id = self.tree.identify_column(x)
        if not row_id or not col_id or col_id == "#0":
            return None

        try:
            col_index = int(col_id.replace("#", "")) - 1
            row_idx = int(row_id)
        except ValueError:
            return None

        display_cols = self.state.get_display_columns()
        if not (0 <= col_index < len(display_cols)):
            return None
        if not (0 <= row_idx < len(self.state.rows_data)):
            return None

        return row_idx, display_cols[col_index]

    def _on_single_click(self, event: tk.Event) -> str:
        col_id = self.tree.identify_column(event.x)
        row_id = self.tree.identify_row(event.y)

        if col_id == "#0" and row_id:
            self.commit_editor()
            try:
                self._toggle_row_checkbox(int(row_id))
            except ValueError:
                pass
            return "break"

        resolved = self._resolve_cell_from_xy(event.x, event.y)
        if resolved is not None:
            row_idx, col_name = resolved
            if self.active_editor is not None and self.active_cell != (row_idx, col_name):
                self.commit_editor()
            if col_name in self.state.tag_cols:
                self.active_cell = (row_idx, col_name)
        return ""

    def _on_tree_return(self, _event: tk.Event) -> str:
        """Pressing Enter on a selected row opens the first editable tag cell."""
        selected = self.tree.selection()
        if not selected or not self.state.tag_cols:
            return ""
        try:
            row_idx = int(selected[0])
        except ValueError:
            return ""
        target_col = (
            self.active_cell[1]
            if self.active_cell and self.active_cell[1] in self.state.tag_cols
            else self.state.tag_cols[0]
        )
        self._open_editor_at(row_idx, target_col)
        return "break"

    def _on_tree_copy(self, _event: tk.Event) -> str:
        """Copy currently focused tag cell or selected rows when not actively editing an entry."""
        if self.active_editor is not None:
            return ""
        if self.active_cell is not None:
            r_idx, c_name = self.active_cell
            if 0 <= r_idx < len(self.state.rows_data):
                val = self.state.rows_data[r_idx].get(c_name, "")
                self.clipboard_clear()
                self.clipboard_append(val)
                return "break"

        selected = self.tree.selection()
        if selected:
            display_cols = self.state.get_display_columns()
            lines = []
            for iid in selected:
                idx = int(iid)
                if 0 <= idx < len(self.state.rows_data):
                    row = self.state.rows_data[idx]
                    lines.append("\t".join(row.get(c, "") for c in display_cols))
            if lines:
                self.clipboard_clear()
                self.clipboard_append("\n".join(lines))
                return "break"
        return ""

    def _on_double_click(self, event: tk.Event) -> str:
        resolved = self._resolve_cell_from_xy(event.x, event.y)
        if resolved is None:
            return ""

        row_idx, col_name = resolved
        if col_name not in self.state.tag_cols:
            return ""

        self._open_editor_at(row_idx, col_name)
        return "break"

    def _on_editor_focus_out(self, _event: tk.Event) -> None:
        if self._ignore_next_focus_out:
            self._ignore_next_focus_out = False
            return
        self.commit_editor()

    def _open_editor_at(self, row_idx: int, col_name: str) -> None:
        """Open inline Entry editor at (row_idx, col_name) and bind navigation + clipboard keys."""
        if not self.state.rows_data or col_name not in self.state.tag_cols:
            return
        row_count = len(self.state.rows_data)
        row_idx = max(0, min(row_count - 1, row_idx))

        display_cols = self.state.get_display_columns()
        if col_name not in display_cols:
            return

        iid = str(row_idx)
        if not self.tree.exists(iid):
            return

        if self.active_editor is not None:
            prev_meta = getattr(self.active_editor, "_edit_meta", None)
            if prev_meta == (row_idx, col_name):
                self.active_editor.focus_set()
                return
            self.commit_editor()

        self.tree.see(iid)
        self.tree.selection_set(iid)
        self.tree.focus(iid)
        self.tree.update_idletasks()

        col_idx_zero_based = display_cols.index(col_name)
        col_id = f"#{col_idx_zero_based + 1}"
        bbox = self.tree.bbox(iid, col_id)
        if not bbox:
            return

        x, y, width, height = bbox
        current_val = self.state.rows_data[row_idx].get(col_name, "")
        self.active_cell = (row_idx, col_name)

        editor = tk.Entry(self.tree, font=("Segoe UI", 10), relief=tk.SOLID, borderwidth=1)
        editor.place(x=x, y=y, width=max(width, 60), height=max(height, 24))
        editor.insert(0, current_val)
        editor.select_range(0, tk.END)
        editor.icursor(tk.END)

        self._ignore_next_focus_out = True
        editor.focus_set()
        self.after(80, lambda: setattr(self, "_ignore_next_focus_out", False))

        editor._edit_meta = (row_idx, col_name)  # type: ignore
        editor.bind("<Return>", self._on_editor_return)
        editor.bind("<Escape>", lambda _: self._cancel_editor())
        editor.bind("<FocusOut>", self._on_editor_focus_out)
        editor.bind("<Tab>", self._on_editor_tab_next)
        editor.bind("<Shift-Tab>", self._on_editor_tab_prev)
        editor.bind("<ISO_Left_Tab>", self._on_editor_tab_prev)
        editor.bind("<Up>", self._on_editor_move_up)
        editor.bind("<Down>", self._on_editor_move_down)

        editor.bind("<Control-c>", self._on_editor_copy)
        editor.bind("<Control-C>", self._on_editor_copy)
        editor.bind("<Control-v>", self._on_editor_paste)
        editor.bind("<Control-V>", self._on_editor_paste)
        editor.bind("<Control-x>", self._on_editor_cut)
        editor.bind("<Control-X>", self._on_editor_cut)

        self.active_editor = editor

    def _on_editor_return(self, _event: tk.Event) -> str:
        meta = getattr(self.active_editor, "_edit_meta", None)
        self.commit_editor()
        if meta:
            row_idx, col_name = meta
            if row_idx + 1 < len(self.state.rows_data):
                self._open_editor_at(row_idx + 1, col_name)
        return "break"

    def _on_editor_tab_next(self, _event: tk.Event) -> str:
        meta = getattr(self.active_editor, "_edit_meta", None)
        self.commit_editor()
        if not meta or not self.state.tag_cols or not self.state.rows_data:
            return "break"

        row_idx, col_name = meta
        row_count = len(self.state.rows_data)
        tag_count = len(self.state.tag_cols)
        t_idx = self.state.tag_cols.index(col_name) if col_name in self.state.tag_cols else 0

        if t_idx + 1 < tag_count:
            next_row, next_col = row_idx, self.state.tag_cols[t_idx + 1]
        else:
            next_row = (row_idx + 1) % row_count
            next_col = self.state.tag_cols[0]

        self._open_editor_at(next_row, next_col)
        return "break"

    def _on_editor_tab_prev(self, _event: tk.Event) -> str:
        meta = getattr(self.active_editor, "_edit_meta", None)
        self.commit_editor()
        if not meta or not self.state.tag_cols or not self.state.rows_data:
            return "break"

        row_idx, col_name = meta
        row_count = len(self.state.rows_data)
        tag_count = len(self.state.tag_cols)
        t_idx = self.state.tag_cols.index(col_name) if col_name in self.state.tag_cols else 0

        if t_idx - 1 >= 0:
            prev_row, prev_col = row_idx, self.state.tag_cols[t_idx - 1]
        else:
            prev_row = (row_idx - 1) % row_count
            prev_col = self.state.tag_cols[-1]

        self._open_editor_at(prev_row, prev_col)
        return "break"

    def _on_editor_move_up(self, _event: tk.Event) -> str:
        meta = getattr(self.active_editor, "_edit_meta", None)
        self.commit_editor()
        if meta and self.state.rows_data:
            row_idx, col_name = meta
            target_row = max(0, row_idx - 1)
            self._open_editor_at(target_row, col_name)
        return "break"

    def _on_editor_move_down(self, _event: tk.Event) -> str:
        meta = getattr(self.active_editor, "_edit_meta", None)
        self.commit_editor()
        if meta and self.state.rows_data:
            row_idx, col_name = meta
            target_row = min(len(self.state.rows_data) - 1, row_idx + 1)
            self._open_editor_at(target_row, col_name)
        return "break"

    def _on_editor_copy(self, _event: tk.Event) -> str:
        if self.active_editor is None:
            return ""
        widget = self.active_editor
        try:
            selected_text = widget.selection_get()
        except tk.TclError:
            selected_text = widget.get()
        self.clipboard_clear()
        self.clipboard_append(selected_text)
        return "break"

    def _on_editor_paste(self, _event: tk.Event) -> str:
        if self.active_editor is None:
            return ""
        widget = self.active_editor
        try:
            clip_text = self.clipboard_get()
        except tk.TclError:
            return "break"
        clean_text = clip_text.splitlines()[0] if "\n" in clip_text or "\r" in clip_text else clip_text
        try:
            if widget.selection_present():
                start = widget.index(tk.SEL_FIRST)
                end = widget.index(tk.SEL_LAST)
                widget.delete(start, end)
                widget.insert(start, clean_text)
            else:
                widget.insert(tk.INSERT, clean_text)
        except tk.TclError:
            widget.delete(0, tk.END)
            widget.insert(0, clean_text)
        return "break"

    def _on_editor_cut(self, _event: tk.Event) -> str:
        if self.active_editor is None:
            return ""
        widget = self.active_editor
        try:
            if widget.selection_present():
                selected_text = widget.selection_get()
                start = widget.index(tk.SEL_FIRST)
                end = widget.index(tk.SEL_LAST)
                widget.delete(start, end)
            else:
                selected_text = widget.get()
                widget.delete(0, tk.END)
            self.clipboard_clear()
            self.clipboard_append(selected_text)
        except tk.TclError:
            pass
        return "break"

    def commit_editor(self) -> None:
        if self.active_editor is None:
            return
        editor = self.active_editor
        self.active_editor = None
        self._ignore_next_focus_out = False

        row_idx, col_name = editor._edit_meta  # type: ignore
        new_val = editor.get().strip()
        editor.destroy()

        if 0 <= row_idx < len(self.state.rows_data):
            self.state.rows_data[row_idx][col_name] = new_val
            display_cols = self.state.get_display_columns()
            iid = str(row_idx)
            if self.tree.exists(iid):
                self.tree.item(
                    iid, values=[self.state.rows_data[row_idx].get(c, "") for c in display_cols]
                )

    def _cancel_editor(self) -> None:
        if self.active_editor is not None:
            self.active_editor.destroy()
            self.active_editor = None
        self._ignore_next_focus_out = False