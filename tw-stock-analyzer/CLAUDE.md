# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 啟動與執行

```powershell
# 啟動網站（預設 http://127.0.0.1:8000）
python server.py

# 指定埠號
python server.py 8765

# 快速測試單一股票分析（不起 HTTP server）
python -c "import stock_analyzer; import json; a = stock_analyzer.analyze('2208'); print(a['summary']['rating'])"

# 測試資料抓取
python -c "import twse_client as t; print(t.find_company('2208'))"
```

沒有測試框架或 lint 設定；功能測試直接用上面的 Python 一行指令或 API 呼叫。

## 架構概覽

**資料流**：`twse_client` → `stock_analyzer` → `html_report` → 存檔到 `analysis_result/`

| 模組 | 職責 |
|------|------|
| `twse_client.py` | 抓 TWSE 公開 API（公司清單、日K、估值、法人）；含 SSL context 建立、記憶體快取、重試 |
| `indicators.py` | 純 Python 計算 MA/KD/MACD/RSI，不依賴 numpy 等套件 |
| `stock_analyzer.py` | 串接上兩者，做規則化評等，組出 analysis dict |
| `html_report.py` | analysis dict → 獨立 HTML 字串（含 Chart.js JSON 內嵌） |
| `server.py` | `ThreadingHTTPServer`；路由：`GET /`、`POST /api/analyze`、`GET /api/history`、`GET /api/file` |
| `web/index.html` | 前端單頁，fetch API 呼叫後端，iframe 顯示報告 |

**analysis dict 結構**（`stock_analyzer.analyze()` 的回傳值，也是各模組的介面契約）：
```
meta / summary / glossary / price_series / fundamental / technical / chips / macro / risks
```
`price_series` 含 dates/close/volume/ma5/ma20/ma60 序列，直接序列化進 HTML 供 Chart.js 使用。

## 關鍵限制與已知雷

**1. TWSE TLS（Python 3.13+）**
`VERIFY_X509_STRICT` 會拒絕 TWSE 憑證鏈（Missing Subject Key Identifier）。`twse_client._build_ssl_context()` 以 `ctx.verify_flags &= ~ssl.VERIFY_X509_STRICT` 修復，同時保留 `CERT_REQUIRED` + `check_hostname`。改動 SSL context 時不可移除此行，也**不可改用 `CERT_NONE` 或 `check_hostname=False`**（權限分類器會攔截）。

**2. 三大法人資料端點**
用 `www.twse.com.tw/rwd/zh/fund/T86?date=YYYYMMDD&selectType=ALL&response=json`（fields/data 結構，中文欄名）。`openapi.twse.com.tw/v1/fund/T86` 偶回非 JSON，已棄用。

**3. 日期格式**
TWSE 日K 日期為民國年（如 `115/05/30`），`twse_client._roc_to_iso()` 負責 +1911 轉西元。

**4. HTML 模板**
`html_report._TEMPLATE` 用 Python `str.format()`，CSS/JS 內所有大括號必須寫成 `{{` / `}}`，否則 KeyError。

**5. 路徑安全**
`server.read_history_file()` 只比對既有資料夾名稱（`_resolve_folder`），檔名須符合 `\d{4}_\d{2}_\d{2}\.html`。擴充時不可繞過這兩層檢查。

**6. 報告覆蓋邏輯**
同公司同日的報告檔名固定為 `yyyy_mm_dd.html`，後寫覆蓋（以最後一次為主）。這是刻意設計，不是 bug。

## 資料來源

| 用途 | URL |
|------|-----|
| 代號驗證 / 公司全名 | `openapi.twse.com.tw/v1/opendata/t187ap03_L` |
| 日K（近 7 個月，逐月） | `www.twse.com.tw/exchangeReport/STOCK_DAY?response=json&date=YYYYMMDD&stockNo=代號` |
| 本益比 / PB / 殖利率 | `openapi.twse.com.tw/v1/exchangeReport/BWIBBU_ALL` |
| 三大法人 | `www.twse.com.tw/rwd/zh/fund/T86?date=YYYYMMDD&selectType=ALL&response=json` |

僅支援上市（TWSE）股票；上櫃（OTC）會被 `find_company()` 回傳 `None` 而中斷。
