# -*- coding: utf-8 -*-
"""BAT Hub - local launcher server (stdlib only)."""
import base64
import hashlib
import json
import mimetypes
import os
import re
import shutil
import urllib.request
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

TRAY_AVAILABLE = False
try:
    import pystray
    from PIL import Image, ImageDraw, ImageFont
    TRAY_AVAILABLE = True
except Exception:
    pass

WEBVIEW_AVAILABLE = False
try:
    import webview
    WEBVIEW_AVAILABLE = True
except Exception:
    pass

WIN_TITLE = "Thunder·HUB 启动台"

ROOT = os.path.dirname(os.path.abspath(__file__))
APP_DIR = os.path.join(ROOT, "app")
SPOTLIGHT_DIR = os.path.join(ROOT, "spotlight")   # 新版「聚焦」界面（实验）
DATA_FILE = os.path.join(ROOT, "launcher-data.json")
ICON_DIR = os.path.join(ROOT, ".icons")
PORT = 47120

os.makedirs(ICON_DIR, exist_ok=True)


DEFAULT_CAT = {"id": "default", "name": "常用"}


def load_data():
    """Returns {"items": [...], "cats": [...]}; migrates legacy list format."""
    if os.path.exists(DATA_FILE):
        try:
            with open(DATA_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            # 数据损坏：备份后再重置，绝不清空用户收藏
            try:
                shutil.copy2(DATA_FILE, DATA_FILE + ".bad")
            except Exception:
                pass
            data = None
    else:
        data = None
    if isinstance(data, list):  # legacy: bare item list
        data = {"items": data, "cats": [dict(DEFAULT_CAT)]}
    if not isinstance(data, dict):
        data = {"items": [], "cats": [dict(DEFAULT_CAT)]}
    data.setdefault("items", [])
    data.setdefault("cats", [dict(DEFAULT_CAT)])
    if not any(c.get("id") == "default" for c in data["cats"]):
        data["cats"].insert(0, dict(DEFAULT_CAT))
    for it in data["items"]:
        it.setdefault("cat", "default")
    return data


def save_data(data):
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def load_items():
    return load_data()["items"]


def save_items(items):
    data = load_data()
    data["items"] = items
    save_data(data)


def detect_kind(path):
    p = path.strip().strip('"')
    low = p.lower()
    if low.startswith(("http://", "https://")):
        return "link"
    if os.path.isdir(p):
        return "folder"
    ext = os.path.splitext(low)[1]
    if ext in (".bat", ".cmd", ".ps1", ".vbs"):
        return "script"
    if ext == ".lnk":
        return "shortcut"
    if ext == ".exe":
        return "app"
    return "file"


def default_item_name(path):
    """从路径/网址推导可读名称。

    basename("https://example.com/") 为空、目录路径也得不出文件名，
    因此网址取域名，本地路径先去掉结尾的分隔符再取文件名。
    """
    p = (path or "").strip().strip('"')
    if not p:
        return ""
    if p.lower().startswith(("http://", "https://")):
        try:
            host = urlparse(p).hostname or ""
        except ValueError:
            host = ""
        return host or p.split("//", 1)[-1].split("/", 1)[0] or p
    base = os.path.basename(p.rstrip("\\/"))
    stem = os.path.splitext(base)[0]
    if stem:
        return stem
    drive = re.match(r"^([a-zA-Z]):", p)
    if drive:
        return drive.group(1) + ":"
    return base or p


def new_item(name, path, cat="default"):
    return {
        "id": hashlib.md5(f"{path}{time.time()}".encode("utf-8")).hexdigest()[:10],
        "name": name.strip() or default_item_name(path),
        "path": path.strip().strip('"'),
        "kind": detect_kind(path),
        "cat": cat or "default",
        "added": int(time.time()),
    }


def new_cat(name):
    return {
        "id": hashlib.md5(f"cat{name}{time.time()}".encode("utf-8")).hexdigest()[:8],
        "name": name.strip() or "未命名",
    }


DEFAULT_SETTINGS = {
    "start_hidden": False,   # 启动时只驻留托盘，不弹主窗口
    "hotkey": True,          # 全局热键开关
    "hotkey_combo": "alt+d", # 热键组合：修饰键+主键，如 "ctrl+shift+k"
    "close_action": "hide",  # 关闭窗口：hide=收进托盘 / quit=退出程序
    "lang": "zh",            # 界面语言：zh / en
    "onboarded": False,      # 新手引导是否已看过
}

TRAY_TEXT = {
    "zh": ("打开启动台", "退出"),
    "en": ("Open Thunder·HUB", "Quit"),
}


def load_settings():
    s = dict(DEFAULT_SETTINGS)
    s.update(load_data().get("settings") or {})
    return s


def save_setting(key, value):
    data = load_data()
    st = data.setdefault("settings", dict(DEFAULT_SETTINGS))
    st[key] = value
    save_data(data)


# ---------- 窗口位置记忆（保存 / 恢复共用校验，纯函数便于单测） ----------
MIN_WIN_W = 500              # 记忆尺寸下限，小于此值视为无效
MIN_WIN_H = 400
DEFAULT_WIN_W = 1040
DEFAULT_WIN_H = 680
WIN_MINIMIZED_SENTINEL = -20000  # 最小化时 Windows 给出 -21333 / -32000 之类的哨兵坐标
MIN_VISIBLE_RATIO = 0.25         # 窗口至少 25% 面积落在某块显示器工作区内才算可见


def _as_int(value):
    """宽容地转 int；None/非法值返回 None（坐标可能来自 pywebview 的 float）。"""
    try:
        if isinstance(value, bool):
            return int(value)
        return int(round(float(value)))
    except (TypeError, ValueError):
        return None


def _norm_area(area):
    """把 {"x","y","w","h"} 或 (x, y, w, h) 规范成 dict；非法返回 None。"""
    if isinstance(area, dict):
        x, y = _as_int(area.get("x")), _as_int(area.get("y"))
        w, h = _as_int(area.get("w")), _as_int(area.get("h"))
    else:
        try:
            x, y, w, h = (_as_int(v) for v in area[:4])
        except Exception:
            return None
    if None in (x, y, w, h) or w <= 0 or h <= 0:
        return None
    return {"x": x, "y": y, "w": w, "h": h}


def _fallback_work_area():
    """主屏工作区（扣掉任务栏）：系统调用失败时退回 1920x1080。"""
    try:
        import ctypes
        from ctypes import wintypes
        rc = wintypes.RECT()
        if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rc), 0):
            w, h = rc.right - rc.left, rc.bottom - rc.top
            if w > 0 and h > 0:
                return {"x": rc.left, "y": rc.top, "w": w, "h": h}
    except Exception:
        pass
    return {"x": 0, "y": 0, "w": 1920, "h": 1080}


def _dpi_scale():
    """系统 DPI 缩放系数（96 DPI = 1.0）。

    pywebview 的 Window.x/y、width/height 以及 moved/resized 事件给的是逻辑像素，
    而 Win32 枚举到的显示器工作区是物理像素；两者必须先统一到同一坐标空间，
    否则在 150% 缩放下会把合法位置误判成屏幕外（或反过来放过屏幕外坐标）。
    """
    try:
        import ctypes
        u = ctypes.windll.user32
        g = ctypes.windll.gdi32
        dc = u.GetDC(0)
        if dc:
            dpi = g.GetDeviceCaps(dc, 88)  # LOGPIXELSX
            u.ReleaseDC(0, dc)
            if dpi and dpi > 0:
                return dpi / 96.0
    except Exception:
        pass
    return 1.0


def _to_logical_area(a):
    scale = _dpi_scale()
    return {
        "x": int(round(a["x"] / scale)),
        "y": int(round(a["y"] / scale)),
        "w": int(round(a["w"] / scale)),
        "h": int(round(a["h"] / scale)),
    }


def screen_work_areas():
    """当前所有显示器的工作区列表（主屏在首位，逻辑像素）。

    坐标空间与 pywebview 的窗口坐标/尺寸一致（已按系统 DPI 缩放换算）。
    多屏时副屏可能位于负坐标（左侧扩展屏），因此只能用工作区矩形判断，
    不能简单地要求 x/y >= 0。
    """
    primary, others = [], []
    try:
        import ctypes
        from ctypes import wintypes

        class MONITORINFO(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD),
                ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT),
                ("dwFlags", wintypes.DWORD),
            ]

        user32 = ctypes.windll.user32
        user32.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.POINTER(MONITORINFO)]
        user32.GetMonitorInfoW.restype = wintypes.BOOL
        user32.EnumDisplayMonitors.argtypes = [
            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
        user32.EnumDisplayMonitors.restype = wintypes.BOOL

        def _collect(hmon, hdc, lprc, lparam):
            info = MONITORINFO()
            info.cbSize = ctypes.sizeof(MONITORINFO)
            if user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
                rc = info.rcWork
                item = {"x": rc.left, "y": rc.top,
                        "w": rc.right - rc.left, "h": rc.bottom - rc.top}
                if item["w"] > 0 and item["h"] > 0:
                    (primary if info.dwFlags & 1 else others).append(item)
            return 1

        proc = ctypes.WINFUNCTYPE(
            ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p,
            ctypes.POINTER(wintypes.RECT), ctypes.c_void_p)(_collect)
        user32.EnumDisplayMonitors(0, 0, ctypes.cast(proc, ctypes.c_void_p), 0)
    except Exception:
        primary, others = [], []
    areas = primary + others
    if not areas:
        areas = [_fallback_work_area()]
    return [_to_logical_area(a) for a in areas]


def valid_win_rect(rect, areas=None, min_ratio=MIN_VISIBLE_RATIO):
    """窗口矩形与任一显示器工作区的交集是否达到 min_ratio（默认 25%）。

    纯函数：areas 不传才去查真实显示器，便于单元测试注入假的多屏布局。
    """
    if not isinstance(rect, dict):
        return False
    x, y = _as_int(rect.get("x")), _as_int(rect.get("y"))
    w, h = _as_int(rect.get("w")), _as_int(rect.get("h"))
    if None in (x, y, w, h) or w <= 0 or h <= 0:
        return False
    if areas is None:
        areas = screen_work_areas()
    area_total = float(w) * h
    seen = 0.0
    for raw in areas:
        a = _norm_area(raw)
        if not a:
            continue
        ix = min(x + w, a["x"] + a["w"]) - max(x, a["x"])
        iy = min(y + h, a["y"] + a["h"]) - max(y, a["y"])
        if ix > 0 and iy > 0:
            seen += ix * iy
            if seen >= area_total * min_ratio:
                return True
    return seen >= area_total * min_ratio


def sanitize_win_rect(state, areas=None):
    """清洗 settings.win：尺寸兜底，丢弃最小化哨兵坐标与屏幕外坐标。

    保存与恢复都走这里，保证不会再写出 -21333 或把窗口恢复到屏外。
    返回新 dict（可能不含 x/y，表示没有可用的位置记忆）。
    """
    src = state if isinstance(state, dict) else {}
    out = dict(src)
    w, h = _as_int(src.get("w")), _as_int(src.get("h"))
    if w is None or w < MIN_WIN_W:
        w = DEFAULT_WIN_W
    if h is None or h < MIN_WIN_H:
        h = DEFAULT_WIN_H
    out["w"], out["h"] = w, h

    x, y = _as_int(src.get("x")), _as_int(src.get("y"))
    keep = (x is not None and y is not None
            and x > WIN_MINIMIZED_SENTINEL and y > WIN_MINIMIZED_SENTINEL)
    if keep:
        keep = valid_win_rect({"x": x, "y": y, "w": w, "h": h}, areas)
    if keep:
        out["x"], out["y"] = x, y
    else:
        out.pop("x", None)
        out.pop("y", None)
    return out


def center_win_rect(state=None, areas=None):
    """返回在主屏工作区居中的窗口矩形（尺寸沿用合法化后的值）。"""
    areas = [_norm_area(a) for a in (areas if areas is not None else screen_work_areas())]
    areas = [a for a in areas if a] or [_fallback_work_area()]
    src = state if isinstance(state, dict) else {}
    w, h = _as_int(src.get("w")), _as_int(src.get("h"))
    if w is None or w < MIN_WIN_W:
        w = DEFAULT_WIN_W
    if h is None or h < MIN_WIN_H:
        h = DEFAULT_WIN_H
    a = areas[0]
    return {
        "x": a["x"] + max(0, (a["w"] - w) // 2),
        "y": a["y"] + max(0, (a["h"] - h) // 2),
        "w": w,
        "h": h,
    }


def resolve_win_rect(state=None, areas=None):
    """恢复窗口时使用的最终矩形：合法坐标原样返回，否则居中到主屏。"""
    areas = list(areas if areas is not None else screen_work_areas())
    clean = sanitize_win_rect(state, areas)
    if "x" in clean and "y" in clean:
        return clean
    centered = center_win_rect(clean, areas)
    centered["w"], centered["h"] = clean["w"], clean["h"]
    return centered


def merge_win_event(state, updated, areas=None):
    """把 moved / resized 事件合并进窗口记忆（保存侧专用纯函数）。

    - 最小化哨兵、屏幕外坐标的事件被忽略，保留上一次合法位置；
    - 尺寸事件照常更新，宽高由 sanitize_win_rect 做下限兜底。
    """
    st = dict(state) if isinstance(state, dict) else {}
    incoming = {k: v for k, v in (updated or {}).items() if v is not None}
    if ("x" in incoming) != ("y" in incoming):
        incoming.pop("x", None)
        incoming.pop("y", None)
    if "x" in incoming and "y" in incoming:
        probe = {
            "x": incoming["x"], "y": incoming["y"],
            "w": incoming.get("w", st.get("w", DEFAULT_WIN_W)),
            "h": incoming.get("h", st.get("h", DEFAULT_WIN_H)),
        }
        if not valid_win_rect(probe, areas):
            incoming.pop("x", None)
            incoming.pop("y", None)
    st.update(incoming)
    return sanitize_win_rect(st, areas)


def startup_link_path():
    return os.path.join(
        os.environ.get("APPDATA", ""),
        r"Microsoft\Windows\Start Menu\Programs\Startup",
        "ThunderHub.lnk",
    )


def get_autostart():
    return os.path.exists(startup_link_path())


def set_autostart(enable):
    lnk = startup_link_path()
    legacy = os.path.join(os.path.dirname(lnk), "BATHub.lnk")
    if not enable:
        for p in (lnk, legacy):
            try:
                os.remove(p)
            except OSError:
                pass
        return
    # 探测无窗口解释器：pyw 启动器 > pythonw > 当前解释器
    pyw = shutil.which("pyw.exe") or shutil.which("pythonw.exe") or sys.executable
    server = os.path.join(ROOT, "server.py")
    args = "-3 " if os.path.basename(pyw).lower() == "pyw.exe" else ""
    args += f'"{server}"'
    ps = (
        "$ws = New-Object -ComObject WScript.Shell\n"
        f"$sc = $ws.CreateShortcut(\"{lnk}\")\n"
        f"$sc.TargetPath = \"{pyw}\"\n"
        f"$sc.Arguments = '{args}'\n"
        f"$sc.WorkingDirectory = \"{ROOT}\"\n"
        "$sc.WindowStyle = 7\n"
        "$sc.Save()\n"
    )
    enc = base64.b64encode(ps.encode("utf-16-le")).decode("ascii")
    subprocess.run(
        ["powershell", "-NoProfile", "-EncodedCommand", enc],
        creationflags=subprocess.CREATE_NO_WINDOW, timeout=20, check=False,
    )


def icon_cache_path(path):
    key = hashlib.md5(path.encode("utf-8")).hexdigest()
    return os.path.join(ICON_DIR, key + ".png")


def extract_icon(path):
    """Extract exe/lnk icon via PowerShell. Returns cache file path or None."""
    cache = icon_cache_path(path)
    if os.path.exists(cache):
        return cache
    low = path.lower()
    if not low.endswith((".exe", ".lnk")) or not os.path.exists(path):
        return None
    ps1 = os.path.join(ROOT, "icons.ps1")
    if not os.path.exists(ps1):
        return None
    b64 = base64.b64encode(path.encode("utf-8")).decode("ascii")
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
             "-File", ps1, b64, cache],
            creationflags=subprocess.CREATE_NO_WINDOW,
            timeout=20, check=False,
        )
    except Exception:
        return None
    return cache if os.path.exists(cache) else None


def launch(path):
    low = path.lower()
    if low.startswith(("http://", "https://")):
        webbrowser.open(path)
        return
    ext = os.path.splitext(low)[1]
    if ext == ".ps1":
        # os.startfile 会用编辑器打开 ps1 而不是执行
        subprocess.Popen(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", path],
            creationflags=subprocess.CREATE_NEW_CONSOLE,
        )
    elif ext == ".vbs":
        subprocess.Popen(["wscript.exe", path])
    else:
        os.startfile(path)  # noqa: S606 - local user launcher


def browse_file():
    import tkinter as tk
    from tkinter import filedialog
    r = tk.Tk()
    r.withdraw()
    r.attributes("-topmost", True)
    p = filedialog.askopenfilename(
        title="选择要收藏的程序或脚本",
        filetypes=[("可启动文件", "*.exe *.bat *.cmd *.ps1 *.lnk"),
                   ("所有文件", "*.*")],
    )
    r.destroy()
    return p or ""


class Handler(BaseHTTPRequestHandler):
    server_version = "BATHub/1.0"

    def log_message(self, *args):
        pass

    def _send(self, body, ctype="application/json; charset=utf-8", code=200):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _json(self, obj, code=200):
        self._send(json.dumps(obj, ensure_ascii=False), code=code)

    def _body(self):
        n = int(self.headers.get("Content-Length", 0))
        if not n:
            return {}
        try:
            return json.loads(self.rfile.read(n).decode("utf-8"))
        except Exception:
            return {}

    def do_GET(self):
        u = urlparse(self.path)
        path = u.path
        if path == "/api/items":
            return self._json(load_items())
        if path == "/api/cats":
            return self._json(load_data()["cats"])
        if path == "/api/settings":
            s = load_settings()
            s["autostart"] = get_autostart()
            return self._json(s)
        if path == "/api/icon":
            p = parse_qs(u.query).get("path", [""])[0]
            cache = extract_icon(p) if p else None
            if cache:
                with open(cache, "rb") as f:
                    return self._send(f.read(), "image/png")
            return self._json({"ok": False}, 404)
        if path == "/api/tray":
            return self._json({"tray": TRAY_AVAILABLE})
        if path == "/api/shutdown":
            self._json({"ok": True})
            os._exit(0)
        # 新版「聚焦」界面（实验）：/spotlight 提供 spotlight/ 下的静态资源
        # 末尾斜杠必须保留：页面里的 css/js 是相对路径，少了斜杠会解析到站点根目录；
        # 查询串也要带上，否则主窗口的 ?inapp=1 会在 302 里被丢掉
        if path == "/spotlight":
            self.send_response(302)
            self.send_header("Location", "/spotlight/" + (("?" + u.query) if u.query else ""))
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if path == "/spotlight/":
            path = "/spotlight/index.html"
        if path.startswith("/spotlight/"):
            rel = path[len("/spotlight/"):]
            fp = os.path.normpath(os.path.join(SPOTLIGHT_DIR, rel))
            if not fp.startswith(SPOTLIGHT_DIR + os.sep) or not os.path.isfile(fp):
                return self._json({"ok": False}, 404)
            ctype = mimetypes.guess_type(fp)[0] or "application/octet-stream"
            with open(fp, "rb") as f:
                return self._send(
                    f.read(),
                    ctype + ("; charset=utf-8"
                             if ctype.startswith("text/") or
                             ctype in ("application/javascript", "image/svg+xml") else ""))
        # static
        if path == "/":
            path = "/index.html"
        fp = os.path.normpath(os.path.join(APP_DIR, path.lstrip("/")))
        if not fp.startswith(APP_DIR) or not os.path.isfile(fp):
            return self._json({"ok": False}, 404)
        ctype = mimetypes.guess_type(fp)[0] or "application/octet-stream"
        with open(fp, "rb") as f:
            self._send(f.read(), ctype + ("; charset=utf-8" if ctype.startswith("text/") or ctype in ("application/javascript", "image/svg+xml") else ""))

    def do_POST(self):
        u = urlparse(self.path)
        body = self._body()
        if u.path == "/api/shutdown":
            self._json({"ok": True})
            os._exit(0)
        if u.path == "/api/detect":
            p = str(body.get("path", "")).strip()
            return self._json({"kind": detect_kind(p) if p else ""})
        if u.path == "/api/items":
            data = load_data()
            cat = body.get("cat") or "default"
            if not any(c["id"] == cat for c in data["cats"]):
                cat = "default"
            item = new_item(body.get("name", ""), body.get("path", ""), cat)
            data["items"].append(item)
            save_data(data)
            return self._json(item)
        if u.path == "/api/cats":
            data = load_data()
            cat = new_cat(body.get("name", ""))
            data["cats"].append(cat)
            save_data(data)
            return self._json(cat)
        if u.path == "/api/cats/rename":
            data = load_data()
            cid = body.get("id")
            name = str(body.get("name", "")).strip()
            if not cid or cid == "default" or not name:
                return self._json({"ok": False, "error": "invalid_name"})
            hit = False
            for c in data["cats"]:
                if c["id"] == cid and c["id"] != "default":
                    c["name"] = name
                    hit = True
            if not hit:
                return self._json({"ok": False, "error": "not_found"})
            save_data(data)
            return self._json({"ok": True})
        if u.path == "/api/cats/color":
            data = load_data()
            for c in data["cats"]:
                if c["id"] == body.get("id") and c["id"] != "default":
                    c["color"] = str(body.get("color", ""))[:24]
            save_data(data)
            return self._json({"ok": True})
        if u.path == "/api/cats/order":
            data = load_data()
            ids = [str(i) for i in body.get("ids", [])]
            order = {cid: n for n, cid in enumerate(ids)}
            # default 永远钉在最前，自定义分类按提交顺序排
            data["cats"].sort(
                key=lambda c: (c["id"] != "default",
                               order.get(c["id"], 999)))
            save_data(data)
            return self._json({"ok": True})
        if u.path == "/api/cats/delete":
            data = load_data()
            cid = body.get("id")
            if cid and cid != "default":
                data["cats"] = [c for c in data["cats"] if c["id"] != cid]
                for it in data["items"]:
                    if it.get("cat") == cid:
                        it["cat"] = "default"
                save_data(data)
            return self._json({"ok": True})
        if u.path == "/api/export":
            path = _file_dialog("save", "thunderhub-backup.json")
            if not path:
                return self._json({"ok": False, "cancelled": True})
            data = load_data()
            payload = {"app": "ThunderHub", "version": 1,
                       "items": data["items"], "cats": data["cats"]}
            try:
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(payload, f, ensure_ascii=False, indent=2)
            except OSError:
                return self._json({"ok": False, "error": "write_failed"})
            return self._json({"ok": True, "path": path})
        if u.path == "/api/import":
            path = _file_dialog("open")
            if not path:
                return self._json({"ok": False, "cancelled": True})
            try:
                with open(path, encoding="utf-8") as f:
                    payload = json.load(f)
                items = payload["items"]
                cats = payload["cats"]
                assert isinstance(items, list) and isinstance(cats, list)
            except Exception:
                return self._json({"ok": False, "error": "bad_file"})
            # 导入前自动备份当前数据
            try:
                shutil.copyfile(DATA_FILE, DATA_FILE + ".bak")
            except OSError:
                pass
            if not any(c.get("id") == "default" for c in cats):
                cats.insert(0, {"id": "default", "name": "常用"})
            save_data({"items": items, "cats": cats})
            return self._json({"ok": True,
                               "items": len(items), "cats": len(cats)})
        if u.path == "/api/settings":
            for key, value in body.items():
                if key == "autostart":
                    set_autostart(bool(value))
                elif key == "hotkey_combo":
                    if combo_to_vk(value):
                        save_setting(key, str(value).strip().lower())
                elif key in DEFAULT_SETTINGS:
                    save_setting(key, value)
            s = load_settings()
            s["autostart"] = get_autostart()
            return self._json(s)
        if u.path == "/api/set-cat":
            data = load_data()
            cid = body.get("cat") or "default"
            if not any(c["id"] == cid for c in data["cats"]):
                cid = "default"
            for it in data["items"]:
                if it["id"] == body.get("id"):
                    it["cat"] = cid
            save_data(data)
            return self._json({"ok": True})
        if u.path == "/api/order":
            order = body.get("order", [])
            items = {i["id"]: i for i in load_items()}
            save_items([items[i] for i in order if i in items])
            return self._json({"ok": True})
        if u.path == "/api/rename":
            items = load_items()
            for i in items:
                if i["id"] == body.get("id"):
                    i["name"] = body.get("name", i["name"]).strip() or i["name"]
            save_items(items)
            return self._json({"ok": True})
        if u.path == "/api/delete":
            items = [i for i in load_items() if i["id"] != body.get("id")]
            save_items(items)
            return self._json({"ok": True})
        if u.path == "/api/launch":
            for i in load_items():
                if i["id"] == body.get("id"):
                    try:
                        launch(i["path"])
                        return self._json({"ok": True})
                    except Exception as e:
                        return self._json({"ok": False, "error": str(e)}, 500)
            return self._json({"ok": False, "error": "not found"}, 404)
        if u.path == "/api/open-folder":
            for i in load_items():
                if i["id"] == body.get("id"):
                    p = i["path"]
                    if os.path.isfile(p):
                        subprocess.run(["explorer", "/select,", p], check=False)
                    else:
                        os.startfile(p if os.path.isdir(p) else os.path.dirname(p))
                    return self._json({"ok": True})
            return self._json({"ok": False}, 404)
        if u.path == "/api/browse":
            try:
                return self._json({"path": browse_file()})
            except Exception as e:
                return self._json({"ok": False, "error": str(e)}, 500)
        return self._json({"ok": False}, 404)


def open_window(url):
    for exe in ("msedge", "chrome"):
        try:
            subprocess.Popen(
                f'start "" {exe} --app={url}',
                shell=True,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            return
        except Exception:
            continue
    webbrowser.open(url)


def _hwnd():
    import ctypes
    return ctypes.windll.user32.FindWindowW(None, WIN_TITLE)


_MAIN_HWND = [0]  # 真正的主窗口句柄（WebView2 子窗口会带同名标题，FindWindowW 不可靠）


def _resolve_main_hwnd():
    """枚举本进程顶层窗口，取同名且面积最大的——那才是 WinForms 主窗口。"""
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    pid = os.getpid()
    best = [0, 0]

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def _cb(h, lp):
        p = wintypes.DWORD()
        u.GetWindowThreadProcessId(h, ctypes.byref(p))
        if p.value == pid:
            buf = ctypes.create_unicode_buffer(256)
            u.GetWindowTextW(h, buf, 256)
            if buf.value == WIN_TITLE:
                rc = wintypes.RECT()
                u.GetWindowRect(h, ctypes.byref(rc))
                area = (rc.right - rc.left) * (rc.bottom - rc.top)
                if area > best[1]:
                    best[0], best[1] = h, area
        return True

    u.EnumWindows(_cb, 0)
    return best[0]


def _hwnd_by_title(title):
    """按窗口标题在本进程内找顶层窗口（取面积最大的那个）。"""
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    pid = os.getpid()
    best = [0, 0]

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def _cb(h, lp):
        p = wintypes.DWORD()
        u.GetWindowThreadProcessId(h, ctypes.byref(p))
        if p.value == pid:
            buf = ctypes.create_unicode_buffer(256)
            u.GetWindowTextW(h, buf, 256)
            if buf.value == title:
                rc = wintypes.RECT()
                u.GetWindowRect(h, ctypes.byref(rc))
                area = (rc.right - rc.left) * (rc.bottom - rc.top)
                if area > best[1]:
                    best[0], best[1] = h, area
        return True

    u.EnumWindows(_cb, 0)
    return best[0]


def _main_hwnd():
    """优先用运行期解析出的主窗口句柄，失效就重新解析。"""
    import ctypes
    u = ctypes.windll.user32
    if _MAIN_HWND[0] and u.IsWindow(_MAIN_HWND[0]):
        return _MAIN_HWND[0]
    _MAIN_HWND[0] = _resolve_main_hwnd()
    return _MAIN_HWND[0]


def round_window_corners(hwnd, radius=14):
    """圆角窗口。

    Win11：顺便让 DWM 用系统圆角（更自然）；
    Win10：DWM 不支持，改用 SetWindowRgn 把窗口裁成圆角矩形（内容由系统裁切）。
    """
    if not hwnd:
        return False
    try:
        import ctypes
        from ctypes import wintypes
        pref = ctypes.c_int(2)  # DWMWCP_ROUND
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            wintypes.HWND(hwnd), ctypes.c_int(33),  # DWMWA_WINDOW_CORNER_PREFERENCE
            ctypes.byref(pref), ctypes.sizeof(pref))
    except Exception:
        pass
    try:
        import ctypes
        from ctypes import wintypes
        u = ctypes.windll.user32
        rc = wintypes.RECT()
        u.GetWindowRect(hwnd, ctypes.byref(rc))
        w = rc.right - rc.left
        h = rc.bottom - rc.top
        if w <= 0 or h <= 0:
            return False
        # +1 保证右/下边不被切掉 1px（GDI 右开区间）
        rgn = ctypes.windll.gdi32.CreateRoundRectRgn(
            0, 0, w + 1, h + 1, radius * 2, radius * 2)
        if not rgn:
            return False
        u.SetWindowRgn(wintypes.HWND(hwnd), rgn, True)
        return True
    except Exception:
        return False


def _foreground_window():
    """Bring the app window back from minimized/hidden state."""
    import ctypes
    h = _main_hwnd()
    if not h:
        return False
    u = ctypes.windll.user32
    u.ShowWindow(h, 9)  # SW_RESTORE
    u.SetForegroundWindow(h)
    return True


_DRAG_LOCK = threading.Lock()
_DRAG_ACTIVE = {"on": False}


class JsApi:
    """Exposed to the page as window.pywebview.api (custom title bar)."""

    def __init__(self, title=None):
        self._win = None
        self._max = False
        self._prev = None
        self._title = title or WIN_TITLE

    def _hwnd(self):
        if self._title == WIN_TITLE:
            return _main_hwnd()
        return _hwnd_by_title(self._title)

    def drag_window(self):
        """把「长按面板空白处」变成窗口拖动：后台线程跟随光标 SetWindowPos，松开左键结束。

        原先的 ReleaseCapture + PostMessageW(WM_NCLBUTTONDOWN, HTCAPTION) 让系统接管拖动，
        在本机（Win10 + WebView2）上进不了系统移动循环，表现为完全拖不动；
        改为主动轮询光标位置移动窗口，行为与系统拖动一致（松手即停，moved 事件照常落盘）。
        """
        import ctypes
        from ctypes import wintypes
        h = self._hwnd()
        if not h:
            return False
        u = ctypes.windll.user32
        with _DRAG_LOCK:
            if _DRAG_ACTIVE["on"]:
                return True  # 上一次还没松手，别起第二个线程
            _DRAG_ACTIVE["on"] = True
        u.ReleaseCapture()

        def _run():
            try:
                pt0 = wintypes.POINT()
                u.GetCursorPos(ctypes.byref(pt0))
                rc = wintypes.RECT()
                u.GetWindowRect(h, ctypes.byref(rc))
                x0, y0 = rc.left, rc.top
                swp = 0x0001 | 0x0004 | 0x0010  # NOSIZE | NOZORDER | NOACTIVATE
                deadline = time.time() + 600    # 兜底：哪怕按键状态丢了也不超 10 分钟
                while time.time() < deadline:
                    if not (u.GetAsyncKeyState(0x01) & 0x8000):  # VK_LBUTTON 松开即结束
                        break
                    pt = wintypes.POINT()
                    u.GetCursorPos(ctypes.byref(pt))
                    u.SetWindowPos(h, 0,
                                   x0 + pt.x - pt0.x, y0 + pt.y - pt0.y,
                                   0, 0, swp)
                    time.sleep(0.008)
            except Exception:
                pass
            finally:
                with _DRAG_LOCK:
                    _DRAG_ACTIVE["on"] = False

        threading.Thread(target=_run, daemon=True).start()
        return True

    def open_manager(self):
        """打开收藏管理窗口（老网格界面：分类/改名/添加/删除/排序等都在那里）。"""
        return open_manager_window()

    def minimize(self):
        import ctypes
        h = self._hwnd()
        if h:
            ctypes.windll.user32.ShowWindow(h, 6)  # SW_MINIMIZE

    def toggle_maximize(self):
        """Maximize to the work area (never covers the taskbar) / restore."""
        import ctypes
        from ctypes import wintypes
        u = ctypes.windll.user32
        h = self._hwnd()
        if not h:
            return self._max
        if self._max and self._prev:
            x, y, w, hh = self._prev
            u.MoveWindow(h, x, y, w, hh, True)
            self._max = False
        else:
            rc = wintypes.RECT()
            u.GetWindowRect(h, ctypes.byref(rc))
            self._prev = (rc.left, rc.top, rc.right - rc.left, rc.bottom - rc.top)
            wa = wintypes.RECT()
            u.SystemParametersInfoW(0x0030, 0, ctypes.byref(wa), 0)  # SPI_GETWORKAREA
            u.MoveWindow(h, wa.left, wa.top,
                         wa.right - wa.left, wa.bottom - wa.top, True)
            self._max = True
        return self._max

    def hide_window(self):
        if self._win:
            try:
                self._win.hide()
            except Exception:
                pass


_HOTKEY_MODS = {
    "alt": 0x0001, "ctrl": 0x0002, "control": 0x0002,
    "shift": 0x0004, "win": 0x0008,
}
_HOTKEY_SPECIAL = {
    "space": 0x20, "tab": 0x09, "enter": 0x0D, "esc": 0x1B,
    "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27,
    "backspace": 0x08, "delete": 0x2E, "home": 0x24, "end": 0x23,
    "pageup": 0x21, "pagedown": 0x22,
}


def combo_to_vk(combo):
    """'ctrl+shift+k' -> (mods, vk) or None."""
    parts = [p.strip().lower() for p in str(combo).split("+") if p.strip()]
    mods, key = 0, None
    for p in parts:
        if p in _HOTKEY_MODS:
            mods |= _HOTKEY_MODS[p]
        else:
            key = p
    if not key or not mods:
        return None
    if len(key) == 1 and key.isalnum():
        vk = ord(key.upper())
    elif key in _HOTKEY_SPECIAL:
        vk = _HOTKEY_SPECIAL[key]
    else:
        m = re.fullmatch(r"f([1-9]|1[0-2])", key)
        if not m:
            return None
        vk = 0x70 + int(m.group(1)) - 1
    return mods | 0x4000, vk  # 0x4000 = MOD_NOREPEAT


def start_hotkey(toggle, combo="alt+d"):
    """Global hotkey toggles the window. Runs its own message loop."""
    import ctypes
    from ctypes import wintypes

    parsed = combo_to_vk(combo) or combo_to_vk("alt+d")

    def _loop():
        u = ctypes.windll.user32
        mods, vk = parsed
        if not u.RegisterHotKey(None, 1, mods, vk):
            return  # 热键被占用就静默放弃
        msg = wintypes.MSG()
        while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == 0x0312:  # WM_HOTKEY
                try:
                    toggle()
                except Exception:
                    pass

    threading.Thread(target=_loop, daemon=True).start()


_last_toggle = [0.0]


def _force_foreground(u, h):
    """把窗口提到最前（AttachThreadInput 绕过 Windows 前台锁定）。"""
    import ctypes
    k32 = ctypes.windll.kernel32
    fg = u.GetForegroundWindow()
    cur_tid = k32.GetCurrentThreadId()
    fg_tid = u.GetWindowThreadProcessId(fg, None) if fg else 0
    attached = False
    if fg_tid and fg_tid != cur_tid:
        attached = bool(u.AttachThreadInput(cur_tid, fg_tid, True))
    u.ShowWindow(h, 9)      # SW_RESTORE
    u.BringWindowToTop(h)
    u.SetForegroundWindow(h)
    u.SetActiveWindow(h)
    u.SetFocus(h)
    if attached:
        u.AttachThreadInput(cur_tid, fg_tid, False)


def toggle_window():
    """切换窗口显隐。返回 True 表示这次是「呼出/提到最前」，False 表示隐藏或无窗口。"""
    import ctypes
    u = ctypes.windll.user32
    h = _main_hwnd()
    if not h:
        return False
    # 防抖：300ms 内的重复触发直接忽略
    now = time.time()
    if now - _last_toggle[0] < 0.3:
        return False
    _last_toggle[0] = now

    visible = u.IsWindowVisible(h) and not u.IsIconic(h)
    if visible and u.GetForegroundWindow() == h:
        u.ShowWindow(h, 0)  # 在前台 → 隐藏
        return False
    # 不可见，或可见但被其它窗口盖住 → 提到最前
    _force_foreground(u, h)
    return True


def notify_window_shown(win):
    """窗口被呼出后通知前端就绪。

    「聚焦」界面（/spotlight）用 __spotlight.open() 直接把面板打开；
    老网格界面（/）用 __bathubOnShow() 聚焦搜索框。
    """
    try:
        win.evaluate_js(
            "(window.__spotlight && window.__spotlight.open)"
            " ? window.__spotlight.open()"
            " : (window.__bathubOnShow && window.__bathubOnShow())")
    except Exception:
        pass


def _load_logo_image():
    """图标源：优先 app.ico（成品图标文件），再 ico.png，最后 logo.png。"""
    if not TRAY_AVAILABLE:
        return None, None
    p = os.path.join(ROOT, "app.ico")
    if os.path.exists(p):
        try:
            return Image.open(p).convert("RGBA"), p
        except Exception:
            pass
    for name in ("ico.png", "logo.png"):
        p = os.path.join(ROOT, name)
        if os.path.exists(p):
            try:
                return Image.open(p).convert("RGBA"), p
            except Exception:
                continue
    return None, None


def make_tray_image():
    logo, _ = _load_logo_image()
    if logo:
        img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        lg = logo.copy()
        lg.thumbnail((62, 62), Image.LANCZOS)
        img.paste(lg, ((64 - lg.width) // 2, (64 - lg.height) // 2), lg)
        return img
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([3, 3, 60, 60], radius=13,
                        fill="#f6f1e6", outline="#1b1712", width=4)
    try:
        f = ImageFont.truetype("arialbd.ttf", 34)
    except Exception:
        f = ImageFont.load_default()
    d.text((30, 32), "T", font=f, fill="#1b1712", anchor="mm")
    d.ellipse([42, 9, 54, 21], fill="#d2401e")
    return img


def ensure_app_icon():
    """用品牌 logo 生成多尺寸 .ico：每个尺寸都从原图直接 LANCZOS 缩放，保证清晰度。"""
    if not TRAY_AVAILABLE:
        return None
    ico = os.path.join(ICON_DIR, "thunderhub.ico")
    logo, src = _load_logo_image()
    if logo:
        if os.path.exists(ico) and os.path.getmtime(ico) >= os.path.getmtime(src):
            return ico
        # 裁掉透明边距，内容撑满（ico.png 本身就是完整图标设计，不留边）
        bbox = logo.getchannel("A").getbbox()
        if bbox:
            logo = logo.crop(bbox)
        sizes = [16, 24, 32, 48, 64, 128, 256]
        frames = []
        for s in sizes:
            frames.append(logo.resize((s, s), Image.LANCZOS))
        frames[-1].save(ico, format="ICO", append_images=frames[:-1])
        return ico
    # 兜底：纸底 T 贴纸
    if os.path.exists(ico):
        return ico
    img = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([14, 14, 242, 242], radius=52,
                        fill="#f6f1e6", outline="#1b1712", width=16)
    try:
        f = ImageFont.truetype("arialbd.ttf", 138)
    except Exception:
        f = ImageFont.load_default()
    d.text((120, 128), "T", font=f, fill="#1b1712", anchor="mm")
    d.ellipse([168, 36, 218, 88], fill="#d2401e")
    img.save(ico, sizes=[(16, 16), (24, 24), (32, 32), (48, 48),
                         (64, 64), (128, 128), (256, 256)])
    return ico


def apply_window_icon():
    """把任务栏/窗口图标从 Python 默认换成我们的贴纸图标（WM_SETICON）。"""
    import ctypes

    def _work():
        ico = ensure_app_icon()
        if not ico:
            return
        u = ctypes.windll.user32
        for _ in range(30):  # 等窗口出现，最多 15s
            h = _main_hwnd()
            if h:
                # 关键：按系统实际需要的精确尺寸加载对应帧，避免 Windows 用低质量算法现场缩放
                sm_x = u.GetSystemMetrics(49)  # SM_CXSMICON
                sm_y = u.GetSystemMetrics(50)  # SM_CYSMICON
                bg_x = u.GetSystemMetrics(11)  # SM_CXICON
                bg_y = u.GetSystemMetrics(12)  # SM_CYICON
                h_small = u.LoadImageW(None, ico, 1, sm_x, sm_y, 0x0010)
                h_big = u.LoadImageW(None, ico, 1, bg_x, bg_y, 0x0010)
                if h_small:
                    u.SendMessageW(h, 0x0080, 0, h_small)  # WM_SETICON small
                if h_big:
                    u.SendMessageW(h, 0x0080, 1, h_big)    # WM_SETICON big
                return
            time.sleep(0.5)

    threading.Thread(target=_work, daemon=True).start()


def _file_dialog(kind, default_name=""):
    """系统原生文件对话框（tkinter），取消或无环境返回 None。"""
    try:
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        if kind == "save":
            p = filedialog.asksaveasfilename(
                parent=root, defaultextension=".json",
                initialfile=default_name,
                filetypes=[("JSON", "*.json")],
                title="导出数据 / Export data")
        else:
            p = filedialog.askopenfilename(
                parent=root, filetypes=[("JSON", "*.json")],
                title="导入数据 / Import data")
        root.destroy()
        return p or None
    except Exception:
        return None


def start_tray(on_open, on_quit=None):
    quit_cb = on_quit or (lambda: os._exit(0))
    open_lbl, quit_lbl = TRAY_TEXT.get(
        load_settings().get("lang", "zh"), TRAY_TEXT["zh"])
    icon = pystray.Icon(
        "thunderhub", make_tray_image(), WIN_TITLE,
        menu=pystray.Menu(
            pystray.MenuItem(open_lbl, lambda *a: on_open(), default=True),
            pystray.MenuItem(quit_lbl, lambda *a: quit_cb()),
        ),
    )
    threading.Thread(target=icon.run, daemon=True).start()


def _probe_existing():
    """已有实例在跑则返回其端口，否则 None。"""
    for p in range(PORT, PORT + 10):
        try:
            with urllib.request.urlopen(
                    f"http://127.0.0.1:{p}/api/settings", timeout=0.4) as r:
                if r.status == 200:
                    return p
        except Exception:
            continue
    return None


def _bind_server():
    """47120 起递增尝试绑定端口，返回 (server, port) 或 (None, None)。"""
    for p in range(PORT, PORT + 10):
        try:
            return ThreadingHTTPServer(("127.0.0.1", p), Handler), p
        except OSError:
            continue
    return None, None


def _run_browser_fallback(url):
    if TRAY_AVAILABLE:
        start_tray(lambda: open_window(url))
    open_window(url)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass


def main():
    # 任务栏独立应用身份：不挂到 python.exe 的图标下
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ThunderHub.App")
    except Exception:
        pass

    # 已有实例：只唤醒窗口，绝不开第二个
    existing = _probe_existing()
    if existing is not None:
        if WEBVIEW_AVAILABLE and _foreground_window():
            return
        open_window(f"http://127.0.0.1:{existing}/spotlight?inapp=1")
        return

    srv, port = _bind_server()
    if srv is None:
        return  # 端口全被占，放弃
    # 主窗口直接加载「聚焦」界面（老网格界面仍保留在 / 上，供回归测试与回退）
    url = f"http://127.0.0.1:{port}/spotlight?inapp=1"
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    if WEBVIEW_AVAILABLE:
        try:
            _run_webview(url)
        except Exception:
            # WebView2 运行时缺失等异常：回退浏览器窗口
            _run_browser_fallback(url)
    else:
        _run_browser_fallback(url)


MANAGER_TITLE = "Thunder·HUB 收藏管理"
_MANAGER = {"win": None, "url": None}


def open_manager_window():
    """管理窗口：加载老网格界面（分类 / 改名 / 添加 / 删除 / 排序 / 设置）。"""
    url = _MANAGER.get("url")
    if not url:
        return False
    win = _MANAGER.get("win")
    if win is not None:
        try:
            win.show()
            win.restore()
            return True
        except Exception:
            _MANAGER["win"] = None
    try:
        api = JsApi(MANAGER_TITLE)
        w = webview.create_window(
            MANAGER_TITLE, url,
            width=1080, height=760, min_size=(760, 480), js_api=api)
        api._win = w
        _MANAGER["win"] = w
        try:
            w.events.loaded += lambda: round_window_corners(_hwnd_by_title(MANAGER_TITLE))
        except Exception:
            pass
        return True
    except Exception:
        return False


def _run_webview(url):
    settings = load_settings()
    win_state = settings.get("win") or {}
    initial = sanitize_win_rect(win_state)   # 尺寸兜底，并丢弃最小化哨兵/屏外坐标
    w, h = initial["w"], initial["h"]
    # 主窗口现在就是「聚焦」面板本身，尺寸收在启动器该有的范围内
    w, h = max(680, min(w, 880)), max(520, min(h, 680))
    api = JsApi()
    win = webview.create_window(
        WIN_TITLE, url,
        width=w, height=h,
        min_size=(760, 480),
        frameless=True, easy_drag=False, js_api=api,
        hidden=bool(settings.get("start_hidden")),
    )
    api._win = win
    _MANAGER["url"] = url.replace("/spotlight?inapp=1", "/")
    try:
        win.events.loaded += lambda: round_window_corners(_main_hwnd())
    except Exception:
        pass

    # 位置在启动后再恢复（create_window 传 x/y 会把窗口挤成细条）；
    # 坐标不合法（最小化哨兵 / 屏幕外 / 显示器已拔掉）时居中到主屏。
    target = resolve_win_rect(win_state)

    def _restore_pos():
        try:
            win.move(int(target["x"]), int(target["y"]))
        except Exception:
            pass
    win.events.loaded += _restore_pos

    # 窗口尺寸 / 位置记忆（0.8s 防抖）
    _save_timer = [None]
    # 防抖窗口内可能有 moved + resized 多个事件，必须在内存里累积，
    # 否则后一个事件从磁盘重读会丢掉前一个事件刚拿到的坐标/尺寸。
    _win_cache = {"state": sanitize_win_rect(win_state)}

    def _schedule_save(**kw):
        # 保存侧统一走 merge_win_event：过滤最小化哨兵与屏外坐标，宽高走下限规则
        _win_cache["state"] = merge_win_event(_win_cache["state"], kw)
        st = dict(_win_cache["state"])

        def _do():
            data = load_data()
            data.setdefault("settings", {})["win"] = st
            save_data(data)

        if _save_timer[0]:
            _save_timer[0].cancel()
        t = threading.Timer(0.8, _do)
        t.daemon = True
        t.start()
        _save_timer[0] = t

    win.events.resized += lambda w_, h_: (
        _schedule_save(w=w_, h=h_) if (w_ >= 500 and h_ >= 400) else None)
    win.events.moved += lambda x, y: _schedule_save(x=x, y=y)
    win.events.resized += lambda w_, h_: round_window_corners(_main_hwnd())

    # 启动后解析并锁定真正的主窗口句柄
    win.events.loaded += lambda: _main_hwnd()

    def _setup_dnd():
        """Register a DOM drop listener so pywebview delivers real file paths."""
        def on_drop(event):
            try:
                files = (event.get("dataTransfer") or {}).get("files") or []
                paths = [f.get("pywebviewFullPath") for f in files
                         if f.get("pywebviewFullPath")]
                if not paths:
                    return
                # 只送路径，目标分类由前端按当前选中的分类决定
                payload = json.dumps(paths, ensure_ascii=False)
                win.evaluate_js(
                    "window.__bathubDropPaths && window.__bathubDropPaths(" + payload + ")")
            except Exception:
                pass
        try:
            win.dom.get_element("body").on("drop", on_drop)
        except Exception:
            pass

    win.events.loaded += _setup_dnd
    if TRAY_AVAILABLE:
        def reopen():
            try:
                win.show()
                win.restore()
            except Exception:
                pass
            _foreground_window()
            notify_window_shown(win)

        def _on_closing():
            # 关闭窗口：默认隐藏到托盘；设置里可改为直接退出
            if load_settings().get("close_action") == "quit":
                try:
                    win.destroy()
                except Exception:
                    pass
                return True
            try:
                win.hide()
            except Exception:
                pass
            return False

        win.events.closing += _on_closing

        def quit_app():
            try:
                win.destroy()
            except Exception:
                pass
            os._exit(0)

        start_tray(reopen, quit_app)
    if settings.get("hotkey", True):
        def on_hotkey():
            # 只有「呼出」才通知前端就绪；隐藏时不打断用户
            if toggle_window():
                notify_window_shown(win)

        start_hotkey(on_hotkey, settings.get("hotkey_combo", "alt+d"))
    apply_window_icon()
    webview.start(storage_path=os.path.join(ROOT, ".webview2"))


if __name__ == "__main__":
    main()
