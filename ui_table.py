from collections.abc import Callable
import tkinter as tk
from tkinter import font as tkfont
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
    """Sortable, filterable, checkable, and tag-editable table widget."""

    def __init__(
        self,
        parent: tk.Widget,
        state: TaggingState,
        on_selection_changed: Callable[[], None] | None = None,
        on_status_message: Callable[[str], None] | None = None,
    ):
        super().__init__(parent)
        self.state = state
        self.on_selection_changed = on_selection_changed
        self.on_status_message = on_status_message

        self.active_editor: tk.Entry | None = None
        self.active_cell: tuple[int, str] | None = None
        self._ignore_next_focus_out = False
        self.sort_col: str | None = None
        self.sort_direction: str | None = None  # None | "desc" | "asc"
        self._original_order: list[dict[str, str]] = []
        self._filter_query: str = ""
        self._visible_indices: list[int] = []
        self._theme_mode: str = "light"

        self._build_widgets()
        self.apply_theme("light")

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

        self.tree.column("#0", width=78, minwidth=68, stretch=False, anchor=tk.CENTER)
        self.tree.heading("#0", text="☑ All", command=self.toggle_select_all)

        self.tree.bind("<Double-1>", self._on_double_click)
        self.tree.bind("<Button-1>", self._on_single_click)
        self.tree.bind("<Return>", self._on_tree_return)
        self.tree.bind("<space>", self._on_tree_space)
        self.tree.bind("<Control-c>", self._on_tree_copy)
        self.tree.bind("<Control-C>", self._on_tree_copy)
        self.tree.bind("<Control-v>", self._on_tree_paste)
        self.tree.bind("<Control-V>", self._on_tree_paste)
        self.tree.bind("<Control-d>", self._on_tree_fill_down)
        self.tree.bind("<Control-D>", self._on_tree_fill_down)

    def apply_theme(self, mode: str) -> None:
        """Apply light or dark palette to Treeview zebra and dimmed-unchecked row tags."""
        self._theme_mode = mode
        if mode == "dark":
            self.tree.tag_configure("even", background="#1F1F1F", foreground="#E8E8E8")
            self.tree.tag_configure("odd", background="#262626", foreground="#E8E8E8")
            self.tree.tag_configure("unchecked_even", background="#1F1F1F", foreground="#6E7681")
            self.tree.tag_configure("unchecked_odd", background="#262626", foreground="#6E7681")
        else:
            self.tree.tag_configure("even", background="#FFFFFF", foreground="#1B1F23")
            self.tree.tag_configure("odd", background="#F4F6F9", foreground="#1B1F23")
            self.tree.tag_configure("unchecked_even", background="#FFFFFF", foreground="#8C959F")
            self.tree.tag_configure("unchecked_odd", background="#F4F6F9", foreground="#8C959F")

    def _row_tag(self, vis_pos: int, row: dict[str, str]) -> tuple[str]:
        parity = "odd" if vis_pos % 2 == 1 else "even"
        if self.state.is_row_selected(row):
            return (parity,)
        return (f"unchecked_{parity}",)

    def _notify_selection_changed(self) -> None:
        if self.on_selection_changed:
            self.on_selection_changed()

    def _notify_status(self, msg: str) -> None:
        if self.on_status_message:
            self.on_status_message(msg)

    def set_filter(self, query: str) -> None:
        """Filter visible table rows by substring across Source.Name, preview, and tag columns."""
        self._filter_query = query.strip().lower()
        self.refresh(keep_sort_baseline=True)
        self._notify_selection_changed()

    def get_visible_count(self) -> int:
        return len(self._visible_indices)

    def get_total_count(self) -> int:
        return len(self.state.rows_data)

    def get_selected_count(self) -> int:
        return len(self.state.get_selected_data_files())

    def _all_visible_selected(self) -> bool:
        if not self._visible_indices:
            return False
        valid_names = [
            str(self.state.rows_data[idx].get("Source.Name", "")).strip()
            for idx in self._visible_indices
            if str(self.state.rows_data[idx].get("Source.Name", "")).strip()
        ]
        if not valid_names:
            return False
        return all(name in self.state.selected_files for name in valid_names)

    def _update_select_all_header(self) -> None:
        glyph = "☑ All" if self._all_visible_selected() else "☐ All"
        self.tree.heading("#0", text=glyph, command=self.toggle_select_all)

    def toggle_select_all(self) -> None:
        """Toggle select-all / deselect-all across currently visible (filtered) rows."""
        self.commit_editor()
        if not self._visible_indices:
            return

        select_all = not self._all_visible_selected()
        for vis_pos, row_idx in enumerate(self._visible_indices):
            row = self.state.rows_data[row_idx]
            self.state.set_row_selected(row, select_all)
            iid = str(row_idx)
            if self.tree.exists(iid):
                self.tree.item(
                    iid,
                    text="☑" if select_all else "☐",
                    tags=self._row_tag(vis_pos, row),
                )

        self._update_select_all_header()
        self._notify_selection_changed()

    def _toggle_row_checkbox(self, row_idx: int) -> None:
        if not (0 <= row_idx < len(self.state.rows_data)):
            return
        row = self.state.rows_data[row_idx]
        new_state = not self.state.is_row_selected(row)
        self.state.set_row_selected(row, new_state)
        iid = str(row_idx)
        if self.tree.exists(iid):
            vis_pos = self._visible_indices.index(row_idx) if row_idx in self._visible_indices else 0
            self.tree.item(
                iid,
                text="☑" if new_state else "☐",
                tags=self._row_tag(vis_pos, row),
            )
        self._update_select_all_header()
        self._notify_selection_changed()

    def _on_tree_space(self, _event: tk.Event) -> str:
        if self.active_editor is not None:
            return ""
        selected = self.tree.selection()
        if not selected:
            return ""
        try:
            first_idx = int(selected[0])
        except ValueError:
            return ""
        if not (0 <= first_idx < len(self.state.rows_data)):
            return ""

        target_state = not self.state.is_row_selected(self.state.rows_data[first_idx])
        for iid in selected:
            try:
                idx = int(iid)
            except ValueError:
                continue
            if 0 <= idx < len(self.state.rows_data):
                row = self.state.rows_data[idx]
                self.state.set_row_selected(row, target_state)
                if self.tree.exists(iid):
                    vis_pos = self._visible_indices.index(idx) if idx in self._visible_indices else 0
                    self.tree.item(
                        iid,
                        text="☑" if target_state else "☐",
                        tags=self._row_tag(vis_pos, row),
                    )
        self._update_select_all_header()
        self._notify_selection_changed()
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
            return f"Sort cleared for [{col_name}]"
        direction_label = "Descending" if self.sort_direction == "desc" else "Ascending"
        return f"Sorted [{col_name}]: {direction_label}"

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

    def _estimate_column_width(
        self, col_name: str, header_text: str, visible_rows: list[dict[str, str]], is_source: bool
    ) -> int:
        try:
            measure_font = tkfont.Font(family="Segoe UI", size=10)
            hdr_px = measure_font.measure(header_text) + 28
            sample = visible_rows[:50]
            max_cell_px = max(
                (measure_font.measure(str(r.get(col_name, ""))) + 24 for r in sample),
                default=0,
            )
            px = max(hdr_px, max_cell_px)
        except Exception:
            px = 220 if is_source else 150

        if is_source:
            return max(170, min(340, px))
        return max(110, min(240, px))

    def refresh(self, keep_sort_baseline: bool = False) -> None:
        """Render columns and filtered rows from TaggingState."""
        self.commit_editor()
        self.tree.delete(*self.tree.get_children())

        if not keep_sort_baseline:
            self._original_order = list(self.state.rows_data)

        display_cols = self.state.get_display_columns()
        if not display_cols:
            self._visible_indices = []
            self._update_select_all_header()
            return

        self.tree["columns"] = display_cols

        if self._filter_query:
            q = self._filter_query
            self._visible_indices = [
                idx
                for idx, row in enumerate(self.state.rows_data)
                if any(q in str(row.get(c, "")).lower() for c in display_cols)
            ]
        else:
            self._visible_indices = list(range(len(self.state.rows_data)))

        visible_rows = [self.state.rows_data[i] for i in self._visible_indices]

        for idx, col in enumerate(display_cols):
            header_text = self._format_header_text(col, is_first_col=(idx == 0))
            self.tree.heading(col, text=header_text, command=lambda c=col: self.cycle_sort_column(c))
            is_source = col == "Source.Name" or idx == 0
            width = self._estimate_column_width(col, header_text, visible_rows, is_source)
            self.tree.column(col, width=width, minwidth=90, anchor=tk.W)

        for vis_pos, row_idx in enumerate(self._visible_indices):
            row = self.state.rows_data[row_idx]
            values = [row.get(c, "") for c in display_cols]
            check_glyph = "☑" if self.state.is_row_selected(row) else "☐"
            self.tree.insert(
                "",
                tk.END,
                iid=str(row_idx),
                text=check_glyph,
                values=values,
                tags=self._row_tag(vis_pos, row),
            )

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
        """Pressing Enter on a selected row opens the active or first editable tag cell."""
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
        """Copy currently focused tag cell or selected rows when not actively editing."""
        if self.active_editor is not None:
            return ""
        selected = self.tree.selection()
        if len(selected) <= 1 and self.active_cell is not None:
            r_idx, c_name = self.active_cell
            if 0 <= r_idx < len(self.state.rows_data):
                val = self.state.rows_data[r_idx].get(c_name, "")
                self.clipboard_clear()
                self.clipboard_append(val)
                return "break"

        if selected:
            display_cols = self.state.get_display_columns()
            lines = []
            for iid in selected:
                try:
                    idx = int(iid)
                except ValueError:
                    continue
                if 0 <= idx < len(self.state.rows_data):
                    row = self.state.rows_data[idx]
                    lines.append("\t".join(row.get(c, "") for c in display_cols))
            if lines:
                self.clipboard_clear()
                self.clipboard_append("\n".join(lines))
                return "break"
        return ""

    def _paste_grid_at(self, start_row_idx: int, start_col: str, clip_text: str) -> int:
        """Paste tab/newline-separated grid into editable tag cells across visible rows."""
        if start_col not in self.state.tag_cols or start_row_idx not in self._visible_indices:
            return 0

        lines = clip_text.splitlines()
        if not lines:
            return 0
        grid = [line.split("\t") for line in lines]

        vis_start = self._visible_indices.index(start_row_idx)
        tag_start = self.state.tag_cols.index(start_col)
        display_cols = self.state.get_display_columns()
        pasted_cells = 0

        for r_off, row_vals in enumerate(grid):
            v_pos = vis_start + r_off
            if v_pos >= len(self._visible_indices):
                break
            target_row_idx = self._visible_indices[v_pos]
            row = self.state.rows_data[target_row_idx]
            row_changed = False

            for c_off, raw_val in enumerate(row_vals):
                t_pos = tag_start + c_off
                if t_pos >= len(self.state.tag_cols):
                    break
                target_col = self.state.tag_cols[t_pos]
                row[target_col] = raw_val.strip()
                pasted_cells += 1
                row_changed = True

            if row_changed:
                iid = str(target_row_idx)
                if self.tree.exists(iid):
                    self.tree.item(iid, values=[row.get(c, "") for c in display_cols])

        if pasted_cells > 0:
            self._notify_status(f"Pasted {pasted_cells} cell(s).")
        return pasted_cells

    def _on_tree_paste(self, _event: tk.Event) -> str:
        """Handle Ctrl+V on the table: broadcast 1x1 value across multi-selected rows, or paste grid."""
        if self.active_editor is not None or not self.state.tag_cols or not self._visible_indices:
            return ""
        try:
            clip_text = self.clipboard_get()
        except tk.TclError:
            return "break"

        lines = clip_text.splitlines()
        is_single_cell = len(lines) <= 1 and "\t" not in clip_text
        selected = self.tree.selection()

        if is_single_cell and len(selected) > 1:
            target_col = (
                self.active_cell[1]
                if self.active_cell and self.active_cell[1] in self.state.tag_cols
                else self.state.tag_cols[0]
            )
            single_val = lines[0] if lines else ""
            self.batch_fill_selected(target_col, single_val)
            return "break"

        if self.active_cell is not None and self.active_cell[0] in self._visible_indices:
            start_row, start_col = self.active_cell
            if start_col not in self.state.tag_cols:
                start_col = self.state.tag_cols[0]
        else:
            if not selected:
                return ""
            try:
                start_row = int(selected[0])
            except ValueError:
                return ""
            start_col = self.state.tag_cols[0]

        self._paste_grid_at(start_row, start_col, clip_text)
        return "break"

    def batch_fill_selected(self, tag_col: str, value: str) -> int:
        """Fill the given tag column for all currently highlighted Treeview rows."""
        self.commit_editor()
        if tag_col not in self.state.tag_cols:
            return 0
        selected = self.tree.selection()
        if not selected:
            return 0

        source_names: list[str] = []
        row_indices: list[int] = []
        for iid in selected:
            try:
                idx = int(iid)
            except ValueError:
                continue
            if 0 <= idx < len(self.state.rows_data):
                row_indices.append(idx)
                src = str(self.state.rows_data[idx].get("Source.Name", "")).strip()
                if src:
                    source_names.append(src)

        updated = self.state.batch_set_tag(source_names, tag_col, value)
        display_cols = self.state.get_display_columns()
        for idx in row_indices:
            iid = str(idx)
            if self.tree.exists(iid):
                self.tree.item(
                    iid, values=[self.state.rows_data[idx].get(c, "") for c in display_cols]
                )
        if updated > 0:
            self._notify_status(f"Applied [{tag_col}] = '{value.strip()}' to {updated} row(s).")
        return updated

    def _on_tree_fill_down(self, _event: tk.Event) -> str:
        """Ctrl+D: fill down top selected row's tag value to all selected rows."""
        if self.active_editor is not None or not self.state.tag_cols:
            return ""
        selected = self.tree.selection()
        if len(selected) < 2:
            return ""

        target_col = (
            self.active_cell[1]
            if self.active_cell and self.active_cell[1] in self.state.tag_cols
            else self.state.tag_cols[0]
        )
        try:
            top_idx = int(selected[0])
        except ValueError:
            return ""
        if not (0 <= top_idx < len(self.state.rows_data)):
            return ""

        val = self.state.rows_data[top_idx].get(target_col, "")
        self.batch_fill_selected(target_col, val)
        return "break"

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
        if row_idx not in self._visible_indices:
            return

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
        if meta and meta[0] in self._visible_indices:
            row_idx, col_name = meta
            vis_pos = self._visible_indices.index(row_idx)
            if vis_pos + 1 < len(self._visible_indices):
                self._open_editor_at(self._visible_indices[vis_pos + 1], col_name)
        return "break"

    def _on_editor_tab_next(self, _event: tk.Event) -> str:
        meta = getattr(self.active_editor, "_edit_meta", None)
        self.commit_editor()
        if not meta or not self.state.tag_cols or not self._visible_indices:
            return "break"

        row_idx, col_name = meta
        if row_idx not in self._visible_indices:
            return "break"
        vis_pos = self._visible_indices.index(row_idx)
        tag_count = len(self.state.tag_cols)
        t_idx = self.state.tag_cols.index(col_name) if col_name in self.state.tag_cols else 0

        if t_idx + 1 < tag_count:
            next_row, next_col = row_idx, self.state.tag_cols[t_idx + 1]
        else:
            next_vis = (vis_pos + 1) % len(self._visible_indices)
            next_row = self._visible_indices[next_vis]
            next_col = self.state.tag_cols[0]

        self._open_editor_at(next_row, next_col)
        return "break"

    def _on_editor_tab_prev(self, _event: tk.Event) -> str:
        meta = getattr(self.active_editor, "_edit_meta", None)
        self.commit_editor()
        if not meta or not self.state.tag_cols or not self._visible_indices:
            return "break"

        row_idx, col_name = meta
        if row_idx not in self._visible_indices:
            return "break"
        vis_pos = self._visible_indices.index(row_idx)
        t_idx = self.state.tag_cols.index(col_name) if col_name in self.state.tag_cols else 0

        if t_idx - 1 >= 0:
            prev_row, prev_col = row_idx, self.state.tag_cols[t_idx - 1]
        else:
            prev_vis = (vis_pos - 1) % len(self._visible_indices)
            prev_row = self._visible_indices[prev_vis]
            prev_col = self.state.tag_cols[-1]

        self._open_editor_at(prev_row, prev_col)
        return "break"

    def _on_editor_move_up(self, _event: tk.Event) -> str:
        meta = getattr(self.active_editor, "_edit_meta", None)
        self.commit_editor()
        if meta and meta[0] in self._visible_indices:
            row_idx, col_name = meta
            vis_pos = self._visible_indices.index(row_idx)
            target_vis = max(0, vis_pos - 1)
            self._open_editor_at(self._visible_indices[target_vis], col_name)
        return "break"

    def _on_editor_move_down(self, _event: tk.Event) -> str:
        meta = getattr(self.active_editor, "_edit_meta", None)
        self.commit_editor()
        if meta and meta[0] in self._visible_indices:
            row_idx, col_name = meta
            vis_pos = self._visible_indices.index(row_idx)
            target_vis = min(len(self._visible_indices) - 1, vis_pos + 1)
            self._open_editor_at(self._visible_indices[target_vis], col_name)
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
        meta = getattr(widget, "_edit_meta", None)
        try:
            clip_text = self.clipboard_get()
        except tk.TclError:
            return "break"

        if ("\n" in clip_text or "\r" in clip_text or "\t" in clip_text) and meta:
            self._cancel_editor()
            self._paste_grid_at(meta[0], meta[1], clip_text)
            return "break"

        try:
            if widget.selection_present():
                start = widget.index(tk.SEL_FIRST)
                end = widget.index(tk.SEL_LAST)
                widget.delete(start, end)
                widget.insert(start, clip_text)
            else:
                widget.insert(tk.INSERT, clip_text)
        except tk.TclError:
            widget.delete(0, tk.END)
            widget.insert(0, clip_text)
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
