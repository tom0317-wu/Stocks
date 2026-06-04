# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 啟動與執行

```powershell
# 啟動網站（預設 http://127.0.0.1:8000）
python server.py

# 指定埠號
python server.py 8765

# 快速測試單一股票分析（不起 HTTP server）
python -c "import stock_analyzer; a = stock_analyzer.analyze('2330'); print(a['summary']['rating'])"

# 測試上市股票資料抓取
python -c "import twse_client as t; print(t.find_company('2330'))"

# 測試上櫃股票
python -c "import twse_client as t; print(t.find_company('6415'))"

# 測試財報數據
python -c "import twse_client as t; print(t.get_financial_data('2330'))"

# 測試新聞抓取
python -c "import twse_client as t; print(t.get_news('2330', '台積電'))"
```

沒有測試框架或 lint 設定；功能測試直接用上面的 Python 一行指令或 API 呼叫。

## 架構概覽

**資料流**：`twse_client` → `stock_analyzer` → `html_report` → 存檔到 `analysis_result/`

| 模組 | 職責 |
|------|------|
| `twse_client.py` | 抓 TWSE/TPEX 公開 API（公司清單、日K、估值、法人）、Google News RSS；含 SSL context 建立、記憶體快取、重試 |
| `indicators.py` | 純 Python 計算 MA/KD/MACD/RSI，不依賴 numpy 等套件 |
| `stock_analyzer.py` | 串接上兩者，做規則化評等，組出 analysis dict |
| `html_report.py` | analysis dict → 獨立 HTML 字串（含 Chart.js JSON 內嵌） |
| `server.py` | `ThreadingHTTPServer`；路由：`GET /`、`POST /api/analyze`、`GET /api/history`、`GET /api/file` |
| `web/index.html` | 前端單頁，fetch API 呼叫後端，iframe 顯示報告 |

**analysis dict 結構**（`stock_analyzer.analyze()` 的回傳值，也是各模組的介面契約）：
```
meta / summary / glossary / price_series / fundamental / technical / chips / macro / news / risks
```
- `meta` 新增 `market`（`"twse"` | `"otc"`）與 `market_label` 欄位
- `summary` 新增 `rating_desc`（針對投資新手的評等白話說明）
- `fundamental.metrics` 含 EPS（t187ap14_L）、毛利率（t187ap17_L）；ROE/ROA 原端點下架，顯示「資料未取得」
- `fundamental.industry` 為產業質化分析字串
- `news` 為 `[{title, link, date}]` 清單（最多 6 筆）
- `price_series` 含 dates/close/volume/ma5/ma20/ma60 序列，直接序列化進 HTML 供 Chart.js 使用

## 關鍵限制與已知雷

**1. TWSE TLS（Python 3.13+）**
`VERIFY_X509_STRICT` 會拒絕 TWSE/TPEX 憑證鏈（Missing Subject Key Identifier）。`twse_client._build_ssl_context()` 以 `ctx.verify_flags &= ~ssl.VERIFY_X509_STRICT` 修復，同時保留 `CERT_REQUIRED` + `check_hostname`。改動 SSL context 時不可移除此行，也**不可改用 `CERT_NONE` 或 `check_hostname=False`**。

**2. 三大法人資料端點**
- 上市：`www.twse.com.tw/rwd/zh/fund/T86?date=YYYYMMDD&selectType=ALL&response=json`（fields/data 結構，中文欄名）。
- 上櫃：`3itrade_fund.php` 端點**已於 2026 年由 TPEX 移除**（回傳 404 HTML）。`_get_otc_institutional()` 直接回傳 `{}`，籌碼面顯示「資料未取得」，不做無效請求。

**注意：`openapi.twse.com.tw/v1/opendata/t187ap04_L` 回傳的是上市公司重大訊息公告，不是上櫃公司名單，不可用於 OTC 代號驗證。**

**3. 日期格式**
- TWSE 日K 日期為民國年（如 `115/05/30`），`twse_client._roc_to_iso()` 負責 +1911 轉西元。
- TPEX 日K URL 的月份參數格式：`115/06`（民國年/月）。

**4. TPEX 上櫃日K — Yahoo Finance（st43_print.php 已失效）**
`st43_print.php` 回傳「參數輸入錯誤」或 data=[]，已廢棄。`_get_otc_price_history()` 改用 Yahoo Finance v8 chart API：
`https://query1.finance.yahoo.com/v8/finance/chart/{CODE}.TWO?interval=1d&range=7mo`
上櫃股票 Yahoo 代號格式為 `代號.TWO`（如 `6488.TWO`）。回傳 Unix timestamp + OHLCV 陣列，`utcfromtimestamp()` 轉 `yyyy-mm-dd`。

**5. EPS / 毛利率端點替換（2026 年）**
- `openapi.twse.com.tw/v1/opendata/t187ap06_L`（原 EPS/ROE/ROA）：**已下架**（回傳 404 HTML 頁）。
- `mops.twse.com.tw/mops/web/ajax_t163sb10`（原毛利率）：**被安全政策封鎖**（回傳「FOR SECURITY REASONS」頁）。
- **現行替代**：EPS 改用 `t187ap14_L`（欄位「基本每股盈餘(元)」），毛利率改用 `t187ap17_L`（欄位「毛利率(%)(營業毛利)/(營業收入)」）。
- 年度欄位為民國年（如「115」），需 +1911 轉西元。
- ROE / ROA 目前無可用的替代 TWSE openapi 端點，顯示「資料未取得」。
- `t187ap14_O` / `t187ap17_O`（上櫃同類端點）**已下架**，上櫃股票財務數據全部顯示「資料未取得」。

**6. 新聞（Google News RSS）**
`news.google.com/rss/search?q=...&hl=zh-TW&gl=TW&ceid=TW:zh-Hant`，用 Python 內建 `xml.etree.ElementTree` 解析。若 Google RSS 失敗，fallback 到 MOPS 公司 RSS。**新聞 URL 在傳入 `_TEMPLATE.format()` 之前需替換 `{`/`}` 為 `{{`/`}}`**（見 `_make_news_html()`），否則 KeyError。

**7. HTML 模板**
`html_report._TEMPLATE` 用 Python `str.format()`，CSS/JS 內所有大括號必須寫成 `{{` / `}}`，否則 KeyError。新增 `{market_label}` 與 `{news}` 佔位符。

**8. 路徑安全**
`server.read_history_file()` 只比對既有資料夾名稱（`_resolve_folder`），檔名須符合 `\d{4}_\d{2}_\d{2}\.html`。擴充時不可繞過這兩層檢查。

**9. `_CACHE` TTL（重要）**
`_CACHE` 採 1 小時 TTL（`_CACHE_TTL = 3600`）。若沒有 TTL，伺服器啟動時抓到「查詢無此資料」（市場未開盤或月份未到）的空回應會被永久快取，導致日後顯示數月前的舊股價。勿移除 TTL 機制，也勿改成永久快取。

**10. 報告覆蓋邏輯**
同公司同日的報告檔名固定為 `yyyy_mm_dd.html`，後寫覆蓋（以最後一次為主）。這是刻意設計，不是 bug。

## 資料來源

| 用途 | URL / 備註 |
|------|------------|
| 上市公司代號驗證 | `openapi.twse.com.tw/v1/opendata/t187ap03_L` |
| 上櫃公司代號驗證 | `www.tpex.org.tw/openapi/v1/tpex_mainboard_peratio_analysis`（欄位：SecuritiesCompanyCode / CompanyName，英文名，無產業別）|
| 上市日K（逐月） | `www.twse.com.tw/exchangeReport/STOCK_DAY?response=json&date=YYYYMMDD&stockNo=代號` |
| 上櫃日K（逐月） | `www.tpex.org.tw/web/stock/aftertrading/daily_trading_info/st43_print.php?...` |
| 上市本益比/PB/殖利率 | `openapi.twse.com.tw/v1/exchangeReport/BWIBBU_ALL` |
| 上櫃本益比/PB/殖利率 | `www.tpex.org.tw/openapi/v1/tpex_mainboard_peratio_analysis` |
| 上市三大法人 | `www.twse.com.tw/rwd/zh/fund/T86?date=YYYYMMDD&selectType=ALL&response=json` |
| 上櫃三大法人 | `www.tpex.org.tw/web/fund/three_institutional/3itrade_fund.php?...` |
| EPS（上市） | `openapi.twse.com.tw/v1/opendata/t187ap14_L`（欄位：基本每股盈餘(元)，年度為民國年需 +1911） |
| 毛利率（上市） | `openapi.twse.com.tw/v1/opendata/t187ap17_L`（欄位：毛利率(%)(營業毛利)/(營業收入)） |
| EPS / 毛利率（上櫃） | 無可用端點（t187ap14_O / t187ap17_O 已下架） |
| ROE / ROA | 無可用端點（t187ap06_L 已下架，目前顯示「資料未取得」） |
| 央行利率 | `www.cbc.gov.tw/tw/cp-525-208-87EAB-1.html`，HTML 解析重貼現率 |
| 新聞 | Google News RSS / MOPS 公司 RSS（fallback） |

支援上市（TWSE）與上櫃（TPEX）；興櫃及未上市不支援。
