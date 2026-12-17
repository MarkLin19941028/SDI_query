from dataclasses import dataclass, field
import json
from pathlib import Path

from data_engine import DEFAULT_PREVIEW_COLUMNS, build_preview_rows_from_cache


def _sanitize_col_list(raw: object, fallback: list[str]) -> list[str]:
    """Ensure a column list is a deduplicated list of non-empty strings."""
    if not isinstance(raw, list):
        return list(fallback)
    cleaned: list[str] = []
    seen: set[str] = set()
    for item in raw:
        if isinstance(item, str):
            name = item.strip()
            if name and name not in seen:
                seen.add(name)
                cleaned.append(name)
    return cleaned if cleaned else list(fallback)


@dataclass
class TaggingState:
    """Maintains session file list, preview columns, tag definitions, and table rows."""

    folder_path: Path | None = None
    data_files: list[Path] = field(default_factory=list)
    available_columns: list[str] = field(default_factory=list)
    preview_cols: list[str] = field(default_factory=lambda: list(DEFAULT_PREVIEW_COLUMNS))
    tag_cols: list[str] = field(default_factory=lambda: ["Stage", "Condition"])
    rows_data: list[dict[str, str]] = field(default_factory=list)
    selected_files: set[str] = field(default_factory=set)
    first_row_cache: dict[str, dict[str, str]] = field(default_factory=dict)
    mode: str = "file_preview"

    def get_display_columns(self) -> list[str]:
        """Return ordered display columns: Source.Name + preview_cols + tag_cols."""
        ordered_preview = ["Source.Name"] + [c for c in self.preview_cols if c != "Source.Name"]
        all_cols = ordered_preview + [c for c in self.tag_cols if c not in ordered_preview]
        return all_cols

    def ensure_row_schema(self) -> None:
        """Guarantee every row dict has all display columns with string values."""
        display_cols = self.get_display_columns()
        for row in self.rows_data:
            for col in display_cols:
                val = row.get(col, "")
                row[col] = "" if val is None else str(val)

    def is_row_selected(self, row: dict[str, str]) -> bool:
        src_name = str(row.get("Source.Name", "")).strip()
        return bool(src_name) and src_name in self.selected_files

    def set_row_selected(self, row: dict[str, str], selected: bool) -> None:
        src_name = str(row.get("Source.Name", "")).strip()
        if not src_name:
            return
        if selected:
            self.selected_files.add(src_name)
        else:
            self.selected_files.discard(src_name)

    def get_selected_data_files(self) -> list[Path]:
        """Return data_files that are currently checked for merging."""
        return [f for f in self.data_files if f.name in self.selected_files]

    def set_first_row_cache(self, cache: dict[str, dict[str, str]]) -> None:
        """Store cached row-2 values keyed by filename for instant preview switching."""
        self.first_row_cache = dict(cache)

    def rebuild_preview_rows_from_cache(self) -> bool:
        """Rebuild preview rows from in-memory cache without disk I/O. Returns True if rebuilt."""
        if not self.data_files or not self.first_row_cache:
            return False
        preview_rows = build_preview_rows_from_cache(
            self.data_files, self.preview_cols, self.first_row_cache
        )
        self.set_file_preview_rows(preview_rows)
        return True

    def batch_set_tag(self, source_names: list[str], tag_col: str, value: str) -> int:
        """Set a tag column value across multiple rows identified by Source.Name."""
        if tag_col not in self.tag_cols:
            return 0
        target_set = {s.strip() for s in source_names if s and s.strip()}
        if not target_set:
            return 0
        clean_val = value.strip()
        updated = 0
        for row in self.rows_data:
            src = str(row.get("Source.Name", "")).strip()
            if src in target_set:
                row[tag_col] = clean_val
                updated += 1
        return updated

    def set_file_preview_rows(self, preview_rows: list[dict[str, str]]) -> None:
        """Set file preview rows while preserving previously entered tag values by Source.Name."""
        old_by_file = {
            str(r.get("Source.Name", "")).strip(): r
            for r in self.rows_data
            if str(r.get("Source.Name", "")).strip()
        }
        had_existing_rows = bool(self.rows_data)
        self.mode = "file_preview"
        merged: list[dict[str, str]] = []
        new_selected: set[str] = set()

        for r in preview_rows:
            fname = str(r.get("Source.Name", "")).strip()
            prev = old_by_file.get(fname, {})
            new_row = dict(r)
            new_row["Source.Name"] = fname
            for col in self.preview_cols:
                new_row.setdefault(col, "")
            for tag in self.tag_cols:
                new_row[tag] = str(prev.get(tag, new_row.get(tag, "")) or "")
            merged.append(new_row)

            if fname:
                if had_existing_rows and fname in old_by_file:
                    if fname in self.selected_files:
                        new_selected.add(fname)
                else:
                    new_selected.add(fname)

        self.rows_data = merged
        self.selected_files = new_selected
        self.ensure_row_schema()

    def add_preview_column(self, col_name: str) -> None:
        """Add a column to extract from the first data row of each file."""
        clean_name = col_name.strip()
        if not clean_name:
            raise ValueError("Preview column name cannot be empty.")
        if clean_name == "Source.Name" or clean_name in self.preview_cols:
            raise ValueError(f"Preview column '{clean_name}' already exists.")
        self.preview_cols.append(clean_name)
        for row in self.rows_data:
            row.setdefault(clean_name, "")

    def remove_preview_column(self, col_name: str) -> None:
        """Remove a preview column (Source.Name cannot be removed)."""
        clean_name = col_name.strip()
        if clean_name == "Source.Name":
            raise ValueError("'Source.Name' is required and cannot be removed.")
        if clean_name in self.preview_cols:
            self.preview_cols.remove(clean_name)
            for row in self.rows_data:
                row.pop(clean_name, None)

    def add_tag_column(self, col_name: str) -> None:
        clean_name = col_name.strip()
        if not clean_name:
            raise ValueError("Tag column name cannot be empty.")
        if clean_name in self.get_display_columns() or clean_name in self.tag_cols:
            raise ValueError(f"Column '{clean_name}' already exists.")
        self.tag_cols.append(clean_name)
        for row in self.rows_data:
            row[clean_name] = ""

    def remove_tag_column(self, col_name: str) -> None:
        clean_name = col_name.strip()
        if clean_name in self.tag_cols:
            self.tag_cols.remove(clean_name)
            for row in self.rows_data:
                row.pop(clean_name, None)

    def save_to_template(self, file_path: Path) -> list[str]:
        """
        Save preview_cols, tag_cols, and tag mappings to a JSON template.
        Returns a list of non-fatal warnings if any.
        """
        self.ensure_row_schema()
        warnings: list[str] = []

        safe_rows: list[dict[str, str]] = []
        display_cols = self.get_display_columns()
        for row in self.rows_data:
            safe_row: dict[str, str] = {
                "_selected": "1" if self.is_row_selected(row) else "0"
            }
            for col in display_cols:
                safe_row[col] = str(row.get(col, "") or "")
            safe_rows.append(safe_row)

        payload = {
            "template_version": 1,
            "mode": self.mode,
            "preview_cols": list(self.preview_cols),
            "tag_cols": list(self.tag_cols),
            "rows_data": safe_rows,
        }
        with open(file_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)

        return warnings

    def load_from_template(self, file_path: Path) -> tuple[list[str], bool]:
        """
        Load preview_cols, tag_cols, and tag mappings from a JSON template with defensive checks.
        Returns (warnings, should_refetch_preview_rows).
        """
        with open(file_path, "r", encoding="utf-8") as f:
            payload = json.load(f)

        if not isinstance(payload, dict):
            raise ValueError("Invalid template format: root JSON must be an object.")

        warnings: list[str] = []
        raw_preview = payload.get("preview_cols")
        raw_tags = payload.get("tag_cols")
        raw_rows = payload.get("rows_data", [])

        if raw_preview is None and raw_tags is None:
            raise ValueError("Template is missing both 'preview_cols' and 'tag_cols'.")

        tpl_preview_cols = _sanitize_col_list(raw_preview, DEFAULT_PREVIEW_COLUMNS)
        tpl_tag_cols = _sanitize_col_list(raw_tags, ["Stage", "Condition"])

        filtered_tag_cols = [
            t for t in tpl_tag_cols if t != "Source.Name" and t not in tpl_preview_cols
        ]
        if len(filtered_tag_cols) != len(tpl_tag_cols):
            warnings.append(
                "Some tag column names conflicted with 'Source.Name' or preview columns and were skipped."
            )

        available_set = {c.strip() for c in self.available_columns if c and c.strip()}
        if available_set:
            valid_preview_cols: list[str] = []
            for p_col in tpl_preview_cols:
                if p_col in available_set:
                    valid_preview_cols.append(p_col)
                else:
                    warnings.append(
                        f"Preview column '{p_col}' not found in current folder headers; skipped."
                    )
        else:
            valid_preview_cols = [c for c in tpl_preview_cols if c != "Source.Name"]

        safe_saved_rows: list[dict[str, str]] = []
        if isinstance(raw_rows, list):
            for r in raw_rows:
                if isinstance(r, dict):
                    safe_saved_rows.append(
                        {str(k): ("" if v is None else str(v)) for k, v in r.items()}
                    )

        if not self.rows_data and not self.data_files:
            self.mode = str(payload.get("mode") or "file_preview")
            self.preview_cols = valid_preview_cols
            self.tag_cols = filtered_tag_cols
            restored_selected: set[str] = set()
            clean_rows: list[dict[str, str]] = []
            for r in safe_saved_rows:
                fname = str(r.get("Source.Name", "")).strip()
                flag = str(r.get("_selected", "1")).strip()
                row_copy = {k: v for k, v in r.items() if k != "_selected"}
                clean_rows.append(row_copy)
                if fname and flag != "0":
                    restored_selected.add(fname)
            self.rows_data = clean_rows
            self.selected_files = restored_selected
            self.ensure_row_schema()
            return warnings, False

        preview_changed = self.preview_cols != valid_preview_cols
        self.preview_cols = valid_preview_cols

        merged_tags = list(self.tag_cols)
        for t in filtered_tag_cols:
            if t not in merged_tags:
                merged_tags.append(t)
        self.tag_cols = merged_tags

        match_key = "Source.Name"
        lookup: dict[str, dict[str, str]] = {}
        for r in safe_saved_rows:
            src_key = str(r.get(match_key, "")).strip()
            if src_key:
                lookup[src_key] = r

        for row in self.rows_data:
            src_key = str(row.get(match_key, "")).strip()
            matched = lookup.get(src_key, {})
            for tag in self.tag_cols:
                if tag in matched and matched[tag] != "":
                    row[tag] = matched[tag]
                else:
                    row.setdefault(tag, "")
            if src_key and "_selected" in matched:
                if str(matched.get("_selected", "1")).strip() == "0":
                    self.selected_files.discard(src_key)
                else:
                    self.selected_files.add(src_key)

        self.ensure_row_schema()
        should_refetch = bool(self.data_files and preview_changed)
        return warnings, should_refetch