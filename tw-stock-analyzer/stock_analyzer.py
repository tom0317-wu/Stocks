# -*- coding: utf-8 -*-
"""股票分析主流程。

串接：驗證代號 → 抓 TWSE/TPEX 真實資料 → 計算技術指標 → 規則化評等 →
組成 analysis dict（給 html_report.py 產 HTML）。

設計原則（沿用 tw-stock-analysis skill）：
- 不杜撰：查無的數值一律標「資料未取得」。
- 新手白話：每個結論都用看得懂的話說明，並附名詞小辭典。
- 非投資建議：評等為規則化輔助參考，報告含免責聲明。
"""
import datetime

import twse_client as tw
import indicators as ind


class UnknownStockError(Exception):
    """查無此上市/上櫃股票代號。"""


def analyze(code):
    """分析單一股票，回傳 analysis dict。代號不存在時丟 UnknownStockError。"""
    code = str(code).strip()
    company = tw.find_company(code)
    if not company:
        raise UnknownStockError(
            "查無此股票代號「%s」，請確認後再試（支援上市 TWSE 與上櫃 TPEX）" % code)

    market = company.get("market", "twse")
    name   = company["name"]

    history    = tw.get_price_history(code, months=7, market=market)
    valuation  = tw.get_valuation(code, market=market)
    inst       = tw.get_institutional(code, market=market)
    fin_data   = tw.get_financial_data(code, market=market)
    news       = tw.get_news(code, name)
    macro_data = tw.get_macro_data()

    today = datetime.date.today()
    analysis = {
        "meta": {
            "date": today.isoformat(),
            "code": code,
            "name": name,
            "short_name": company.get("short_name", ""),
            "industry_code": company.get("industry", ""),
            "market": market,
            "market_label": "上市（TWSE）" if market == "twse" else "上櫃（TPEX）",
            "generated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        },
        "glossary": _glossary(),
        "price_series": _build_price_series(history),
        "fundamental": _build_fundamental(valuation, fin_data, company),
        "chips": _build_chips(inst, market),
        "macro": _build_macro(macro_data),
        "risks": _risks(),
        "news": news,
    }

    tech, tech_ctx = _build_technical(history, market)
    analysis["technical"] = tech
    analysis["summary"] = _build_summary(name, tech_ctx, inst, fin_data)
    return analysis


# ---------- 各區塊組裝 ----------

def _build_price_series(history):
    """給圖表用的價量序列 + 疊加均線。"""
    closes = [h["close"] for h in history]
    dates  = [h["date"]  for h in history]
    vols   = [h["volume"] for h in history]
    ma5  = ind.sma(closes, 5)
    ma20 = ind.sma(closes, 20)
    ma60 = ind.sma(closes, 60)
    return {
        "dates":  dates,
        "close":  closes,
        "volume": vols,
        "ma5":    ma5,
        "ma20":   ma20,
        "ma60":   ma60,
        "count":  len(history),
    }


def _build_technical(history, market="twse"):
    """計算技術指標表 + 給評等用的上下文。回傳 (technical_dict, ctx)。"""
    src  = "TWSE 日K" if market == "twse" else "TPEX 日K"
    asof = history[-1]["date"] if history else ""
    closes = [h["close"] for h in history]
    highs  = [h["high"] if h["high"] is not None else h["close"] for h in history]
    lows   = [h["low"]  if h["low"]  is not None else h["close"] for h in history]
    vols   = [h["volume"] for h in history]

    ctx = {"ok": False}
    metrics = []

    if len(closes) < 20:
        for nm in ["均線排列（MA20/MA60）", "成交量 / 量價配合", "KD", "MACD", "RSI"]:
            metrics.append({"name": nm, "value": "資料未取得（歷史資料不足）", "source": src, "as_of": asof})
        return ({"metrics": metrics,
                 "interpretation": "白話講：可取得的歷史交易資料太少，技術指標暫時無法計算。"}, ctx)

    last = closes[-1]
    ma5  = ind.sma(closes, 5)[-1]
    ma20 = ind.sma(closes, 20)[-1]
    ma60 = ind.sma(closes, 60)[-1]
    k_list, d_list = ind.kd(closes, highs, lows)
    dif, dem, osc  = ind.macd(closes)
    rsi_list = ind.rsi(closes)
    k, d     = k_list[-1], d_list[-1]
    rsi_v    = rsi_list[-1]
    macd_osc = osc[-1]

    above = []
    if ma20 is not None:
        above.append("MA20(%.2f)" % ma20 + ("以上" if last >= ma20 else "以下"))
    if ma60 is not None:
        above.append("MA60(%.2f)" % ma60 + ("以上" if last >= ma60 else "以下"))
    ma_desc = "收盤 %.2f，位於 %s" % (last, "、".join(above)) if above else "資料未取得"

    vol_desc = _volume_desc(vols)

    kd_desc = "資料未取得"
    if k is not None and d is not None:
        cross = "K>D（偏多）" if k >= d else "K<D（偏空）"
        zone  = "高檔(>80)" if k > 80 else ("低檔(<20)" if k < 20 else "中性區")
        kd_desc = "K=%.1f、D=%.1f，%s，位於%s" % (k, d, cross, zone)

    macd_desc = "資料未取得"
    if macd_osc is not None:
        macd_desc = "柱狀體 OSC=%.3f（%s）" % (macd_osc, "紅棒偏多" if macd_osc >= 0 else "綠棒偏空")

    rsi_desc = "資料未取得"
    if rsi_v is not None:
        rsi_zone = "過熱(>70)" if rsi_v > 70 else ("過冷(<30)" if rsi_v < 30 else "中性")
        rsi_desc = "RSI=%.1f（%s）" % (rsi_v, rsi_zone)

    metrics = [
        {"name": "均線排列（MA20/MA60）",  "value": ma_desc,   "source": src, "as_of": asof},
        {"name": "成交量 / 量價配合",       "value": vol_desc,  "source": src, "as_of": asof},
        {"name": "KD（9）",                "value": kd_desc,   "source": src, "as_of": asof},
        {"name": "MACD（12,26,9）",        "value": macd_desc, "source": src, "as_of": asof},
        {"name": "RSI（14）",              "value": rsi_desc,  "source": src, "as_of": asof},
    ]

    trend = _trend(last, ma20, ma60)
    interp = ("白話講：目前股價%s。" % {
        "多頭": "站在 MA20 與 MA60 之上，中短期屬偏多格局",
        "空頭": "跌破 MA20 與 MA60，中短期屬偏空格局",
        "盤整": "在均線之間來回，方向尚未明朗",
    }[trend])
    if kd_desc != "資料未取得":
        interp += "；" + kd_desc + "。"

    ctx.update({
        "ok": True, "last": last, "ma5": ma5, "ma20": ma20, "ma60": ma60,
        "k": k, "d": d, "rsi": rsi_v, "macd_osc": macd_osc, "trend": trend,
        "recent_high": max(closes[-60:]) if closes else None,
        "recent_low":  min(closes[-60:]) if closes else None,
    })
    return ({"metrics": metrics, "interpretation": interp}, ctx)


def _build_fundamental(valuation, fin_data, company):
    src_val   = "TWSE BWIBBU_ALL" if company.get("market") == "twse" else "TPEX openapi"
    src_fin   = fin_data.get("source") or "公開資訊觀測站 / TWSE OpenAPI"
    year_q    = ("%s Q%s" % (fin_data["year"], fin_data["quarter"])
                 if fin_data.get("year") and fin_data.get("quarter") else "最近季度")

    def cell(v, suffix="", fmt="%.2f"):
        return ((fmt + "%s") % (v, suffix)) if v is not None else "資料未取得"

    # 是否為金融業（金融業毛利率定義不同，不顯示）
    industry = company.get("industry", "")
    show_gm  = "金融" not in industry and "保險" not in industry

    metrics = [
        {"name": "本益比 PE",       "value": cell(valuation.get("pe")),           "source": src_val, "as_of": "最新交易日"},
        {"name": "股價淨值比 PB",   "value": cell(valuation.get("pb")),           "source": src_val, "as_of": "最新交易日"},
        {"name": "殖利率",          "value": cell(valuation.get("yield"), "%"),   "source": src_val, "as_of": "最新交易日"},
        {"name": "每股盈餘 EPS（元）", "value": cell(fin_data.get("eps"), " 元"), "source": src_fin, "as_of": year_q},
        {"name": "股東權益報酬率 ROE（%）", "value": cell(fin_data.get("roe"), "%"), "source": src_fin, "as_of": year_q},
        {"name": "資產報酬率 ROA（%）",     "value": cell(fin_data.get("roa"), "%"), "source": src_fin, "as_of": year_q},
    ]
    if show_gm:
        metrics.append({
            "name": "毛利率（%）",
            "value": cell(fin_data.get("gross_margin"), "%"),
            "source": "MOPS 公開資訊觀測站",
            "as_of": year_q,
        })

    # 白話解讀
    pe  = valuation.get("pe")
    pb  = valuation.get("pb")
    eps = fin_data.get("eps")
    roe = fin_data.get("roe")
    gm  = fin_data.get("gross_margin")
    parts = []
    if pe  is not None:
        parts.append("本益比約 %.1f 倍" % pe)
    if eps is not None:
        parts.append("最近季 EPS %.2f 元（%s）" % (eps, "賺錢" if eps > 0 else "虧損"))
    if roe is not None:
        parts.append("ROE %.1f%%（%s）" % (roe, "優於市場平均" if roe > 12 else "偏低，需留意"))
    if gm  is not None and show_gm:
        parts.append("毛利率 %.1f%%（%s）" % (gm, "高毛利" if gm > 30 else ("中等" if gm > 15 else "偏低")))
    if not parts:
        parts.append("本益比查無（公司近期可能無獲利或資料尚未更新）")
    interp = "白話講：" + "、".join(parts) + "。"

    # 產業分析
    industry_analysis = _industry_analysis(company)

    return {
        "financials_overview": (
            "本報告整合證交所即時估值（PE/PB/殖利率）與公開資訊觀測站財報（EPS/ROE/毛利率）；"
            "如資料顯示「未取得」，代表財報尚未出表或系統繁忙，建議至 MOPS 自行查閱。"
        ),
        "metrics": metrics,
        "industry": industry_analysis,
        "future": "資料未取得（公司未來發展、在手訂單等需人工或新聞補充）。",
        "interpretation": interp,
    }


def _industry_analysis(company):
    """根據產業別提供質化分析摘要。"""
    industry = company.get("industry", "")
    market_label = "上市" if company.get("market") == "twse" else "上櫃"

    # 產業特性對照表（關鍵字比對）
    chars = {
        "半導體": ("景氣循環性強，毛利率高（通常 40–60%）；受 AI/IC 設計需求驅動，"
                   "需關注庫存週期與美中科技戰風險。"),
        "電子零組件": ("下游應用廣（手機、PC、車用），毛利率多 15–35%；"
                       "需關注客戶集中度與原物料成本。"),
        "光電":      ("面板、LED 等景氣波動大，資本支出密集；關注供需與面板報價。"),
        "資訊服務":  ("輕資產、毛利率高（常 40% 以上）；成長性看新合約與訂閱轉型進度。"),
        "通信網路":  ("5G/雲端驅動，國際市場競爭激烈；關注市佔與資本支出節奏。"),
        "電腦及週邊": ("PC/NB 市場成熟，毛利較薄；AIPC 與伺服器是近期成長亮點。"),
        "生技醫療":  ("新藥開發燒錢、審藥週期長；通過後市場空間大，建議看 pipeline 進度。"),
        "金融保險":  ("獲利來自利差與承保，受升降息影響大；ROE 是重要評估指標。"),
        "建材營造":  ("景氣循環，受利率與房市政策影響；預售屋入帳認列時間較長。"),
        "航運":      ("景氣波動極大，運費漲跌影響獲利；需觀察長約比例與供需平衡。"),
        "鋼鐵":      ("受原物料（鐵礦砂、煤炭）與中國競爭影響；毛利率薄，需量大攤提成本。"),
        "食品":      ("相對防禦性強，受通膨影響成本；品牌力與通路是護城河。"),
        "汽車":      ("電動化浪潮衝擊傳統供應鏈；台灣廠商多為 Tier 1/2 供應商，需看主車廠動態。"),
        "觀光":      ("受景氣、匯率、疫情影響大；評估客群結構與席位使用率。"),
        "油電燃氣":  ("受政策與國際能源價格影響；台電、中油等具公用事業特性。"),
    }

    desc = ""
    for keyword, analysis in chars.items():
        if keyword in industry:
            desc = analysis
            break

    if not desc:
        desc = "本產業特性需搭配個別公司財報與競爭格局進行分析。"

    return (
        "【%s｜%s產業】" % (market_label, industry) + desc
        + "（本分析為通則說明，個別公司差異大，仍需結合財報數字判斷。）"
    )


def _build_chips(inst, market="twse"):
    src  = "TWSE T86" if market == "twse" else "TPEX 三大法人"
    asof = inst.get("as_of", "最新交易日") if inst else "最新交易日"

    def lots(v):
        if v is None:
            return "資料未取得"
        sign = "買超" if v > 0 else ("賣超" if v < 0 else "持平")
        return "%s %s 張（%s 股）" % (sign, format(abs(v) // 1000, ","), format(abs(v), ","))

    institutional = [
        {"name": "外資及陸資",    "value": lots(inst.get("foreign")), "source": src, "as_of": asof},
        {"name": "投信",          "value": lots(inst.get("trust")),   "source": src, "as_of": asof},
        {"name": "自營商",        "value": lots(inst.get("dealer")),  "source": src, "as_of": asof},
        {"name": "三大法人合計",  "value": lots(inst.get("total")),   "source": src, "as_of": asof},
    ]
    total = inst.get("total")
    if total is None:
        interp = "白話講：最新交易日的三大法人買賣超資料未取得。"
    elif total > 0:
        interp = "白話講：最新交易日三大法人合計『買超』，代表大型機構偏向進場，籌碼面偏正向（仍需觀察是否連續）。"
    elif total < 0:
        interp = "白話講：最新交易日三大法人合計『賣超』，代表大型機構偏向減碼，籌碼面偏保守（仍需觀察是否連續）。"
    else:
        interp = "白話講：最新交易日三大法人買賣大致持平。"

    return {
        "institutional": institutional,
        "concentration": "資料未取得（大戶/散戶持股比例需另查集保戶股權分散表）。",
        "interpretation": interp + "（單日數據僅供參考，建議觀察連續多日趨勢）",
    }


def _build_macro(macro_data=None):
    macro_data = macro_data or {}

    # 利率
    ir = macro_data.get("interest_rate")
    ir_date = macro_data.get("interest_date", "")
    if ir is not None:
        ir_value = "重貼現率 %.2f%%（升息時股市資金成本上升；降息時有利股市）" % ir
    else:
        ir_value = "資料未取得（請查中央銀行最新政策利率）"

    return {
        "points": [
            {"name": "利率 / 央行政策",
             "value": ir_value,
             "source": "中央銀行",
             "as_of": ir_date if ir_date else "—"},
            {"name": "通膨 CPI",
             "value": "資料未取得（主計總處 API 目前無法自動取得，請至 stat.gov.tw 查閱）",
             "source": "主計總處", "as_of": "—"},
            {"name": "GDP / 景氣",
             "value": "資料未取得（請至國發會景氣燈號網站 index.ndc.gov.tw 查閱）",
             "source": "國發會", "as_of": "—"},
        ],
        "interpretation": (
            "白話講：利率上升代表借錢變貴，企業成本增加，股市資金容易外流；"
            "利率下降則反之。通膨與景氣燈號會影響整體股市與產業冷熱，"
            "CPI/GDP 目前尚未自動串接，建議搭配新聞與官方數據一起看。"
        ),
    }


def _build_summary(name, ctx, inst, fin_data):
    if not ctx.get("ok"):
        return {
            "rating": "觀望",
            "rating_desc": "目前看不出明確方向，市場偏保守整理，建議先按兵不動、觀望後續發展。",
            "oneliner": "可取得的歷史資料不足，建議先觀望並補充更多資料再判斷。",
            "trend": "資料不足，趨勢無法判斷。",
            "add_timing": "資料不足，暫不建議。",
            "exit_timing": "資料不足，暫不建議。",
        }

    last     = ctx["last"]
    ma20     = ctx["ma20"]
    ma60     = ctx["ma60"]
    k        = ctx["k"]
    rsi_v    = ctx["rsi"]
    trend    = ctx["trend"]
    total    = inst.get("total")
    eps      = fin_data.get("eps")
    roe      = fin_data.get("roe")
    gm       = fin_data.get("gross_margin")

    # 規則化評等（技術面 + 籌碼面 + 財務面）
    score = 0
    if trend == "多頭":
        score += 2
    elif trend == "空頭":
        score -= 2
    if k is not None:
        if k > 80: score -= 1
        elif k < 20: score += 1
    if rsi_v is not None:
        if rsi_v > 70: score -= 1
        elif rsi_v < 30: score += 1
    if total is not None:
        if total > 0: score += 1
        elif total < 0: score -= 1
    # 財務面加分（有基本面支撐）
    if eps is not None and eps > 0:
        score += 1
    if roe is not None and roe > 12:
        score += 1
    if gm is not None and gm > 30:
        score += 1

    if score >= 4:
        rating = "買進"
    elif score >= 2:
        rating = "觀望偏多"
    elif score <= -3:
        rating = "賣出"
    elif score <= -1:
        rating = "觀望偏空"
    else:
        rating = "觀望"

    rating_desc = {
        "買進":   "多項技術面、財務面與法人籌碼同時偏多，相對適合考慮分批進場；切勿一次全押，做好資金控管。",
        "觀望偏多": "整體偏樂觀，但信號尚不夠強，可先持續關注、等待更明確的買進確認再行動。",
        "觀望":   "目前看不出明確方向，市場偏保守整理，建議先按兵不動、觀望後續發展。",
        "觀望偏空": "已出現部分偏空信號，持有者建議謹慎評估是否縮減部位、降低風險；觀望為主。",
        "賣出":   "多項指標同時發出警示，風險偏高。若已持有，建議認真考慮設立停損、保護本金。",
    }.get(rating, "")

    trend_word = {"多頭": "偏多（上升）", "空頭": "偏空（下降）", "盤整": "盤整（方向不明）"}[trend]

    fin_parts = []
    if eps is not None:
        fin_parts.append("EPS %.2f 元" % eps)
    if roe is not None:
        fin_parts.append("ROE %.1f%%" % roe)
    fin_str = "（" + "、".join(fin_parts) + "）" if fin_parts else ""

    oneliner = (
        "%s目前股價 %.2f 元，技術面呈現%s%s。"
        "本評等為規則化綜合判斷（趨勢＋KD/RSI＋法人＋財務），僅供參考。"
        % (name, last, trend_word, fin_str)
    )

    add_t = "資料不足"
    exit_t = "資料不足"
    if ma60 is not None:
        add_t = (
            "股價站穩 MA60（約 %.2f 元）且帶量上漲、三大法人轉為買超時，可考慮分批加碼；"
            "目前收盤 %.2f 元。" % (ma60, last)
        )
    if ctx.get("recent_low") is not None and ma60 is not None:
        exit_t = (
            "跌破近期低點（約 %.2f 元）或失守 MA60（約 %.2f 元），"
            "或 KD 在高檔死亡交叉、法人連續賣超時，宜減碼或設停損。"
            % (ctx["recent_low"], ma60)
        )

    return {
        "rating":      rating,
        "rating_desc": rating_desc,
        "oneliner":    oneliner,
        "trend":       "技術面趨勢為%s。判斷依據：收盤價與 MA20、MA60 的相對位置。" % trend_word,
        "add_timing":  add_t,
        "exit_timing": exit_t,
    }


# ---------- 小工具 ----------

def _trend(last, ma20, ma60):
    if ma20 is None or ma60 is None:
        return "盤整"
    if last >= ma20 and last >= ma60:
        return "多頭"
    if last < ma20 and last < ma60:
        return "空頭"
    return "盤整"


def _volume_desc(vols):
    vols = [v for v in vols if v]
    if len(vols) < 25:
        return "資料未取得"
    recent5 = sum(vols[-5:]) / 5.0
    prev20  = sum(vols[-25:-5]) / 20.0
    if prev20 == 0:
        return "資料未取得"
    ratio = recent5 / prev20
    if ratio >= 1.3:
        tag = "近 5 日明顯放量（量增）"
    elif ratio <= 0.7:
        tag = "近 5 日明顯縮量（量縮）"
    else:
        tag = "量能持平"
    return "近5日均量約 %s 張，為前20日均量的 %.0f%%，%s" % (
        format(int(recent5) // 1000, ","), ratio * 100, tag)


def _glossary():
    return [
        {"term": "EPS（每股盈餘）",       "plain": "公司每一股一年賺多少錢，數字越大越會賺。"},
        {"term": "ROE（股東權益報酬率）", "plain": "公司用股東的錢賺回多少比例；高於 12% 通常視為優良。"},
        {"term": "ROA（資產報酬率）",     "plain": "公司用全部資產（含借來的錢）賺回多少比例。"},
        {"term": "毛利率",                "plain": "扣掉直接生產成本後的利潤比例；越高代表競爭力越強。"},
        {"term": "本益比 PE",             "plain": "股價是每年獲利的幾倍，太高代表可能偏貴。"},
        {"term": "股價淨值比 PB",         "plain": "股價是公司每股淨資產的幾倍，小於 1 常被視為相對便宜。"},
        {"term": "均線 MA",               "plain": "過去 N 天的平均收盤價連成的線；MA60＝季線，看中期趨勢。"},
        {"term": "KD 指標",               "plain": "判斷股價是不是漲太多（>80 過熱）或跌太多（<20 過冷）。"},
        {"term": "MACD",                  "plain": "看多空力道與轉折；柱狀紅棒偏多、綠棒偏空。"},
        {"term": "RSI",                   "plain": "強弱指標，>70 常代表過熱、<30 常代表過冷。"},
        {"term": "三大法人",              "plain": "外資、投信、自營商，大型機構，動向常影響股價。"},
        {"term": "買超 / 賣超",           "plain": "買進比賣出多叫買超（偏多）；反之叫賣超（偏空）。1 張＝1000 股。"},
    ]


def _risks():
    return [
        "本網站的評等為『規則化技術面與財務面綜合判斷』，為自動化分析輔助工具，僅供參考，非投資建議。",
        "財報數據（EPS、ROE、毛利率）來自公開資訊觀測站，資料有出表時間差，最新數據請自行至 MOPS 確認。",
        "上櫃股票流動性通常低於上市，交易時需注意買賣價差與成交量。",
        "股價短期波動大，技術指標可能失真；單日法人買賣超不代表趨勢，需觀察連續性。",
        "產業分析為通則說明，個別公司差異大，仍需結合完整財報與競爭格局判斷。",
        "資料來源為台灣證交所、櫃買中心、公開資訊觀測站公開資訊，可能有時間差或更新延遲。",
    ]
