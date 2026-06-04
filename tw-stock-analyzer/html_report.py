# -*- coding: utf-8 -*-
"""把 analysis dict 轉成獨立可保存的 HTML 報告（內嵌 Chart.js 圖表）。

每份 HTML 都是自包含的：開啟後用 CDN 載入 Chart.js 畫互動圖表，
圖表資料以 JSON 內嵌於 <script>。新手友善、繁體中文。
"""
import json
import html as _html


def _esc(s):
    return _html.escape("" if s is None else str(s))


def _fmt_field(field):
    """{value, source, as_of} 或字串 → 顯示字串（含來源/日期）。"""
    if isinstance(field, dict):
        v = field.get("value", "")
        tail = []
        if field.get("as_of"):
            tail.append(str(field["as_of"]))
        if field.get("source"):
            tail.append(str(field["source"]))
        if tail:
            return "%s（%s）" % (v, "／".join(tail))
        return str(v)
    return str(field)


def _rating_class(rating):
    if rating in ("買進", "加碼"):
        return "r-buy"
    if rating in ("賣出", "減碼"):
        return "r-sell"
    if "偏多" in rating:
        return "r-pos"
    if "偏空" in rating:
        return "r-neg"
    return "r-hold"


def _table(headers, rows):
    h = "".join("<th>%s</th>" % _esc(x) for x in headers)
    body = ""
    for r in rows:
        body += "<tr>" + "".join("<td>%s</td>" % _esc(c) for c in r) + "</tr>"
    return '<table class="kv"><thead><tr>%s</tr></thead><tbody>%s</tbody></table>' % (h, body)


def _make_news_html(news_list):
    """把新聞清單轉成 <li> HTML，鏈接中的 {} 需跳脫以免干擾 str.format()。"""
    if not news_list:
        return "<li>近期未取得相關新聞，請自行至 Google 新聞或 MOPS 查閱。</li>"
    items = []
    for n in news_list:
        title = _esc(n.get("title", ""))
        # URL 中大括號跳脫，避免 _TEMPLATE.format() 出錯
        link  = _esc(n.get("link",  "")).replace("{", "{{").replace("}", "}}")
        date  = _esc(n.get("date",  ""))
        items.append(
            '<li><a href="%s" target="_blank" rel="noopener">%s</a>'
            ' <span class="news-date">%s</span></li>' % (link, title, date)
        )
    return "".join(items)


def render(analysis):
    meta = analysis["meta"]
    summary = analysis["summary"]
    ps = analysis["price_series"]
    name = meta["name"]
    code = meta["code"]
    last_close = ps["close"][-1] if ps["close"] else None
    rating = summary["rating"]
    market_label = meta.get("market_label", "上市（TWSE）")

    # 圖表資料（內嵌 JSON）
    chart_data = {
        "dates": ps["dates"],
        "close": ps["close"],
        "ma5": ps["ma5"],
        "ma20": ps["ma20"],
        "ma60": ps["ma60"],
        "volume": ps["volume"],
        "inst": {
            "labels": [r["name"] for r in analysis["chips"]["institutional"][:3]],
            "values": _inst_lots(analysis["chips"]["institutional"][:3]),
        },
    }
    chart_json = json.dumps(chart_data, ensure_ascii=False)

    # 名詞小辭典
    glo_rows = [(g["term"], g["plain"]) for g in analysis["glossary"]]

    # 各表
    f = analysis["fundamental"]
    t = analysis["technical"]
    c = analysis["chips"]
    mc = analysis["macro"]

    fund_rows = [(m["name"], _fmt_field(m)) for m in f["metrics"]]
    tech_rows = [(m["name"], _fmt_field(m)) for m in t["metrics"]]
    chip_rows = [(m["name"], _fmt_field(m)) for m in c["institutional"]]
    macro_rows = [(m["name"], _fmt_field(m)) for m in mc["points"]]

    risks_html = "".join("<li>%s</li>" % _esc(r) for r in analysis["risks"])
    news_html  = _make_news_html(analysis.get("news", []))

    price_txt = ("%.2f 元" % last_close) if last_close is not None else "資料未取得"

    return _TEMPLATE.format(
        title=_esc("%s（%s）投資評估報告" % (name, code)),
        name=_esc(name),
        code=_esc(code),
        market_label=_esc(market_label),
        date=_esc(meta["date"]),
        generated=_esc(meta.get("generated_at", "")),
        price=_esc(price_txt),
        rating=_esc(rating),
        rating_class=_rating_class(rating),
        rating_desc=_esc(summary.get("rating_desc", "")),
        oneliner=_esc(summary["oneliner"]),
        trend=_esc(summary["trend"]),
        add_timing=_esc(summary["add_timing"]),
        exit_timing=_esc(summary["exit_timing"]),
        glossary=_table(["名詞", "白話解釋"], glo_rows),
        fund_overview=_esc(f["financials_overview"]),
        fund_table=_table(["指標", "數值（日期／來源）"], fund_rows),
        fund_industry=_esc(f["industry"]),
        fund_future=_esc(f["future"]),
        fund_interp=_esc(f["interpretation"]),
        tech_table=_table(["技術指標", "狀態（日期／來源）"], tech_rows),
        tech_interp=_esc(t["interpretation"]),
        chip_table=_table(["法人", "買賣超（日期／來源）"], chip_rows),
        chip_conc=_esc(c["concentration"]),
        chip_interp=_esc(c["interpretation"]),
        macro_table=_table(["項目", "現況（日期／來源）"], macro_rows),
        macro_interp=_esc(mc["interpretation"]),
        news=news_html,
        risks=risks_html,
        chart_json=chart_json,
    )


def _inst_lots(institutional):
    """把三大法人的買賣超字串轉回數值（張）給圖表。無資料以 0。"""
    out = []
    for r in institutional:
        v = r.get("value", "")
        lots = 0
        try:
            if "張" in v and ("買超" in v or "賣超" in v):
                num = v.split("張")[0]
                num = num.replace("買超", "").replace("賣超", "").replace(",", "").strip()
                lots = int(float(num))
                if "賣超" in v:
                    lots = -lots
        except Exception:
            lots = 0
        out.append(lots)
    return out


_TEMPLATE = """<!DOCTYPE html>
<html lang="zh-Hant">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.1/dist/chart.umd.min.js"></script>
<style>
  :root {{ --navy:#1f3a5f; --accent:#0b5c8a; --grey:#555; --line:#e2e6ea; }}
  * {{ box-sizing:border-box; }}
  body {{ font-family:"Microsoft JhengHei","Segoe UI",sans-serif; color:#222; line-height:1.7;
         max-width:960px; margin:0 auto; padding:24px; background:#fafbfc; }}
  h1 {{ color:var(--navy); text-align:center; margin:0 0 4px; }}
  .sub {{ text-align:center; color:var(--accent); font-size:18px; font-weight:bold; }}
  .meta {{ text-align:center; color:var(--grey); font-size:14px; margin-bottom:4px; }}
  .disc {{ text-align:center; color:var(--grey); font-size:12px; font-style:italic; margin-bottom:20px; }}
  h2 {{ color:var(--navy); border-left:6px solid var(--accent); padding-left:10px; margin-top:32px; }}
  h3 {{ color:var(--accent); margin-bottom:6px; }}
  table.kv {{ border-collapse:collapse; width:100%; margin:10px 0; background:#fff; }}
  table.kv th {{ background:var(--navy); color:#fff; text-align:left; padding:8px 10px; font-size:14px; }}
  table.kv td {{ border:1px solid var(--line); padding:8px 10px; font-size:14px; vertical-align:top; }}
  table.kv td:first-child {{ font-weight:bold; width:30%; background:#f4f7fa; }}
  .interp {{ color:var(--accent); background:#eef5fb; border-radius:6px; padding:10px 12px; margin:10px 0; }}
  .badge {{ display:inline-block; font-size:22px; font-weight:bold; padding:6px 18px; border-radius:8px; color:#fff; }}
  .r-buy {{ background:#c0392b; }} .r-pos {{ background:#d9692b; }}
  .r-hold {{ background:#b7790b; }} .r-neg {{ background:#3a7d3a; }} .r-sell {{ background:#1e8a44; }}
  .conclusion {{ background:#fff; border:2px solid var(--navy); border-radius:10px; padding:16px 18px; }}
  .chart-box {{ background:#fff; border:1px solid var(--line); border-radius:8px; padding:12px; margin:14px 0; }}
  ul.risks li {{ margin:4px 0; }}
  .foot {{ color:var(--grey); font-size:12px; font-style:italic; border-top:1px solid var(--line);
           margin-top:30px; padding-top:12px; }}
  .rating-desc {{ display:block; margin-top:6px; font-size:14px; color:var(--grey); font-style:italic; }}
  .market-badge {{ display:inline-block; font-size:12px; background:#eef5fb; color:var(--accent);
                   border:1px solid var(--accent); border-radius:4px; padding:1px 7px;
                   margin-left:6px; vertical-align:middle; }}
  ul.news-list {{ list-style:none; padding:0; margin:0; }}
  ul.news-list li {{ border-bottom:1px solid var(--line); padding:7px 2px; font-size:14px; }}
  ul.news-list li:last-child {{ border-bottom:none; }}
  ul.news-list a {{ color:var(--accent); text-decoration:none; }}
  ul.news-list a:hover {{ text-decoration:underline; }}
  .news-date {{ color:var(--grey); font-size:12px; margin-left:6px; }}
</style>
</head>
<body>
  <h1>投資評估報告摘要</h1>
  <div class="sub">{name}（{code}）<span class="market-badge">{market_label}</span></div>
  <div class="meta">報告日期：{date}　|　現價：{price}　|　產生時間：{generated}</div>
  <div class="disc">本報告為證交所公開資料之自動化分析整理，僅供參考，非投資建議。</div>

  <h2>一、懶人包結論（先看這個就好）</h2>
  <div class="conclusion">
    <p><span class="badge {rating_class}">投資評等：{rating}</span>
    <span class="rating-desc">{rating_desc}</span></p>
    <p><b>一句話總結：</b>{oneliner}</p>
    <p><b>未來趨勢：</b>{trend}</p>
    <p><b>加碼時機：</b>{add_timing}</p>
    <p><b>退場時機：</b>{exit_timing}</p>
  </div>

  <h2>二、新手名詞小辭典</h2>
  {glossary}

  <h2>三、股價走勢與成交量</h2>
  <div class="chart-box"><canvas id="priceChart" height="120"></canvas></div>
  <div class="chart-box"><canvas id="volChart" height="90"></canvas></div>

  <h2>四、基本面：這家公司體質好不好</h2>
  <p>{fund_overview}</p>
  {fund_table}
  <h3>產業地位與競爭力</h3><p>{fund_industry}</p>
  <h3>公司未來發展</h3><p>{fund_future}</p>
  <div class="interp">白話解讀：{fund_interp}</div>

  <h2>五、技術面：現在適不適合進場</h2>
  {tech_table}
  <div class="interp">{tech_interp}</div>

  <h2>六、籌碼面：這檔股票在誰手上</h2>
  {chip_table}
  <div class="chart-box"><canvas id="instChart" height="80"></canvas></div>
  <p><b>籌碼集中度：</b>{chip_conc}</p>
  <div class="interp">{chip_interp}</div>

  <h2>七、總體經濟環境：大環境順不順</h2>
  {macro_table}
  <div class="interp">{macro_interp}</div>

  <h2>八、近期相關新聞</h2>
  <ul class="news-list">{news}</ul>
  <p style="font-size:12px;color:var(--grey)">新聞來源：Google News RSS；僅供參考，不代表本報告立場。</p>

  <h2>九、風險提醒與免責聲明</h2>
  <ul class="risks">{risks}</ul>
  <div class="foot">免責聲明：本報告係根據撰寫當下之證交所公開資訊自動整理分析，數據可能有時間差或誤差，
  不保證完整與正確，亦不構成任何買賣建議或保證獲利。投資人應自行判斷並承擔風險。</div>

<script>
const D = {chart_json};
function mkPrice() {{
  const ctx = document.getElementById('priceChart');
  new Chart(ctx, {{
    type:'line',
    data:{{ labels:D.dates, datasets:[
      {{label:'收盤價', data:D.close, borderColor:'#1f3a5f', borderWidth:1.6, pointRadius:0, tension:0.1}},
      {{label:'MA5', data:D.ma5, borderColor:'#e67e22', borderWidth:1, pointRadius:0}},
      {{label:'MA20', data:D.ma20, borderColor:'#27ae60', borderWidth:1, pointRadius:0}},
      {{label:'MA60', data:D.ma60, borderColor:'#c0392b', borderWidth:1, pointRadius:0}},
    ]}},
    options:{{ responsive:true, interaction:{{mode:'index', intersect:false}},
      plugins:{{title:{{display:true, text:'股價走勢與均線'}}, legend:{{position:'top'}}}},
      scales:{{ x:{{ticks:{{maxTicksLimit:12, autoSkip:true}}}} }} }}
  }});
}}
function mkVol() {{
  const ctx = document.getElementById('volChart');
  const vlots = D.volume.map(v => v? Math.round(v/1000):0);
  new Chart(ctx, {{
    type:'bar',
    data:{{ labels:D.dates, datasets:[{{label:'成交量（張）', data:vlots, backgroundColor:'#9bb7d4'}}]}},
    options:{{ responsive:true,
      plugins:{{title:{{display:true, text:'成交量'}}, legend:{{display:false}}}},
      scales:{{ x:{{ticks:{{maxTicksLimit:12, autoSkip:true}}}} }} }}
  }});
}}
function mkInst() {{
  const ctx = document.getElementById('instChart');
  const vals = D.inst.values;
  new Chart(ctx, {{
    type:'bar',
    data:{{ labels:D.inst.labels, datasets:[{{label:'最新交易日買賣超（張）', data:vals,
      backgroundColor: vals.map(v => v>=0? '#c0392b':'#1e8a44')}}]}},
    options:{{ responsive:true, indexAxis:'y',
      plugins:{{title:{{display:true, text:'三大法人最新買賣超（張，紅買綠賣）'}}, legend:{{display:false}}}} }}
  }});
}}
window.addEventListener('DOMContentLoaded', function() {{
  if (typeof Chart === 'undefined') return;
  try {{ mkPrice(); }} catch(e) {{}}
  try {{ mkVol(); }} catch(e) {{}}
  try {{ mkInst(); }} catch(e) {{}}
}});
</script>
</body>
</html>"""
