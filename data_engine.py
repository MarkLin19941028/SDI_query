from collections.abc import Callable
from pathlib import Path
import time
import openpyxl
import polars as pl

SUPPORTED_EXTENSIONS = {".xlsx"}
DEFAULT_PREVIEW_COLUMNS = ["DateTime", "WaferId"]


def scan_data_folder(folder: Path) -> tuple[list[Path], list[str]]:
    """Scan folder for .xlsx files and read full column headers from row 1 of the first valid file."""
    files = sorted(
        p
        for p in folder.iterdir()
        if p.is_file()
        and p.suffix.lower() in SUPPORTED_EXTENSIONS
        and not p.name.startswith("~$")
    )
    if not files:
        raise FileNotFoundError("No .xlsx files found in the selected folder.")

    headers = _read_xlsx_headers(files[0])
    if not headers:
        raise ValueError(f"No column headers detected in row 1 of '{files[0].name}'.")

    return files, headers


def _read_xlsx_headers(file_path: Path) -> list[str]:
    """Read row 1 headers from the active worksheet of an .xlsx file."""
    wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
    try:
        ws = wb.active
        if ws is None:
            return []
        first_row = next(ws.iter_rows(min_row=1, max_row=1, values_only=True), None)
        if not first_row:
            return []
        return [str(h) if h is not None else "" for h in first_row]
    finally:
        wb.close()


def _read_first_data_row_values(file_path: Path, columns: list[str]) -> dict[str, str]:
    """Read target column values from the first data row (row 2) of an .xlsx file."""
    result = {col: "" for col in columns}
    if not columns:
        return result

    wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
    try:
        ws = wb.active
        if ws is None:
            return result

        rows_iter = ws.iter_rows(min_row=1, max_row=2, values_only=True)
        header_row = next(rows_iter, None)
        data_row = next(rows_iter, None)
        if not header_row or not data_row:
            return result

        header_list = [str(h) if h is not None else "" for h in header_row]
        col_to_idx = {name: idx for idx, name in enumerate(header_list)}
        stripped_to_idx = {name.strip(): idx for idx, name in enumerate(header_list)}

        for col in columns:
            idx = col_to_idx.get(col)
            if idx is None:
                idx = stripped_to_idx.get(col.strip())
            if idx is not None and idx < len(data_row) and data_row[idx] is not None:
                result[col] = str(data_row[idx]).strip()
    except Exception:
        pass
    finally:
        wb.close()

    return result


def extract_file_preview_rows(
    data_files: list[Path], preview_columns: list[str]
) -> tuple[list[dict[str, str]], float]:
    """Build one preview row per .xlsx file with Source.Name and first-row values."""
    start_t = time.perf_counter()
    rows: list[dict[str, str]] = []

    for f in data_files:
        row: dict[str, str] = {"Source.Name": f.name}
        fetched = _read_first_data_row_values(f, preview_columns)
        for col in preview_columns:
            row[col] = fetched.get(col, "")
        rows.append(row)

    elapsed = time.perf_counter() - start_t
    return rows, elapsed


def _read_xlsx_all_data_rows(file_path: Path, expected_col_count: int) -> list[list[str]]:
    """Read all data rows below row 1 header from an .xlsx file, aligned to expected_col_count."""
    wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
    data_rows: list[list[str]] = []
    try:
        ws = wb.active
        if ws is None:
            return data_rows

        for raw_row in ws.iter_rows(min_row=2, values_only=True):
            if raw_row is None:
                continue
            row_vals = [str(v) if v is not None else "" for v in raw_row]
            if all(cell == "" for cell in row_vals):
                continue

            if len(row_vals) < expected_col_count:
                row_vals.extend([""] * (expected_col_count - len(row_vals)))
            elif len(row_vals) > expected_col_count:
                row_vals = row_vals[:expected_col_count]

            data_rows.append(row_vals)
    finally:
        wb.close()

    return data_rows


def merge_and_export_csv(
    data_files: list[Path],
    tag_cols: list[str],
    mapping_rows: list[dict[str, str]],
    output_path: Path,
    progress_callback: Callable[[int, int, str], None] | None = None,
) -> tuple[int, float]:
    """
    Merge all data rows across .xlsx files (keeping only one header row at top),
    append Step 2 tag columns on the right matched by Source.Name, and export UTF-8-SIG .csv.
    """
    start_t = time.perf_counter()

    if not data_files:
        raise ValueError("No .xlsx files available to merge.")

    total_files = len(data_files)
    if progress_callback:
        progress_callback(0, total_files, "Reading base headers...")

    base_headers = _read_xlsx_headers(data_files[0])
    if not base_headers:
        raise ValueError(f"Unable to read headers from '{data_files[0].name}'.")

    expected_col_count = len(base_headers)

    tag_lookup: dict[str, dict[str, str]] = {}
    for r in mapping_rows:
        src_name = (r.get("Source.Name") or "").strip()
        if not src_name:
            continue
        tag_lookup[src_name] = {
            tag: str(r.get(tag, "") or "") for tag in tag_cols
        }

    clean_tag_cols = [t if t not in base_headers else f"{t}_tag" for t in tag_cols]
    orig_to_clean = dict(zip(tag_cols, clean_tag_cols))

    merged_rows: list[dict[str, str]] = []
    for idx, f in enumerate(data_files, start=1):
        if progress_callback:
            progress_callback(idx - 1, total_files, f"Reading ({idx}/{total_files}): {f.name}")

        file_tags = tag_lookup.get(f.name, {t: "" for t in tag_cols})
        file_data_rows = _read_xlsx_all_data_rows(f, expected_col_count)

        for row_vals in file_data_rows:
            record: dict[str, str] = {
                col_name: row_vals[c_idx] for c_idx, col_name in enumerate(base_headers)
            }
            for orig_tag, clean_tag in orig_to_clean.items():
                record[clean_tag] = file_tags.get(orig_tag, "")
            merged_rows.append(record)

        if progress_callback:
            progress_callback(idx, total_files, f"Loaded ({idx}/{total_files}): {f.name}")

    if progress_callback:
        progress_callback(total_files, total_files, "Building table and writing CSV...")

    final_cols = base_headers + clean_tag_cols
    schema = {col: pl.Utf8 for col in final_cols}
    final_df = (
        pl.DataFrame(merged_rows, schema=schema) if merged_rows else pl.DataFrame(schema=schema)
    )

    with open(output_path, "wb") as f:
        f.write(b"\xef\xbb\xbf")
        final_df.write_csv(f)

    elapsed = time.perf_counter() - start_t
    return final_df.height, elapsed