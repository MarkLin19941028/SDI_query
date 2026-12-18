from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from pathlib import Path
import datetime as dt
import os
import threading
import time
import openpyxl
import polars as pl

try:
    import fastexcel
except ImportError:
    fastexcel = None

SUPPORTED_EXTENSIONS = {".xlsx"}
DEFAULT_PREVIEW_COLUMNS = ["DateTime", "WaferId"]
TARGET_SHEET_NAME = "PDM Data"

class OperationCancelledError(Exception):
    """Raised when a background scan or merge operation is cancelled by the user."""

def _normalize_scalar(val: object) -> str:
    """Normalize a Python/openpyxl cell value to a JMP-friendly string."""
    if val is None:
        return ""
    if isinstance(val, bool):
        return "True" if val else "False"
    if isinstance(val, float):
        if val.is_integer() and abs(val) < 9e15:
            return str(int(val))
        return str(val)
    if isinstance(val, dt.datetime):
        return val.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(val, dt.date):
        return val.strftime("%Y-%m-%d")
    return str(val)

def _normalize_polars_expr(col_name: str, dtype: pl.DataType) -> pl.Expr:
    """Normalize a Polars column expression to Utf8 matching openpyxl string formatting."""
    col = pl.col(col_name)
    if dtype in (pl.Float32, pl.Float64):
        return (
            pl.when(col.is_null())
            .then(pl.lit(""))
            .when(col.is_finite() & ((col % 1.0) == 0.0) & (col.abs() < 9e15))
            .then(col.cast(pl.Int64).cast(pl.Utf8))
            .otherwise(col.cast(pl.Utf8))
            .alias(col_name)
        )
    if dtype == pl.Datetime or isinstance(dtype, pl.Datetime):
        return col.dt.strftime("%Y-%m-%d %H:%M:%S").fill_null("").alias(col_name)
    if dtype == pl.Date:
        return col.dt.strftime("%Y-%m-%d").fill_null("").alias(col_name)
    if dtype == pl.Boolean:
        return (
            pl.when(col)
            .then(pl.lit("True"))
            .when(~col)
            .then(pl.lit("False"))
            .otherwise(pl.lit(""))
            .alias(col_name)
        )
    if dtype == pl.Null:
        return pl.lit("", dtype=pl.Utf8).alias(col_name)
    return col.cast(pl.Utf8).fill_null("").alias(col_name)

def _normalize_polars_df_to_utf8(df: pl.DataFrame) -> pl.DataFrame:
    """Convert all columns in a Polars DataFrame to normalized Utf8 strings."""
    if not df.columns:
        return df
    exprs = [_normalize_polars_expr(c, df.schema[c]) for c in df.columns]
    return df.select(exprs)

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

def _read_xlsx_headers_openpyxl(file_path: Path) -> list[str]:
    """Read row 1 headers from the target worksheet using openpyxl."""
    wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
    try:
        ws = wb[TARGET_SHEET_NAME] if TARGET_SHEET_NAME in wb.sheetnames else wb.active
        if ws is None:
            return []
        first_row = next(ws.iter_rows(min_row=1, max_row=1, values_only=True), None)
        if not first_row:
            return []
        return [str(h) if h is not None else "" for h in first_row]
    finally:
        wb.close()

def _read_xlsx_headers(file_path: Path) -> list[str]:
    """Read row 1 headers using fastexcel with openpyxl fallback."""
    if fastexcel is not None:
        try:
            reader = fastexcel.read_excel(file_path)
            if TARGET_SHEET_NAME not in reader.sheet_names:
                return _read_xlsx_headers_openpyxl(file_path)
            df = reader.load_sheet(TARGET_SHEET_NAME, header_row=None, n_rows=1).to_polars()
            if df.height == 0:
                return []
            row_vals = df.row(0)
            return [str(v) if v is not None else "" for v in row_vals]
        except Exception:
            pass
    return _read_xlsx_headers_openpyxl(file_path)

def _read_first_data_row_all_cols_openpyxl(file_path: Path) -> dict[str, str]:
    """Fallback: read all column values from row 2 of the target sheet using openpyxl."""
    result: dict[str, str] = {}
    wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
    try:
        ws = wb[TARGET_SHEET_NAME] if TARGET_SHEET_NAME in wb.sheetnames else wb.active
        if ws is None:
            return result
        rows_iter = ws.iter_rows(min_row=1, max_row=2, values_only=True)
        header_row = next(rows_iter, None)
        data_row = next(rows_iter, None)
        if not header_row or not data_row:
            return result
        for idx, h in enumerate(header_row):
            if h is None:
                continue
            col_name = str(h)
            if not col_name:
                continue
            val = data_row[idx] if idx < len(data_row) else None
            result[col_name] = _normalize_scalar(val).strip()
    except Exception:
        pass
    finally:
        wb.close()
    return result

def _read_first_data_row_all_cols(file_path: Path) -> dict[str, str]:
    """Read all column values from the first data row (row 2) using fastexcel with openpyxl fallback."""
    if fastexcel is not None:
        try:
            reader = fastexcel.read_excel(file_path)
            if TARGET_SHEET_NAME not in reader.sheet_names:
                return _read_first_data_row_all_cols_openpyxl(file_path)
            df = reader.load_sheet(TARGET_SHEET_NAME, header_row=0, n_rows=1).to_polars()
            if df.height == 0:
                return {}
            df_str = _normalize_polars_df_to_utf8(df)
            row_dict = df_str.row(0, named=True)
            return {str(k): str(v).strip() for k, v in row_dict.items()}
        except Exception:
            pass
    return _read_first_data_row_all_cols_openpyxl(file_path)

def extract_all_first_data_rows(
    data_files: list[Path],
    progress_callback: Callable[[int, int, str], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> tuple[dict[str, dict[str, str]], float]:
    """Parallel-read row 2 (all columns) for each file and return a cache keyed by filename."""
    start_t = time.perf_counter()
    total = len(data_files)
    cache: dict[str, dict[str, str]] = {}
    if total == 0:
        return cache, 0.0

    max_workers = min(8, max(2, os.cpu_count() or 4), total)
    completed = 0

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        future_to_file: dict[Future[dict[str, str]], Path] = {
            executor.submit(_read_first_data_row_all_cols, f): f for f in data_files
        }
        pending = set(future_to_file.keys())

        while pending:
            if cancel_event is not None and cancel_event.is_set():
                for fut in pending:
                    fut.cancel()
                raise OperationCancelledError("Preview scan cancelled by user.")

            done, pending = wait(pending, timeout=0.1, return_when=FIRST_COMPLETED)
            for fut in done:
                f = future_to_file[fut]
                cache[f.name] = fut.result()
                completed += 1
                if progress_callback:
                    progress_callback(completed, total, f"Scanned ({completed}/{total}): {f.name}")

    elapsed = time.perf_counter() - start_t
    return cache, elapsed

def build_preview_rows_from_cache(
    data_files: list[Path],
    preview_columns: list[str],
    row2_cache: dict[str, dict[str, str]],
) -> list[dict[str, str]]:
    """Construct preview table rows from cached row-2 dicts without disk I/O."""
    rows: list[dict[str, str]] = []
    for f in data_files:
        cached = row2_cache.get(f.name, {})
        stripped_lookup = {k.strip(): v for k, v in cached.items()}
        row: dict[str, str] = {"Source.Name": f.name}
        for col in preview_columns:
            val = cached.get(col)
            if val is None:
                val = stripped_lookup.get(col.strip(), "")
            row[col] = val
        rows.append(row)
    return rows

def extract_file_preview_rows(
    data_files: list[Path],
    preview_columns: list[str],
    progress_callback: Callable[[int, int, str], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> tuple[list[dict[str, str]], float]:
    """Read and build preview rows for .xlsx files (compat wrapper over parallel cache)."""
    cache, elapsed = extract_all_first_data_rows(
        data_files, progress_callback=progress_callback, cancel_event=cancel_event
    )
    rows = build_preview_rows_from_cache(data_files, preview_columns, cache)
    return rows, elapsed

def _align_df_to_headers(
    df: pl.DataFrame, base_headers: list[str], file_name: str
) -> tuple[pl.DataFrame, list[str]]:
    """Align a normalized Utf8 DataFrame to base_headers by column name."""
    warnings: list[str] = []
    if df.height > 0:
        non_empty_mask = pl.any_horizontal([pl.col(c) != "" for c in df.columns])
        df = df.filter(non_empty_mask)

    existing_cols = list(df.columns)
    exact_set = set(existing_cols)
    stripped_map: dict[str, str] = {}
    for c in existing_cols:
        s = c.strip()
        if s not in stripped_map:
            stripped_map[s] = c

    select_exprs: list[pl.Expr] = []
    used_source_cols: set[str] = set()
    missing_cols: list[str] = []

    for target_col in base_headers:
        if target_col in exact_set and target_col not in used_source_cols:
            select_exprs.append(pl.col(target_col))
            used_source_cols.add(target_col)
        else:
            src_col = stripped_map.get(target_col.strip())
            if src_col is not None and src_col not in used_source_cols:
                select_exprs.append(pl.col(src_col).alias(target_col))
                used_source_cols.add(src_col)
            else:
                select_exprs.append(pl.lit(None, dtype=pl.Utf8).alias(target_col))
                missing_cols.append(target_col)

    extra_cols = [c for c in existing_cols if c not in used_source_cols]
    if missing_cols:
        warnings.append(f"{file_name}: missing {len(missing_cols)} column(s) ({', '.join(missing_cols[:3])}{'...' if len(missing_cols) > 3 else ''})")
    if extra_cols:
        warnings.append(f"{file_name}: ignored {len(extra_cols)} extra column(s) ({', '.join(extra_cols[:3])}{'...' if len(extra_cols) > 3 else ''})")

    aligned = df.select(select_exprs) if select_exprs else pl.DataFrame()
    return aligned, warnings

def _read_xlsx_aligned_df_openpyxl(
    file_path: Path, base_headers: list[str]
) -> tuple[pl.DataFrame, list[str]]:
    """Fallback: read all data rows from the target sheet with openpyxl and align by header name."""
    wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
    try:
        ws = wb[TARGET_SHEET_NAME] if TARGET_SHEET_NAME in wb.sheetnames else wb.active
        if ws is None:
            empty_schema = {h: pl.Utf8 for h in base_headers}
            return pl.DataFrame(schema=empty_schema), []

        rows_iter = ws.iter_rows(min_row=1, values_only=True)
        raw_headers = next(rows_iter, None)
        if not raw_headers:
            empty_schema = {h: pl.Utf8 for h in base_headers}
            return pl.DataFrame(schema=empty_schema), []

        file_headers = [str(h) if h is not None else "" for h in raw_headers]
        col_count = len(file_headers)
        records: list[list[str]] = []

        for raw_row in rows_iter:
            if raw_row is None:
                continue
            vals = [_normalize_scalar(v) for v in raw_row]
            if all(cell == "" for cell in vals):
                continue
            if len(vals) < col_count:
                vals.extend([""] * (col_count - len(vals)))
            elif len(vals) > col_count:
                vals = vals[:col_count]
            records.append(vals)

        if not records:
            empty_schema = {h: pl.Utf8 for h in base_headers}
            return pl.DataFrame(schema=empty_schema), []

        dedup_headers: list[str] = []
        seen: dict[str, int] = {}
        for h in file_headers:
            if h not in seen:
                seen[h] = 0
                dedup_headers.append(h)
            else:
                seen[h] += 1
                dedup_headers.append(f"{h}_dup_{seen[h]}")

        df = pl.DataFrame(records, schema={h: pl.Utf8 for h in dedup_headers}, orient="row")
        return _align_df_to_headers(df, base_headers, file_path.name)
    finally:
        wb.close()

def _read_xlsx_aligned_df(
    file_path: Path, base_headers: list[str]
) -> tuple[pl.DataFrame, list[str]]:
    """Read the target sheet of an .xlsx file into a normalized Utf8 Polars DataFrame aligned to base_headers."""
    if fastexcel is not None:
        try:
            reader = fastexcel.read_excel(file_path)
            if TARGET_SHEET_NAME not in reader.sheet_names:
                return _read_xlsx_aligned_df_openpyxl(file_path, base_headers)
            df = reader.load_sheet(TARGET_SHEET_NAME, header_row=0).to_polars()
            df_utf8 = _normalize_polars_df_to_utf8(df)
            return _align_df_to_headers(df_utf8, base_headers, file_path.name)
        except Exception as e:
            print(f"[DEBUG] fastexcel failed for {file_path.name}: {type(e).__name__}: {e}")
    return _read_xlsx_aligned_df_openpyxl(file_path, base_headers)

def merge_and_export_csv(
    data_files: list[Path],
    tag_cols: list[str],
    mapping_rows: list[dict[str, str]],
    output_path: Path,
    progress_callback: Callable[[int, int, str], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> tuple[int, float, list[str]]:
    """
    Parallel-read selected .xlsx files, align columns by header name, append Step 2 tag columns
    on the right, and stream-write a UTF-8-SIG .csv in deterministic file order.
    Deletes incomplete output_path on cancellation or error.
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

    tag_lookup: dict[str, dict[str, str]] = {}
    for r in mapping_rows:
        src_name = (r.get("Source.Name") or "").strip()
        if not src_name:
            continue
        tag_lookup[src_name] = {tag: str(r.get(tag, "") or "") for tag in tag_cols}

    clean_tag_cols = [t if t not in base_headers else f"{t}_tag" for t in tag_cols]
    orig_to_clean = dict(zip(tag_cols, clean_tag_cols))

    total_rows = 0
    all_warnings: list[str] = []
    wrote_header = False
    max_workers = min(4, max(2, os.cpu_count() or 2), total_files)
    prefetch_limit = max_workers * 2

    aborted = False
    try:
        with open(output_path, "wb") as csv_file, ThreadPoolExecutor(max_workers=max_workers) as executor:
            csv_file.write(b"\xef\xbb\xbf")

            next_submit = 0
            futures: dict[int, Future[tuple[pl.DataFrame, list[str]]]] = {}

            while next_submit < total_files and len(futures) < prefetch_limit:
                futures[next_submit] = executor.submit(
                    _read_xlsx_aligned_df, data_files[next_submit], base_headers
                )
                next_submit += 1

            for idx in range(total_files):
                if cancel_event is not None and cancel_event.is_set():
                    for fut in futures.values():
                        fut.cancel()
                    raise OperationCancelledError("Merge cancelled by user.")

                f = data_files[idx]
                fut = futures.pop(idx)

                while not fut.done():
                    if cancel_event is not None and cancel_event.is_set():
                        for rem in futures.values():
                            rem.cancel()
                        fut.cancel()
                        raise OperationCancelledError("Merge cancelled by user.")
                    time.sleep(0.05)

                file_df, file_warnings = fut.result()
                all_warnings.extend(file_warnings)

                while next_submit < total_files and len(futures) < prefetch_limit:
                    futures[next_submit] = executor.submit(
                        _read_xlsx_aligned_df, data_files[next_submit], base_headers
                    )
                    next_submit += 1

                file_tags = tag_lookup.get(f.name, {t: "" for t in tag_cols})
                if clean_tag_cols:
                    tag_exprs = [
                        pl.lit(file_tags.get(orig_tag, ""), dtype=pl.Utf8).alias(clean_tag)
                        for orig_tag, clean_tag in orig_to_clean.items()
                    ]
                    file_df = file_df.with_columns(tag_exprs)

                if file_df.height > 0 or not wrote_header:
                    file_df.write_csv(csv_file, include_header=not wrote_header)
                    wrote_header = True
                    total_rows += file_df.height

                if progress_callback:
                    progress_callback(
                        idx + 1,
                        total_files,
                        f"Merged ({idx + 1}/{total_files}): {f.name} ({total_rows:,} rows)",
                    )

        elapsed = time.perf_counter() - start_t
        return total_rows, elapsed, all_warnings
    except Exception:
        aborted = True
        raise
    finally:
        if aborted:
            output_path.unlink(missing_ok=True)
