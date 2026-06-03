# -*- coding: utf-8 -*-
"""台灣證交所（TWSE）公開資料存取。

TLS 重點：這顆 Python（3.14 / OpenSSL 3）預設開啟 VERIFY_X509_STRICT（3.13+ 新增的
嚴格憑證副檔名檢查），會拒絕 TWSE 伺服器憑證鏈中缺少 Subject Key Identifier 的憑證，
導致 CERTIFICATE_VERIFY_FAILED（Missing Subject Key Identifier）。
解法：保留完整憑證鏈與主機名驗證（CERT_REQUIRED + check_hostname），只關閉這個過嚴的
旗標——等同回到 Python 3.12 以前的驗證寬鬆度，是常見且正當的相容性修法，並非停用 TLS 驗證。
另以 certifi（若已安裝）作為 CA bundle 來源，使信任庫更完整。
"""
import json
import time
import ssl
import urllib.request
import urllib.error


def _build_ssl_context():
    """建立會做完整 TLS 驗證、但相容 TWSE 憑證的 SSL context。"""
    try:
        import certifi
        ctx = ssl.create_default_context(cafile=certifi.where())
    except Exception:
        ctx = ssl.create_default_context()
    # 仍保留 CERT_REQUIRED 與 check_hostname；只移除 3.13+ 過嚴的副檔名檢查
    try:
        ctx.verify_flags &= ~ssl.VERIFY_X509_STRICT
    except Exception:
        pass
    return ctx


_SSL_CTX = _build_ssl_context()

_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) StockAnalyzer/1.0"
_TIMEOUT = 25

# 簡易記憶體快取：同一次伺服器執行期間，相同 URL 不重複抓
_CACHE = {}


def _fetch(url, retries=3):
    """抓取 URL 回傳文字內容，失敗自動重試。"""
    if url in _CACHE:
        return _CACHE[url]
    last_err = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": _UA})
            with urllib.request.urlopen(req, timeout=_TIMEOUT, context=_SSL_CTX) as resp:
                text = resp.read().decode("utf-8")
                _CACHE[url] = text
                return text
        except Exception as e:  # noqa: BLE001
            last_err = e
            time.sleep(1.0 + attempt)
    raise last_err


def _fetch_json(url, retries=3):
    return json.loads(_fetch(url, retries=retries))


# ---------- 對外 API ----------

def list_listed_companies():
    """回傳上市公司基本資料清單（含公司代號、名稱、簡稱、產業別）。"""
    return _fetch_json("https://openapi.twse.com.tw/v1/opendata/t187ap03_L")


def find_company(code):
    """以代號查上市公司。找到回傳 dict，找不到回傳 None。"""
    code = str(code).strip()
    for c in list_listed_companies():
        if str(c.get("公司代號", "")).strip() == code:
            return {
                "code": code,
                "name": str(c.get("公司名稱", "")).strip(),
                "short_name": str(c.get("公司簡稱", "")).strip(),
                "industry": str(c.get("產業別", "")).strip(),
            }
    return None


def get_valuation(code):
    """回傳個股本益比/殖利率/股價淨值比。查無回傳空 dict。"""
    code = str(code).strip()
    try:
        data = _fetch_json("https://openapi.twse.com.tw/v1/exchangeReport/BWIBBU_ALL")
    except Exception:
        return {}
    for row in data:
        if str(row.get("Code", "")).strip() == code:
            return {
                "pe": _clean_num(row.get("PEratio")),
                "pb": _clean_num(row.get("PBratio")),
                "yield": _clean_num(row.get("DividendYield")),
            }
    return {}


def get_institutional(code):
    """回傳個股三大法人買賣超（單位：股，正為買超、負為賣超）。查無回傳空 dict。

    使用 rwd T86（全部證券，依日期）端點，比 openapi 穩定（openapi 偶爾回非 JSON）。
    回傳為 fields/data 結構，欄位中文；以欄名子字串定位較穩，避開不同時期的索引差異。
    從今天往前找最近一個有資料的交易日（最多回溯 10 天）。
    """
    code = str(code).strip()
    from datetime import date, timedelta

    day = date.today()
    for _ in range(10):
        ymd = "%04d%02d%02d" % (day.year, day.month, day.day)
        url = ("https://www.twse.com.tw/rwd/zh/fund/T86"
               "?date=%s&selectType=ALL&response=json" % ymd)
        try:
            d = _fetch_json(url)
        except Exception:
            d = None
        if d and d.get("stat") == "OK" and d.get("data"):
            fields = d.get("fields", [])
            col = _col_finder(fields)
            ci = col(["外陸資買賣超股數(不含外資自營商)", "外資買賣超股數"])
            ti = col(["投信買賣超股數"])
            di = col(["自營商買賣超股數"])  # 合計欄（非自行/避險）
            tot = col(["三大法人買賣超股數"])
            for r in d["data"]:
                if r and str(r[0]).strip() == code:
                    return {
                        "foreign": _clean_int(r[ci]) if ci is not None else None,
                        "trust": _clean_int(r[ti]) if ti is not None else None,
                        "dealer": _clean_int(r[di]) if di is not None else None,
                        "total": _clean_int(r[tot]) if tot is not None else None,
                        "as_of": _roc_or_iso_today(ymd),
                    }
            # 當天有資料但查無此股 → 不再往前找（可能此股當日無交易但仍應顯示無資料）
            return {}
        day -= timedelta(days=1)
    return {}


def _col_finder(fields):
    """回傳一個函式：給候選欄名（精確或子字串），回傳該欄索引或 None。"""
    def find(cands):
        for c in cands:
            if c in fields:
                return fields.index(c)
        for i, name in enumerate(fields):
            for c in cands:
                if c.replace("(", "").replace(")", "") in name.replace("(", "").replace(")", ""):
                    return i
        return None
    return find


def _roc_or_iso_today(ymd):
    return "%s-%s-%s" % (ymd[0:4], ymd[4:6], ymd[6:8])


def get_price_history(code, months=7):
    """抓近 N 個月日K，回傳由舊到新的清單：
    [{date(西元 yyyy-mm-dd), close, open, high, low, volume(股)}]
    """
    code = str(code).strip()
    from datetime import date

    today = date.today()
    year = today.year
    month = today.month
    seen = set()
    rows = []
    for _ in range(months):
        ym = "%04d%02d01" % (year, month)
        url = ("https://www.twse.com.tw/exchangeReport/STOCK_DAY"
               "?response=json&date=%s&stockNo=%s" % (ym, code))
        try:
            d = _fetch_json(url)
        except Exception:
            d = None
        if d and d.get("stat") == "OK" and d.get("data"):
            fields = d.get("fields", [])
            idx = {name: i for i, name in enumerate(fields)}
            for r in d["data"]:
                roc_date = r[idx.get("日期", 0)]
                iso = _roc_to_iso(roc_date)
                if not iso or iso in seen:
                    continue
                close = _clean_num(r[idx.get("收盤價")])
                if close is None:
                    continue  # 無收盤（停牌）跳過
                seen.add(iso)
                rows.append({
                    "date": iso,
                    "close": close,
                    "open": _clean_num(r[idx.get("開盤價")]),
                    "high": _clean_num(r[idx.get("最高價")]),
                    "low": _clean_num(r[idx.get("最低價")]),
                    "volume": _clean_int(r[idx.get("成交股數")]),
                })
        # 往前一個月
        month -= 1
        if month == 0:
            month = 12
            year -= 1
    rows.sort(key=lambda x: x["date"])
    return rows


# ---------- 小工具 ----------

def _find_key(row, candidates):
    for c in candidates:
        if c in row:
            return row[c]
    # 子字串比對
    for k, v in row.items():
        for c in candidates:
            if c.replace("(", "").replace(")", "") in k:
                return v
    return None


def _clean_num(s):
    if s is None:
        return None
    s = str(s).replace(",", "").strip()
    if s in ("", "--", "---", "N/A", "0.00"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _clean_int(s):
    if s is None:
        return None
    s = str(s).replace(",", "").strip()
    if s in ("", "--", "---", "N/A"):
        return None
    try:
        return int(float(s))
    except ValueError:
        return None


def _roc_to_iso(roc):
    """民國日期 '115/05/30' -> '2026-05-30'。失敗回 None。"""
    try:
        parts = str(roc).strip().split("/")
        y = int(parts[0]) + 1911
        m = int(parts[1])
        d = int(parts[2])
        return "%04d-%02d-%02d" % (y, m, d)
    except Exception:
        return None
