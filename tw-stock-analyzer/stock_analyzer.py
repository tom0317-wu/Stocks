# -*- coding: utf-8 -*-
"""股票分析主流程。

串接：驗證代號 → 抓 TWSE 真實資料 → 計算技術指標 → 規則化評等 →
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
    """查無此上市股票代號。"""


def analyze(code):
    """分析單一股票，回傳 analysis dict。代號不存在時丟 UnknownStockError。"""
    code = str(code).strip()
    company = tw.find_company(code)
    if not company:
        raise UnknownStockError("查無此上市股票代號「%s」，請確認後再試（目前僅支援上市股票）" % code)

    name = company["name"]
    history = tw.get_price_history(code, months=7)
    valuation = tw.get_valuation(code)
    inst = tw.get_institutional(code)

    today = datetime.date.today()
    analysis = {
        "meta": {
            "date": today.isoformat(),
            "code": code,
            "name": name,
            "short_name": company.get("short_name", ""),
            "industry_code": company.get("industry", ""),
            "generated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        },
        "glossary": _glossary(),
        "price_series": _build_price_series(history),
        "fundamental": _build_fundamental(valuation),
        "chips": _build_chips(inst),
        "macro": _build_macro(),
        "risks": _risks(),
    }

    tech, tech_ctx = _build_technical(history)
    analysis["technical"] = tech
    analysis["summary"] = _build_summary(name, tech_ctx, inst)
    return analysis


# ---------- 各區塊組裝 ----------

def _build_price_series(history):
    """給圖表用的價量序列 + 疊加均線。"""
    closes = [h["close"] for h in history]
    dates = [h["date"] for h in history]
    vols = [h["volume"] for h in history]
    ma5 = ind.sma(closes, 5)
    ma20 = ind.sma(closes, 20)
    ma60 = ind.sma(closes, 60)
    return {
        "dates": dates,
        "close": closes,
        "volume": vols,
        "ma5": ma5,
        "ma20": ma20,
        "ma60": ma60,
        "count": len(history),
    }


def _build_technical(history):
    """計算技術指標表 + 給評等用的上下文。回傳 (technical_dict, ctx)。"""
    src = "TWSE 日K"
    asof = history[-1]["date"] if history else ""
    closes = [h["close"] for h in history]
    highs = [h["high"] if h["high"] is not None else h["close"] for h in history]
    lows = [h["low"] if h["low"] is not None else h["close"] for h in history]
    vols = [h["volume"] for h in history]

    ctx = {"ok": False}
    metrics = []

    if len(closes) < 20:
        # 資料太少，技術面從缺
        for nm in ["均線排列（20/60/120MA）", "成交量 / 量價配合", "KD", "MACD", "RSI"]:
            metrics.append({"name": nm, "value": "資料未取得（歷史資料不足）", "source": src, "as_of": asof})
        return ({"metrics": metrics,
                 "interpretation": "白話講：可取得的歷史交易資料太少，技術指標暫時無法計算。"}, ctx)

    last = closes[-1]
    ma5 = ind.sma(closes, 5)[-1]
    ma20 = ind.sma(closes, 20)[-1]
    ma60 = ind.sma(closes, 60)[-1]
    k_list, d_list = ind.kd(closes, highs, lows)
    dif, dem, osc = ind.macd(closes)
    rsi_list = ind.rsi(closes)
    k, d = k_list[-1], d_list[-1]
    rsi_v = rsi_list[-1]
    macd_osc = osc[-1]

    # 均線排列描述
    above = []
    if ma20 is not None:
        above.append("MA20(%.2f)" % ma20 + ("以上" if last >= ma20 else "以下"))
    if ma60 is not None:
        above.append("MA60(%.2f)" % ma60 + ("以上" if last >= ma60 else "以下"))
    ma_desc = "收盤 %.2f，位於 %s" % (last, "、".join(above)) if above else "資料未取得"

    # 量能：最近 5 日均量 vs 前 20 日均量
    vol_desc = _volume_desc(vols)

    kd_desc = "資料未取得"
    if k is not None and d is not None:
        cross = "K>D（偏多）" if k >= d else "K<D（偏空）"
        zone = "高檔(>80)" if k > 80 else ("低檔(<20)" if k < 20 else "中性區")
        kd_desc = "K=%.1f、D=%.1f，%s，位於%s" % (k, d, cross, zone)

    macd_desc = "資料未取得"
    if macd_osc is not None:
        macd_desc = "柱狀體 OSC=%.3f（%s）" % (macd_osc, "紅棒偏多" if macd_osc >= 0 else "綠棒偏空")

    rsi_desc = "資料未取得"
    if rsi_v is not None:
        rsi_zone = "過熱(>70)" if rsi_v > 70 else ("過冷(<30)" if rsi_v < 30 else "中性")
        rsi_desc = "RSI=%.1f（%s）" % (rsi_v, rsi_zone)

    metrics = [
        {"name": "均線排列（MA20/MA60）", "value": ma_desc, "source": src, "as_of": asof},
        {"name": "成交量 / 量價配合", "value": vol_desc, "source": src, "as_of": asof},
        {"name": "KD（9）", "value": kd_desc, "source": src, "as_of": asof},
        {"name": "MACD（12,26,9）", "value": macd_desc, "source": src, "as_of": asof},
        {"name": "RSI（14）", "value": rsi_desc, "source": src, "as_of": asof},
    ]

    # 趨勢判斷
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
        "recent_high": max(closes[-60:]) if len(closes) >= 1 else None,
        "recent_low": min(closes[-60:]) if len(closes) >= 1 else None,
    })
    return ({"metrics": metrics, "interpretation": interp}, ctx)


def _build_fundamental(valuation):
    src = "TWSE BWIBBU_ALL"
    def cell(v, suffix=""):
        return ("%.2f%s" % (v, suffix)) if v is not None else "資料未取得"
    metrics = [
        {"name": "本益比 PE", "value": cell(valuation.get("pe")), "source": src, "as_of": "最新交易日"},
        {"name": "股價淨值比 PB", "value": cell(valuation.get("pb")), "source": src, "as_of": "最新交易日"},
        {"name": "殖利率", "value": cell(valuation.get("yield"), "%"), "source": src, "as_of": "最新交易日"},
        {"name": "毛利率 / EPS / ROE / ROA", "value": "資料未取得（需另查財報，本網站暫未串接季報）",
         "source": "公開資訊觀測站", "as_of": "—"},
    ]
    pe = valuation.get("pe")
    pb = valuation.get("pb")
    parts = []
    if pe is not None:
        parts.append("本益比約 %.1f 倍" % pe)
    else:
        parts.append("本益比查無（公司近期可能無獲利或證交所未提供）")
    if pb is not None:
        parts.append("股價淨值比約 %.2f 倍（%s）" % (pb, "低於1偏便宜" if pb < 1 else "高於1，市場給予溢價"))
    interp = "白話講：" + "、".join(parts) + "。完整的毛利率、EPS、ROE 等獲利數字需再查季報，本網站目前以證交所即時估值為主。"
    return {
        "financials_overview": "本網站以證交所公開估值（本益比、股價淨值比、殖利率）為主；"
                               "更完整的三大財報與獲利指標（毛利率、EPS、ROE、ROA）建議再查公開資訊觀測站。",
        "metrics": metrics,
        "industry": "資料未取得（產業質化分析需人工補充；可搭配 tw-stock-analysis skill 的四面向 SOP）。",
        "future": "資料未取得（公司未來發展、在手訂單等需人工或新聞補充）。",
        "interpretation": interp,
    }


def _build_chips(inst):
    src = "TWSE T86（最新交易日）"
    asof = inst.get("as_of", "最新交易日") if inst else "最新交易日"
    def lots(v):
        if v is None:
            return "資料未取得"
        sign = "買超" if v > 0 else ("賣超" if v < 0 else "持平")
        return "%s %s 張（%s 股）" % (sign, format(abs(v) // 1000, ","), format(abs(v), ","))
    institutional = [
        {"name": "外資及陸資", "value": lots(inst.get("foreign")), "source": src, "as_of": asof},
        {"name": "投信", "value": lots(inst.get("trust")), "source": src, "as_of": asof},
        {"name": "自營商", "value": lots(inst.get("dealer")), "source": src, "as_of": asof},
        {"name": "三大法人合計", "value": lots(inst.get("total")), "source": src, "as_of": asof},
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


def _build_macro():
    return {
        "points": [
            {"name": "利率 / 央行政策", "value": "資料未取得（請查中央銀行最新政策利率）", "source": "中央銀行", "as_of": "—"},
            {"name": "通膨 CPI", "value": "資料未取得（請查主計總處）", "source": "主計總處", "as_of": "—"},
            {"name": "GDP / 景氣", "value": "資料未取得（請查主計總處/國發會景氣燈號）", "source": "主計總處", "as_of": "—"},
        ],
        "interpretation": "白話講：總體經濟（利率、通膨、景氣）會影響整體股市資金與該產業冷熱，"
                          "本網站尚未自動串接，建議搭配新聞與官方數據一起看。",
    }


def _build_summary(name, ctx, inst):
    if not ctx.get("ok"):
        return {
            "rating": "觀望",
            "oneliner": "可取得的歷史資料不足，建議先觀望並補充更多資料再判斷。",
            "trend": "資料不足，趨勢無法判斷。",
            "add_timing": "資料不足，暫不建議。",
            "exit_timing": "資料不足，暫不建議。",
        }
    last = ctx["last"]
    ma20 = ctx["ma20"]
    ma60 = ctx["ma60"]
    k = ctx["k"]
    rsi_v = ctx["rsi"]
    trend = ctx["trend"]
    total = inst.get("total")

    # 規則化評等（保守）
    score = 0
    if trend == "多頭":
        score += 2
    elif trend == "空頭":
        score -= 2
    if k is not None:
        if k > 80:
            score -= 1  # 過熱
        elif k < 20:
            score += 1  # 超賣
    if rsi_v is not None:
        if rsi_v > 70:
            score -= 1
        elif rsi_v < 30:
            score += 1
    if total is not None:
        if total > 0:
            score += 1
        elif total < 0:
            score -= 1

    if score >= 3:
        rating = "買進"
    elif score >= 1:
        rating = "觀望偏多"
    elif score <= -3:
        rating = "賣出"
    elif score <= -1:
        rating = "觀望偏空"
    else:
        rating = "觀望"

    trend_word = {"多頭": "偏多（上升）", "空頭": "偏空（下降）", "盤整": "盤整（方向不明）"}[trend]
    oneliner = "%s目前股價 %.2f 元，技術面呈現%s。本評等為規則化綜合判斷（趨勢＋KD/RSI＋法人），僅供參考。" % (
        name, last, trend_word)

    add_t = "資料不足"
    exit_t = "資料不足"
    if ma60 is not None:
        add_t = ("股價站穩 MA60（約 %.2f 元）且帶量上漲、三大法人轉為買超時，可考慮分批加碼；"
                 "目前收盤 %.2f 元。") % (ma60, last)
    if ctx.get("recent_low") is not None and ma60 is not None:
        exit_t = ("跌破近期低點（約 %.2f 元）或失守 MA60（約 %.2f 元），"
                  "或 KD 在高檔死亡交叉、法人連續賣超時，宜減碼或設停損。") % (ctx["recent_low"], ma60)

    return {
        "rating": rating,
        "oneliner": oneliner,
        "trend": "技術面趨勢為%s。判斷依據：收盤價與 MA20、MA60 的相對位置。" % trend_word,
        "add_timing": add_t,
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
    prev20 = sum(vols[-25:-5]) / 20.0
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
        {"term": "EPS（每股盈餘）", "plain": "公司每一股一年賺多少錢，數字越大越會賺。"},
        {"term": "本益比 PE", "plain": "股價是每年獲利的幾倍，太高代表可能偏貴。"},
        {"term": "股價淨值比 PB", "plain": "股價是公司每股淨資產的幾倍，小於 1 常被視為相對便宜。"},
        {"term": "均線 MA", "plain": "過去 N 天的平均收盤價連成的線；MA60＝季線，看中期趨勢。"},
        {"term": "KD 指標", "plain": "判斷股價是不是漲太多（>80 過熱）或跌太多（<20 過冷）。"},
        {"term": "MACD", "plain": "看多空力道與轉折；柱狀紅棒偏多、綠棒偏空。"},
        {"term": "RSI", "plain": "強弱指標，>70 常代表過熱、<30 常代表過冷。"},
        {"term": "三大法人", "plain": "外資、投信、自營商，大型機構，動向常影響股價。"},
        {"term": "買超 / 賣超", "plain": "買進比賣出多叫買超（偏多）；反之叫賣超（偏空）。1 張＝1000 股。"},
    ]


def _risks():
    return [
        "本網站的評等為『規則化技術面綜合判斷』，未納入完整財報與產業基本面，僅供參考。",
        "毛利率、EPS、ROE 等獲利數字、產業競爭力與新聞面尚未自動串接，請自行補充查證。",
        "股價短期波動大，技術指標可能失真；單日法人買賣超不代表趨勢。",
        "資料來源為台灣證交所公開資訊，可能有時間差或更新延遲。",
    ]
