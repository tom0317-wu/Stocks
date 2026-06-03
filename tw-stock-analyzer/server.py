# -*- coding: utf-8 -*-
"""台股分析網站後端（Python 內建 http.server，無第三方相依）。

啟動：
    python server.py            # 預設 http://127.0.0.1:8000
    python server.py 8888       # 指定埠號

提供：
    GET  /                       前端單頁
    POST /api/analyze           body {"code":"2208"} → 分析並存 HTML
    GET  /api/history           列出 analysis_result 下所有「代號_名稱」資料夾
    GET  /api/history?folder=X  列出該資料夾的 html 檔（新→舊）
    GET  /api/file?folder=X&file=Y   回傳該 HTML 內容（前端用 iframe 顯示）
"""
import os
import re
import sys
import json
import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

import stock_analyzer
import html_report

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
WEB_DIR = os.path.join(BASE_DIR, "web")
RESULT_DIR = os.path.join(BASE_DIR, "analysis_result")

# 資料夾名稱：代號_公司名稱（移除檔名不合法字元）
_INVALID = re.compile(r'[\\/:*?"<>|]')


def _safe_component(name):
    return _INVALID.sub("_", name).strip()


def save_report(analysis):
    """把分析結果存成 analysis_result/{代號}_{名稱}/{yyyy_mm_dd}.html。

    同公司同一天多次呼叫 → 檔名固定為當日日期，後寫覆蓋前者（以最後一次為主）。
    回傳 (folder_name, file_name, full_path)。
    """
    meta = analysis["meta"]
    folder_name = _safe_component("%s_%s" % (meta["code"], meta["name"]))
    folder_path = os.path.join(RESULT_DIR, folder_name)
    os.makedirs(folder_path, exist_ok=True)

    today = datetime.date.today()
    file_name = "%04d_%02d_%02d.html" % (today.year, today.month, today.day)
    full_path = os.path.join(folder_path, file_name)

    html = html_report.render(analysis)
    with open(full_path, "w", encoding="utf-8") as f:
        f.write(html)
    return folder_name, file_name, full_path


def list_history_folders():
    """回傳 [{folder, code, name}]，依代號排序。"""
    out = []
    if not os.path.isdir(RESULT_DIR):
        return out
    for d in sorted(os.listdir(RESULT_DIR)):
        full = os.path.join(RESULT_DIR, d)
        if not os.path.isdir(full):
            continue
        code, _, name = d.partition("_")
        out.append({"folder": d, "code": code, "name": name})
    return out


def list_history_files(folder):
    """回傳該資料夾的 html 檔名清單（日期新→舊）。folder 須是既有資料夾。"""
    safe = _resolve_folder(folder)
    if not safe:
        return []
    full = os.path.join(RESULT_DIR, safe)
    files = [f for f in os.listdir(full) if f.lower().endswith(".html")]
    files.sort(reverse=True)  # yyyy_mm_dd 字典序即時間序
    return files


def read_history_file(folder, file):
    """安全讀取某報告 HTML 原文。非法路徑回 None。"""
    safe_folder = _resolve_folder(folder)
    if not safe_folder:
        return None
    if not re.fullmatch(r"\d{4}_\d{2}_\d{2}\.html", file or ""):
        return None
    full = os.path.join(RESULT_DIR, safe_folder, file)
    if not os.path.isfile(full):
        return None
    with open(full, "r", encoding="utf-8") as f:
        return f.read()


def _resolve_folder(folder):
    """只允許比對既有資料夾名稱，擋目錄穿越。回傳合法名稱或 None。"""
    if not folder:
        return None
    existing = {x["folder"] for x in list_history_folders()}
    return folder if folder in existing else None


class Handler(BaseHTTPRequestHandler):
    server_version = "StockAnalyzer/1.0"

    # --- 共用回應工具 ---
    def _send_json(self, obj, status=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_html(self, text, status=200):
        body = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        sys.stderr.write("[%s] %s\n" % (self.log_date_time_string(), fmt % args))

    # --- GET ---
    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        if path in ("/", "/index.html"):
            idx = os.path.join(WEB_DIR, "index.html")
            if os.path.isfile(idx):
                with open(idx, "r", encoding="utf-8") as f:
                    self._send_html(f.read())
            else:
                self._send_html("<h1>找不到 web/index.html</h1>", 500)
            return

        if path == "/api/history":
            folder = (qs.get("folder") or [None])[0]
            if folder:
                self._send_json({"ok": True, "files": list_history_files(folder)})
            else:
                self._send_json({"ok": True, "folders": list_history_folders()})
            return

        if path == "/api/file":
            folder = (qs.get("folder") or [None])[0]
            file = (qs.get("file") or [None])[0]
            content = read_history_file(folder, file)
            if content is None:
                self._send_html("<h1>查無此報告檔</h1>", 404)
            else:
                self._send_html(content)
            return

        self._send_json({"ok": False, "msg": "Not Found"}, 404)

    # --- POST ---
    def do_POST(self):
        parsed = urlparse(self.path)
        if parsed.path != "/api/analyze":
            self._send_json({"ok": False, "msg": "Not Found"}, 404)
            return
        try:
            length = int(self.headers.get("Content-Length", 0))
            raw = self.rfile.read(length) if length else b"{}"
            data = json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            self._send_json({"ok": False, "msg": "請求格式錯誤"}, 400)
            return

        code = str(data.get("code", "")).strip()
        if not re.fullmatch(r"\d{4,6}", code):
            self._send_json({"ok": False, "msg": "請輸入正確的股票代號（4~6 位數字）"})
            return

        try:
            analysis = stock_analyzer.analyze(code)
        except stock_analyzer.UnknownStockError as e:
            self._send_json({"ok": False, "msg": str(e)})
            return
        except Exception as e:  # noqa: BLE001
            self._send_json({"ok": False, "msg": "分析時發生錯誤：%s" % e}, 500)
            return

        try:
            folder, file, _ = save_report(analysis)
        except Exception as e:  # noqa: BLE001
            self._send_json({"ok": False, "msg": "存檔失敗：%s" % e}, 500)
            return

        self._send_json({
            "ok": True,
            "folder": folder,
            "file": file,
            "code": analysis["meta"]["code"],
            "name": analysis["meta"]["name"],
            "rating": analysis["summary"]["rating"],
            "oneliner": analysis["summary"]["oneliner"],
        })


def main():
    port = 8000
    if len(sys.argv) > 1:
        try:
            port = int(sys.argv[1])
        except ValueError:
            pass
    os.makedirs(RESULT_DIR, exist_ok=True)
    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print("台股分析網站已啟動： http://127.0.0.1:%d" % port)
    print("（按 Ctrl+C 結束）")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n伺服器已停止。")
        httpd.server_close()


if __name__ == "__main__":
    main()
