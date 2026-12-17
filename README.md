# SDI Query

一個基於 Python Tkinter 的桌面應用程式，用於批次掃描資料夾中的 `.xlsx` 檔案、預覽指定欄位、為每個檔案編輯自訂標籤（Tag），並將勾選的檔案合併匯出為單一 UTF-8-SIG `.csv` 檔案。

## 主要功能

1. **資料來源與預覽欄位設定（Step 1）**
   - 選擇包含 `.xlsx` 檔案的資料夾（自動忽略 `~$` 暫存檔）。
   - 讀取第一個 `.xlsx` 檔案的第一列作為可用欄位清單。
   - 自訂要從每個檔案第一筆資料列預覽的欄位（預設為 `DateTime`、`WaferId`），可動態新增或移除預覽欄位。

2. **檔案清單與標籤編輯器（Step 2）**
   - 支援個別勾選或全選/全不選要合併的檔案。
   - 支援點擊欄位標題進行排序（數值優先排序，其餘不分大小寫文字排序）。
   - 內建可編輯表格，可動態新增/移除標籤欄位（預設為 `Stage`、`Condition`）。
   - 支援匯出與匯入 JSON 格式的標籤範本（Template），方便重複套用欄位設定與標籤對應。

3. **合併與匯出（Step 3）**
   - 使用 `openpyxl` 讀取各檔案資料列，並透過 `polars` 合併為單一資料表。
   - 僅保留一份表頭列，並將標籤欄位附加於右側（依 `Source.Name` 對應）。
   - 匯出為帶有 BOM 的 UTF-8（`UTF-8-SIG`）`.csv` 檔案，確保 Excel 開啟不亂碼。
   - 底部狀態列即時顯示處理進度與耗時。

## 專案結構

```text
SDI_query/
├── main.py              # 程式進入點（含 Windows 高 DPI 支援）
├── ui_app.py            # 主視窗介面與操作流程控制（SDIQueryApp）
├── ui_table.py          # 可排序、勾選、行內編輯的表格元件（EditableTagTable）
├── models.py            # 工作階段狀態管理與 JSON 範本讀寫（TaggingState）
├── data_engine.py       # .xlsx 掃描、預覽擷取與 Polars CSV 合併匯出
├── build_sdi_query.bat  # Windows PyInstaller (--onedir) 打包腳本
└── requirements.txt     # Python 相依套件清單
```

## 環境需求與安裝

- Python 3.10+（使用 `list[str]`、`str | None` 等型別語法）
- 相依套件（見 [requirements.txt](requirements.txt)）：
  - `polars>=1.0.0`
  - `openpyxl>=3.1.0`
  - `pyinstaller>=6.0.0`（僅打包執行檔時需要）

建立虛擬環境並安裝套件：

```bash
python -m venv .venv
source .venv/bin/activate        # macOS / Linux
# .venv\Scripts\activate         # Windows

pip install -r requirements.txt
```

## 執行方式

```bash
python main.py
```

## Windows 打包執行檔

在 Windows 環境下可直接執行 [build_sdi_query.bat](build_sdi_query.bat)，腳本會使用 PyInstaller 以 `--onedir --windowed` 模式打包：

```bat
build_sdi_query.bat
```

打包完成後，執行檔會輸出至 `dist\SDI_Query\SDI_Query.exe`。
