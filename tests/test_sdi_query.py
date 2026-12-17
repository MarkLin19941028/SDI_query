import datetime as dt
import tempfile
import threading
import tkinter as tk
import unittest
from pathlib import Path
from unittest import mock

import openpyxl

import data_engine
from data_engine import OperationCancelledError
from models import TaggingState
from ui_table import EditableTagTable


def _make_xlsx(path: Path, headers: list[str], rows: list[list[object]]) -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(headers)
    for r in rows:
        ws.append(r)
    wb.save(path)
    wb.close()


class TestSDIQueryEngineAndModels(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_cell_fidelity_and_utf8_bom_chinese(self):
        f1 = self.tmp_dir / "a.xlsx"
        _make_xlsx(
            f1,
            ["WaferId", "IntCol", "FloatCol", "DateTime", "Note"],
            [
                ["00123", 42, 3.14, dt.datetime(2026, 12, 18, 9, 30, 0), "測試中文"],
                [None, None, None, None, None],  # empty row should be skipped
                ["00456", 0, 2.5, dt.datetime(2026, 12, 18, 14, 5, 30), "良率"],
            ],
        )

        out_csv = self.tmp_dir / "out.csv"
        mapping = [{"Source.Name": "a.xlsx", "Stage": "S1", "Condition": "C1"}]
        total_rows, _, warnings = data_engine.merge_and_export_csv(
            [f1], ["Stage", "Condition"], mapping, out_csv
        )

        self.assertEqual(total_rows, 2)
        self.assertEqual(warnings, [])

        raw_bytes = out_csv.read_bytes()
        self.assertTrue(raw_bytes.startswith(b"\xef\xbb\xbf"))

        text = raw_bytes.decode("utf-8-sig")
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        self.assertEqual(lines[0], "WaferId,IntCol,FloatCol,DateTime,Note,Stage,Condition")
        self.assertEqual(lines[1], "00123,42,3.14,2026-12-18 09:30:00,測試中文,S1,C1")
        self.assertEqual(lines[2], "00456,0,2.5,2026-12-18 14:05:30,良率,S1,C1")

    def test_header_name_alignment_and_colliding_tag(self):
        f1 = self.tmp_dir / "01.xlsx"
        f2 = self.tmp_dir / "02.xlsx"
        _make_xlsx(f1, ["DateTime", "WaferId", "Value"], [["2026-01-01", "W1", 10]])
        # Reordered, missing DateTime, extra ExtraCol
        _make_xlsx(f2, ["Value", "ExtraCol", "WaferId"], [[20, "ignored", "W2"]])

        out_csv = self.tmp_dir / "aligned.csv"
        mapping = [
            {"Source.Name": "01.xlsx", "Value": "TagA"},
            {"Source.Name": "02.xlsx", "Value": "TagB"},
        ]
        total_rows, _, warnings = data_engine.merge_and_export_csv(
            [f1, f2], ["Value"], mapping, out_csv
        )

        self.assertEqual(total_rows, 2)
        self.assertTrue(any("missing 1 column" in w for w in warnings))
        self.assertTrue(any("ignored 1 extra column" in w for w in warnings))

        lines = out_csv.read_text(encoding="utf-8-sig").splitlines()
        self.assertEqual(lines[0], "DateTime,WaferId,Value,Value_tag")
        self.assertEqual(lines[1], "2026-01-01,W1,10,TagA")
        self.assertEqual(lines[2], ",W2,20,TagB")

    def test_parallel_preview_cache_and_instant_rebuild(self):
        f1 = self.tmp_dir / "f1.xlsx"
        f2 = self.tmp_dir / "f2.xlsx"
        _make_xlsx(f1, ["DateTime", "WaferId", "Lot"], [["2026-01-01", "001", "LotA"]])
        _make_xlsx(f2, ["DateTime", "WaferId", "Lot"], [["2026-01-02", "002", "LotB"]])

        files, headers = data_engine.scan_data_folder(self.tmp_dir)
        self.assertEqual(headers, ["DateTime", "WaferId", "Lot"])

        cache, _ = data_engine.extract_all_first_data_rows(files)
        state = TaggingState()
        state.data_files = files
        state.available_columns = headers
        state.set_first_row_cache(cache)
        self.assertTrue(state.rebuild_preview_rows_from_cache())
        self.assertEqual(state.rows_data[0]["WaferId"], "001")
        self.assertEqual(state.rows_data[1]["WaferId"], "002")

        # Add preview column and rebuild without disk I/O
        state.add_preview_column("Lot")
        self.assertTrue(state.rebuild_preview_rows_from_cache())
        self.assertEqual(state.rows_data[0]["Lot"], "LotA")
        self.assertEqual(state.rows_data[1]["Lot"], "LotB")

    def test_cancellation_deletes_partial_csv(self):
        f1 = self.tmp_dir / "f1.xlsx"
        f2 = self.tmp_dir / "f2.xlsx"
        _make_xlsx(f1, ["A"], [[1]])
        _make_xlsx(f2, ["A"], [[2]])

        out_csv = self.tmp_dir / "cancelled.csv"
        cancel_ev = threading.Event()
        cancel_ev.set()

        with self.assertRaises(OperationCancelledError):
            data_engine.merge_and_export_csv(
                [f1, f2], [], [], out_csv, cancel_event=cancel_ev
            )
        self.assertFalse(out_csv.exists())

    def test_openpyxl_fallback_when_fastexcel_fails(self):
        f1 = self.tmp_dir / "fallback.xlsx"
        _make_xlsx(f1, ["WaferId", "Val"], [["007", 99]])
        out_csv = self.tmp_dir / "fallback.csv"

        with mock.patch.object(data_engine, "fastexcel", None):
            cache, _ = data_engine.extract_all_first_data_rows([f1])
            self.assertEqual(cache["fallback.xlsx"]["WaferId"], "007")
            self.assertEqual(cache["fallback.xlsx"]["Val"], "99")

            total_rows, _, _ = data_engine.merge_and_export_csv(
                [f1], ["Stage"], [{"Source.Name": "fallback.xlsx", "Stage": "S2"}], out_csv
            )
            self.assertEqual(total_rows, 1)
            lines = out_csv.read_text(encoding="utf-8-sig").splitlines()
            self.assertEqual(lines[1], "007,99,S2")

    def test_template_round_trip_and_batch_set_tag(self):
        state = TaggingState()
        state.rows_data = [
            {"Source.Name": "a.xlsx", "DateTime": "t1", "WaferId": "w1", "Stage": "", "Condition": ""},
            {"Source.Name": "b.xlsx", "DateTime": "t2", "WaferId": "w2", "Stage": "", "Condition": ""},
        ]
        state.selected_files = {"a.xlsx"}

        updated = state.batch_set_tag(["a.xlsx", "b.xlsx"], "Stage", "Post")
        self.assertEqual(updated, 2)
        self.assertEqual(state.rows_data[0]["Stage"], "Post")
        self.assertEqual(state.rows_data[1]["Stage"], "Post")

        tpl = self.tmp_dir / "tpl.json"
        state.save_to_template(tpl)

        state2 = TaggingState()
        warnings, should_refetch = state2.load_from_template(tpl)
        self.assertEqual(warnings, [])
        self.assertFalse(should_refetch)
        self.assertEqual(state2.rows_data[0]["Stage"], "Post")
        self.assertEqual(state2.selected_files, {"a.xlsx"})

    def test_single_value_broadcast_paste_and_block_paste(self):
        root = tk.Tk()
        try:
            state = TaggingState()
            state.rows_data = [
                {"Source.Name": "f1.xlsx", "DateTime": "", "WaferId": "", "Stage": "", "Condition": ""},
                {"Source.Name": "f2.xlsx", "DateTime": "", "WaferId": "", "Stage": "", "Condition": ""},
                {"Source.Name": "f3.xlsx", "DateTime": "", "WaferId": "", "Stage": "", "Condition": ""},
            ]
            table = EditableTagTable(root, state)
            table.refresh()

            # 1) Single value copied -> Shift+Click multi-row selection -> Ctrl+V broadcasts
            table.active_cell = (2, "Condition")
            table.tree.selection_set(("0", "1", "2"))
            with mock.patch.object(table, "clipboard_get", return_value="HighTemp"):
                res = table._on_tree_paste(mock.Mock())
            self.assertEqual(res, "break")
            self.assertEqual([r["Condition"] for r in state.rows_data], ["HighTemp", "HighTemp", "HighTemp"])

            # 2) Multi-row block copied -> still pastes row-by-row downward from active_cell
            table.active_cell = (0, "Stage")
            table.tree.selection_set(("0", "1", "2"))
            with mock.patch.object(table, "clipboard_get", return_value="S1\nS2"):
                res = table._on_tree_paste(mock.Mock())
            self.assertEqual(res, "break")
            self.assertEqual([r["Stage"] for r in state.rows_data], ["S1", "S2", ""])
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
