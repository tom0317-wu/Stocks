# 台股趨勢分析工具 Taiwan Stock Analyzer

> **免責聲明**：本工具為公開資料的自動化整理，**不構成任何投資建議**。所有評等與分析結果僅供個人參考。

輸入台灣上市或上櫃股票代號，系統自動從台灣證券交易所（TWSE）、櫃買中心（TPEX）與公開資訊觀測站（MOPS）抓取真實資料，計算技術指標，並產生含互動圖表的 HTML 投資評估報告。

---

## 功能

### 1. 分析股票趨勢（上市 + 上櫃）
- 輸入任何台灣**上市（TWSE）或上櫃（TPEX）**股票代號（4~6 位數字）
- 查無代號時顯示錯誤訊息並中斷分析，不會產生錯誤報告
- 自動從 TWSE / TPEX 抓取真實資料並計算：
  - **技術指標**：MA5/MA20/MA60、KD(9)、MACD(12,26,9)、RSI(14)
  - **估值**：本益比（PE）、股價淨值比（PB）、殖利率
  - **籌碼**：外資、投信、自營商最新交易日買賣超（張）
  - **財報**（串接 MOPS 公開資訊觀測站）：EPS、ROE、ROA、毛利率
  - **產業分析**：依產業別提供特性說明與注意事項
  - **近期新聞**：自動抓取 Google News RSS 最新相關新聞（最多 6 筆）

### 2. 歷史報告檢視
- 下拉選單列出所有已分析過的股票
- 選取後列出歷史報告（最新在前），點選即可在頁面內預覽

---

## 快速開始

### 環境需求
- Python 3.x（無需安裝第三方套件）
- 可連線至 TWSE / TPEX / MOPS / Google News 公開 API

```powershell
# 啟動伺服器（預設 http://127.0.0.1:8000）
python server.py

# 或指定埠號
python server.py 8765
```

開啟瀏覽器，前往 `http://127.0.0.1:8000`，輸入股票代號即可開始分析。

---

## 報告內容說明

每份 HTML 報告包含以下章節（白話文撰寫，新手友善）：

| 章節 | 內容 |
|------|------|
| 一、懶人包結論 | 投資評等（買進/觀望偏多/觀望/觀望偏空/賣出）、一句話總結、加碼與退場時機 |
| 二、名詞小辭典 | EPS、ROE、PE、PB、MA、KD、MACD、RSI、三大法人等名詞的白話解釋 |
| 三、股價走勢圖 | 收盤價 + MA5/MA20/MA60 互動折線圖（Chart.js） |
| 四、基本面 | PE/PB/殖利率（TWSE/TPEX 即時）+ EPS/ROE/ROA/毛利率（MOPS 季報）+ 產業分析 |
| 五、技術面 | MA 排列、量價配合、KD、MACD、RSI 數值與白話解讀 |
| 六、籌碼面 | 三大法人最新買賣超橫向柱狀圖 + 白話解讀 |
| 七、總體經濟 | 利率、通膨、景氣（提示使用者自行查詢） |
| 八、近期新聞 | Google News RSS 自動抓取最新相關新聞（最多 6 筆） |
| 九、風險與免責 | 投資風險說明及免責聲明 |

---

## 資料來源

| 資料類型 | 來源 | 狀態 |
|---------|------|------|
| 上市公司代號驗證 | TWSE OpenAPI `t187ap03_L` | ✅ 即時 |
| 上櫃公司代號驗證 | TWSE OpenAPI `t187ap04_L` | ✅ 即時 |
| 上市日K（近 7 個月） | TWSE `STOCK_DAY` | ✅ 即時 |
| 上櫃日K（近 7 個月） | Yahoo Finance `query1.finance.yahoo.com`（`.TWO` 後綴） | ✅ 即時 |
| 上市 PE/PB/殖利率 | TWSE `BWIBBU_ALL` | ✅ 即時 |
| 上櫃 PE/PB/殖利率 | TPEX `tpex_mainboard_peratio_analysis` | ✅ 即時 |
| 上市三大法人 | TWSE `rwd/zh/fund/T86` | ✅ 即時（最新交易日） |
| 上櫃三大法人 | TPEX `3itrade_fund.php`（**端點已移除**，顯示「資料未取得」）| ⚠️ 暫無法取得 |
| EPS / ROE / ROA | TWSE/TPEX OpenAPI `t187ap06_L/O` | ✅ 季報（出表後可取得） |
| 毛利率 | MOPS `ajax_t163sb10`（POST）| ✅ 季報（HTML 解析） |
| 近期新聞 | Google News RSS | ✅ 自動（失敗時顯示提示） |

---

## 規則化評等邏輯

評等由以下訊號加權計分（無 AI，全規則）：

| 訊號 | 偏多 | 偏空 |
|------|------|------|
| 均線趨勢（收盤 vs MA20/MA60） | 多頭（+2） | 空頭（-2） |
| KD | 低檔 <20（+1） | 高檔 >80（-1） |
| RSI | 低檔 <30（+1） | 高檔 >70（-1） |
| 三大法人合計 | 買超（+1） | 賣超（-1） |
| EPS | 正值（+1） | — |
| ROE | >12%（+1） | — |
| 毛利率 | >30%（+1） | — |

| 總分 | 評等 |
|------|------|
| ≥4 | 買進 |
| 2~3 | 觀望偏多 |
| 0~1 | 觀望 |
| -1~-2 | 觀望偏空 |
| ≤-3 | 賣出 |

---

## 專案結構

```
tw-stock-analyzer/
├── server.py           後端（Python 內建 http.server，零第三方相依）
├── twse_client.py      TWSE/TPEX 資料抓取 + MOPS POST + Google News RSS
├── indicators.py       技術指標計算：MA、KD、MACD、RSI（純 Python）
├── stock_analyzer.py   分析主流程、規則化評等邏輯（含財報 + 產業 + 新聞）
├── html_report.py      產出含 Chart.js 互動圖表的 HTML 報告（共 9 章）
├── web/
│   └── index.html      前端單頁（分析區 + 歷史檢視區）
├── analysis_result/    產出的 HTML 報告（依股票分資料夾）
├── CLAUDE.md           給 Claude Code 的開發指引
└── README.md           本文件
```

---

## TLS 相容性

Python 3.13+ 的 OpenSSL 3 預設啟用 `VERIFY_X509_STRICT`，會拒絕 TWSE/TPEX 伺服器憑證（缺少 Subject Key Identifier）。`twse_client.py` 以 `ctx.verify_flags &= ~ssl.VERIFY_X509_STRICT` 解決——**仍保留完整憑證鏈驗證與主機名驗證，非停用 TLS**。

---

## License

MIT License — 本專案程式碼自由使用，但請勿將報告結果作為投資依據。
