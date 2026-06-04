# -*- coding: utf-8 -*-
"""台灣證交所（TWSE）與櫃買中心（TPEX）公開資料存取，並串接 MOPS 財報與新聞。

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
import urllib.parse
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
_TIMEOUT_MOPS = 30

# 記憶體快取：{url: (text, fetch_timestamp)}
# TTL 1 小時，避免「查詢無此資料」或舊月份空結果被永久快取而顯示過期股價。
# 靜態公司清單等不變資料也頂多 1 小時後才會重抓，對效能影響極小。
_CACHE: dict = {}
_CACHE_TTL = 3600  # 秒


def _fetch(url, retries=3):
    """抓取 URL 回傳文字內容，失敗自動重試。快取 1 小時後自動失效。"""
    now = time.time()
    if url in _CACHE:
        text, ts = _CACHE[url]
        if now - ts < _CACHE_TTL:
            return text
        del _CACHE[url]          # 已過期，移除後重抓
    last_err = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": _UA})
            with urllib.request.urlopen(req, timeout=_TIMEOUT, context=_SSL_CTX) as resp:
                text = resp.read().decode("utf-8")
                _CACHE[url] = (text, time.time())
                return text
        except Exception as e:  # noqa: BLE001
            last_err = e
            time.sleep(1.0 + attempt)
    raise last_err


def _fetch_json(url, retries=3):
    return json.loads(_fetch(url, retries=retries))


def _fetch_post(url, form_data, retries=3, timeout=None):
    """POST 請求（不快取），form_data 為 dict，回傳文字內容。"""
    encoded = urllib.parse.urlencode(form_data).encode("utf-8")
    t = timeout or _TIMEOUT_MOPS
    last_err = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, data=encoded, headers={
                "User-Agent": _UA,
                "Content-Type": "application/x-www-form-urlencoded",
                "Referer": url,
            })
            with urllib.request.urlopen(req, timeout=t, context=_SSL_CTX) as resp:
                raw = resp.read()
                try:
                    return raw.decode("utf-8")
                except UnicodeDecodeError:
                    return raw.decode("big5", errors="replace")
        except Exception as e:  # noqa: BLE001
            last_err = e
            time.sleep(1.0 + attempt)
    raise last_err


# ---------- 公司基本資料 ----------

def list_listed_companies():
    """回傳上市公司基本資料清單（含公司代號、名稱、簡稱、產業別）。"""
    return _fetch_json("https://openapi.twse.com.tw/v1/opendata/t187ap03_L")


def list_otc_companies():
    """回傳上櫃公司清單（來自 TPEX tpex_mainboard_peratio_analysis，含代號與名稱）。
    欄位：SecuritiesCompanyCode / CompanyName（UTF-8，不含產業別）。
    """
    return _fetch_json(
        "https://www.tpex.org.tw/openapi/v1/tpex_mainboard_peratio_analysis"
    )


def find_company(code):
    """以代號查上市或上櫃公司。
    找到回傳 dict（含 market='twse'|'otc'），找不到回傳 None。
    """
    code = str(code).strip()
    for c in list_listed_companies():
        if str(c.get("公司代號", "")).strip() == code:
            return {
                "code": code,
                "name": str(c.get("公司名稱", "")).strip(),
                "short_name": str(c.get("公司簡稱", "")).strip(),
                "industry": str(c.get("產業別", "")).strip(),
                "market": "twse",
            }
    try:
        for c in list_otc_companies():
            # TPEX peratio 端點用英文欄名（SecuritiesCompanyCode / CompanyName）
            c_code = str(c.get("SecuritiesCompanyCode",
                               c.get("公司代號", ""))).strip()
            if c_code == code:
                name = str(c.get("CompanyName",
                                  c.get("公司名稱", ""))).strip()
                return {
                    "code": code,
                    "name": name,
                    "short_name": str(c.get("公司簡稱", name)).strip(),
                    "industry": str(c.get("IndustryCode",
                                         c.get("產業別", ""))).strip(),
                    "market": "otc",
                }
    except Exception:
        pass
    return None


# ---------- 股價歷史 ----------

def get_price_history(code, months=7, market="twse"):
    """抓近 N 個月日K，依 market 路由到 TWSE 或 TPEX。"""
    if market == "otc":
        return _get_otc_price_history(code, months)
    return _get_twse_price_history(code, months)


def _get_twse_price_history(code, months=7):
    """抓上市股票近 N 個月日K，回傳由舊到新的清單：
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
                    continue
                seen.add(iso)
                rows.append({
                    "date": iso,
                    "close": close,
                    "open": _clean_num(r[idx.get("開盤價")]),
                    "high": _clean_num(r[idx.get("最高價")]),
                    "low": _clean_num(r[idx.get("最低價")]),
                    "volume": _clean_int(r[idx.get("成交股數")]),
                })
        month -= 1
        if month == 0:
            month = 12
            year -= 1
    rows.sort(key=lambda x: x["date"])
    return rows


def _get_otc_price_history(code, months=7):
    """抓上櫃股票近 N 個月日K（Yahoo Finance .TWO）。
    TPEX st43_print.php 端點已失效，改用 Yahoo Finance v8 chart API。
    """
    code = str(code).strip()
    import datetime as _dt

    # Yahoo Finance 上櫃股票代號加 .TWO 後綴
    ticker = "%s.TWO" % code
    # 取 7 個月約 210 天（含假日），實際交易日約 147 天
    range_param = "7mo"
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/%s"
           "?interval=1d&range=%s" % (ticker, range_param))
    try:
        raw = _fetch(url)
        data = json.loads(raw)
    except Exception:
        return []

    result = (data.get("chart") or {}).get("result") or []
    if not result or not result[0]:
        return []

    r0 = result[0]
    timestamps = r0.get("timestamp") or []
    quotes = ((r0.get("indicators") or {}).get("quote") or [{}])[0]
    closes_raw  = quotes.get("close")  or []
    opens_raw   = quotes.get("open")   or []
    highs_raw   = quotes.get("high")   or []
    lows_raw    = quotes.get("low")    or []
    volumes_raw = quotes.get("volume") or []

    rows = []
    for i, ts in enumerate(timestamps):
        close = closes_raw[i] if i < len(closes_raw) else None
        if close is None:
            continue
        dt_str = _dt.datetime.utcfromtimestamp(ts).strftime("%Y-%m-%d")
        rows.append({
            "date":   dt_str,
            "close":  round(float(close), 2),
            "open":   round(float(opens_raw[i]), 2)   if i < len(opens_raw)   and opens_raw[i]   is not None else None,
            "high":   round(float(highs_raw[i]), 2)   if i < len(highs_raw)   and highs_raw[i]   is not None else None,
            "low":    round(float(lows_raw[i]), 2)    if i < len(lows_raw)    and lows_raw[i]    is not None else None,
            "volume": int(volumes_raw[i])              if i < len(volumes_raw) and volumes_raw[i] is not None else None,
        })
    rows.sort(key=lambda x: x["date"])
    return rows


# ---------- 估值 ----------

def get_valuation(code, market="twse"):
    """回傳個股本益比/殖利率/股價淨值比。查無回傳空 dict。"""
    if market == "otc":
        return _get_otc_valuation(code)
    return _get_twse_valuation(code)


def _get_twse_valuation(code):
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


def _get_otc_valuation(code):
    """上櫃股票本益比 / 股價淨值比 / 殖利率（TPEX openapi）。"""
    code = str(code).strip()
    try:
        data = _fetch_json(
            "https://www.tpex.org.tw/openapi/v1/tpex_mainboard_peratio_analysis")
    except Exception:
        return {}
    for row in data:
        c = str(row.get("SecuritiesCompanyCode",
                        row.get("公司代號", ""))).strip()
        if c == code:
            # TPEX peratio_analysis 實際欄名：PriceEarningRatio / YieldRatio / PriceBookRatio
            pe  = _clean_num(row.get("PriceEarningRatio",
                             row.get("PriceEarningsRatio",
                             row.get("本益比"))))
            pb  = _clean_num(row.get("PriceBookRatio",
                             row.get("股價淨值比")))
            yld = _clean_num(row.get("YieldRatio",
                             row.get("DividendYield",
                             row.get("殖利率"))))
            return {"pe": pe, "pb": pb, "yield": yld}
    return {}


# ---------- 三大法人 ----------

def get_institutional(code, market="twse"):
    """回傳個股三大法人買賣超（單位：股）。"""
    if market == "otc":
        return _get_otc_institutional(code)
    return _get_twse_institutional(code)


def _get_twse_institutional(code):
    """TWSE T86 三大法人（原 get_institutional 邏輯）。"""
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
            ci  = col(["外陸資買賣超股數(不含外資自營商)", "外資買賣超股數"])
            ti  = col(["投信買賣超股數"])
            di  = col(["自營商買賣超股數"])
            tot = col(["三大法人買賣超股數"])
            for r in d["data"]:
                if r and str(r[0]).strip() == code:
                    return {
                        "foreign": _clean_int(r[ci])  if ci  is not None else None,
                        "trust":   _clean_int(r[ti])  if ti  is not None else None,
                        "dealer":  _clean_int(r[di])  if di  is not None else None,
                        "total":   _clean_int(r[tot]) if tot is not None else None,
                        "as_of":   _roc_or_iso_today(ymd),
                    }
            return {}
        day -= timedelta(days=1)
    return {}


def _get_otc_institutional(code):
    """TPEX 三大法人買賣超。
    注意：TPEX 3itrade_fund.php 端點已於 2026 年移除（回傳 404 HTML）。
    目前無可用的公開 JSON API 替代，回傳空 dict（籌碼面顯示「資料未取得」）。
    """
    # 端點已失效，直接回傳空 dict 避免浪費時間做 10 次無效請求
    return {}


# ---------- 財報數據（MOPS 公開資訊觀測站） ----------

def get_financial_data(code, market="twse"):
    """從 TWSE openapi 抓最近季度財務摘要。
    - EPS：t187ap14_L（上市）；上櫃無可用公開端點。
    - 毛利率：t187ap17_L（上市）；上櫃無可用公開端點。
    - ROE/ROA：原 t187ap06_L 已於 2026 年下架，目前無替代來源。
    - MOPS ajax_t163sb10 已被安全政策封鎖，不再呼叫。
    回傳 dict：{eps, roe, roa, gross_margin, year, quarter, source}。
    """
    code = str(code).strip()
    result = {
        "eps": None, "roe": None, "roa": None,
        "gross_margin": None, "year": "", "quarter": "", "source": "",
    }

    if market != "twse":
        # 上櫃股票：t187ap14_O / t187ap17_O 已於 2026 年下架，無替代端點
        return result

    # EPS：t187ap14_L（上市）
    try:
        raw = _fetch_json("https://openapi.twse.com.tw/v1/opendata/t187ap14_L")
        matches = [r for r in raw if str(r.get("公司代號", "")).strip() == code]
        if matches:
            matches.sort(
                key=lambda r: (str(r.get("年度", "0")).zfill(4),
                               str(r.get("季別", "0")).zfill(1)),
                reverse=True,
            )
            latest = matches[0]
            result["eps"] = _clean_num(
                _find_key(latest, ["基本每股盈餘(元)", "基本每股盈餘", "EPS"]))
            roc_year = str(latest.get("年度", ""))
            result["year"] = str(int(roc_year) + 1911) if roc_year.isdigit() else roc_year
            result["quarter"] = str(latest.get("季別", ""))
            result["source"] = "TWSE OpenAPI"
    except Exception:
        pass

    # 毛利率：t187ap17_L（上市）
    try:
        raw = _fetch_json("https://openapi.twse.com.tw/v1/opendata/t187ap17_L")
        matches = [r for r in raw if str(r.get("公司代號", "")).strip() == code]
        if matches:
            matches.sort(
                key=lambda r: (str(r.get("年度", "0")).zfill(4),
                               str(r.get("季別", "0")).zfill(1)),
                reverse=True,
            )
            latest = matches[0]
            gm = _clean_num(
                _find_key(latest, ["毛利率(%)(營業毛利)/(營業收入)", "毛利率"]))
            if gm is not None:
                result["gross_margin"] = gm
                if not result["year"]:
                    roc_year = str(latest.get("年度", ""))
                    result["year"] = str(int(roc_year) + 1911) if roc_year.isdigit() else roc_year
                    result["quarter"] = str(latest.get("季別", ""))
                if not result["source"]:
                    result["source"] = "TWSE OpenAPI"
    except Exception:
        pass

    return result


def _get_mops_gross_margin(code):
    """從 MOPS 損益表（ajax_t163sb10）以 POST 抓最近季度毛利率（%）。"""
    import re as _re
    from datetime import date

    today = date.today()
    year = today.year
    quarter = max(1, (today.month - 1) // 3)  # 往前一季確保已出表

    for _ in range(3):
        try:
            html = _fetch_post(
                "https://mops.twse.com.tw/mops/web/ajax_t163sb10",
                {
                    "step": "1",
                    "CO_ID": code,
                    "SYEAR": str(year),
                    "SSEASON": str(quarter),
                    "REPORT_ID": "C",
                },
            )
            if not html or len(html) < 200:
                raise ValueError("empty response")
            if any(kw in html for kw in ("查無資料", "系統忙碌", "無此資料", "error")):
                raise ValueError("no data")

            # 找帳號 1500（毛利）那行的百分比欄位
            # MOPS HTML 結構：<td>帳號</td><td>科目名稱</td><td>金額</td><td>%</td>
            # 也有不同版面：直接找「毛利」文字後的數值
            patterns = [
                r'1500[^<]{0,60}毛利[^<]{0,60}</td>\s*<td[^>]*>[^<]*</td>\s*<td[^>]*>([\d,\.\-]+)</td>',
                r'毛利（毛損）[^<]{0,60}</td>\s*<td[^>]*>[^<]*</td>\s*<td[^>]*>([\d,\.\-]+)</td>',
                r'毛利[^（<]{0,20}</td>\s*(?:<td[^>]*>[^<]*</td>\s*){1,3}<td[^>]*>([\d,\.\-]+)</td>',
                r'(?:營業毛利|毛利)[^\n]{0,80}?([\d]{1,3}\.\d{1,2})',
            ]
            for pat in patterns:
                m = _re.search(pat, html, _re.DOTALL | _re.IGNORECASE)
                if m:
                    gm = _clean_num(m.group(1))
                    if gm is not None and -100 <= gm <= 100:
                        return {"gross_margin": gm, "year": year, "quarter": quarter}
        except Exception:
            pass

        quarter -= 1
        if quarter == 0:
            quarter = 4
            year -= 1

    return {}


# ---------- 總體經濟 ----------

def get_macro_data():
    """嘗試抓取總體經濟指標。
    - 利率：台灣中央銀行重貼現率（可取得）。
    - CPI / GDP：主計總處 API 有 SSL 憑證問題，目前無法自動取得。
    回傳 dict：{interest_rate, interest_date, interest_source}。
    """
    import re as _re

    result = {"interest_rate": None, "interest_date": "", "interest_source": "中央銀行"}

    try:
        html = _fetch("https://www.cbc.gov.tw/tw/cp-525-208-87EAB-1.html")
        idx = html.find("重貼現")
        if idx != -1:
            ctx = html[max(0, idx - 200): idx + 600]
            date_m = _re.search(r"(\d{4}-\d{2}-\d{2})", ctx)
            rate_m = _re.search(r"<em>([^<]+)</em>", ctx)
            if rate_m:
                rate_str = rate_m.group(1).replace("%", "").replace("％", "").strip()
                v = _clean_num(rate_str)
                if v is not None:
                    result["interest_rate"] = v
                    result["interest_date"] = date_m.group(1) if date_m else ""
    except Exception:
        pass

    return result


# ---------- 新聞 ----------

def get_news(code, company_name=""):
    """抓個股最近新聞。
    先嘗試 TWSE 重大訊息 RSS，再嘗試 Google News RSS。
    回傳最多 6 筆：[{title, link, date}]。
    """
    import xml.etree.ElementTree as ET

    news = []

    def _parse_rss(xml_text):
        items = []
        try:
            root = ET.fromstring(xml_text)
            for item in root.findall(".//item")[:8]:
                title = (item.findtext("title") or "").strip()
                link  = (item.findtext("link")  or "").strip()
                pub   = (item.findtext("pubDate") or "").strip()
                if title:
                    items.append({"title": title, "link": link, "date": pub[:16]})
        except Exception:
            pass
        return items

    # Google News RSS（繁中版）
    try:
        q = urllib.parse.quote((company_name or code) + " 股票")
        rss_url = ("https://news.google.com/rss/search?q=%s"
                   "&hl=zh-TW&gl=TW&ceid=TW:zh-Hant" % q)
        xml_text = _fetch(rss_url)
        news = _parse_rss(xml_text)
    except Exception:
        pass

    # 若 Google News 失敗，嘗試 TWSE 公司重大訊息（RSS）
    if not news:
        try:
            rss_url = ("https://mops.twse.com.tw/mops/web/rss?code=%s" % code)
            xml_text = _fetch(rss_url)
            news = _parse_rss(xml_text)
        except Exception:
            pass

    return news[:6]


# ---------- 小工具 ----------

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


def _roc_to_iso_str(roc_date):
    """'115/06/02' -> '2026-06-02'"""
    try:
        parts = roc_date.split("/")
        return "%04d-%02d-%02d" % (int(parts[0]) + 1911, int(parts[1]), int(parts[2]))
    except Exception:
        return roc_date


def _find_key(row, candidates):
    for c in candidates:
        if c in row:
            return row[c]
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
