#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ThunderHub API / 纯函数层验收补充（t6 收尾覆盖）。

目的：把 t5 报告中「无法自动验证」里可以在 HTTP API 或纯函数层覆盖的逻辑
补上自动化，不再依赖浏览器：

  - /api/export 与 /api/import 往返（备份/恢复/.bak/坏文件/取消/缺 default）
  - /api/set-cat 归类、未知分类回落、未知条目
  - /api/cats/delete 删除分类后的条目迁移、default 保护
  - /api/cats/order、/api/cats/color、/api/cats/rename、/api/order
  - /api/settings 持久化（重启 server 后仍在）与非法热键组合拒绝
  - combo_to_vk 纯函数解析（alt+d / ctrl+shift+k / f1-f12 / 空格 / 方向键 / 非法）
  - 错误响应的 HTTP 状态码（404/500）
  - icon_cache_path / default_item_name / detect_kind 纯函数

所有读写都在 %TEMP%\\thunderhub-api-* 临时副本中执行；仓库源码与数据文件不动。
系统文件对话框无法无头操作，测试进程通过 monkeypatch `_file_dialog` 提供保存/打开路径
（仅替换对话框本体，服务端导入/导出逻辑与前端调用链保持真实）。

用法（项目根目录）：
    python tests/api_acceptance.py
"""
import hashlib
import importlib.util
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import traceback
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[1]
EVID = ROOT / "docs" / "qa" / "evidence"

TRACKED = [
    "server.py", "requirements.txt", "README.md", "README_EN.md", "LICENSE",
    "app/app.js", "app/index.html", "app/style.css",
    "docs/qa/acceptance-criteria.md",
]


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest().upper()


def snapshot_repo():
    return {rel: (sha256(ROOT / rel) if (ROOT / rel).exists() else "<missing>") for rel in TRACKED}


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class ApiInstance:
    def __init__(self):
        self.dir = Path(tempfile.mkdtemp(prefix="thunderhub-api-"))
        shutil.copytree(ROOT / "app", self.dir / "app")
        shutil.copy2(ROOT / "server.py", self.dir / "server.py")
        shutil.copy2(ROOT / "icons.ps1", self.dir / "icons.ps1")
        self.port = _free_port()
        self.base = "http://127.0.0.1:%d/" % self.port
        self.proc = None
        self.probe = self.dir / "probe.bat"
        self.probe.write_text("@echo off\r\necho ok\r\n", encoding="ascii")
        self.txt = self.dir / "readme.txt"
        self.txt.write_text("probe", encoding="utf-8")
        self.seed = {
            "items": [
                {"id": "i1", "name": "探针脚本", "path": str(self.probe),
                 "kind": "script", "cat": "c1", "added": 1700000000},
                {"id": "i2", "name": "Windows 文件夹", "path": "C:\\Windows",
                 "kind": "folder", "cat": "c1", "added": 1700000001},
                {"id": "i3", "name": "示例网址", "path": "https://example.com",
                 "kind": "link", "cat": "c2", "added": 1700000002},
            ],
            "cats": [
                {"id": "default", "name": "常用"},
                {"id": "c1", "name": "工作"},
                {"id": "c2", "name": "AI 工具"},
            ],
            "settings": {
                "start_hidden": False, "hotkey": True, "hotkey_combo": "alt+d",
                "close_action": "hide", "lang": "zh", "onboarded": True,
            },
        }
        self.write_data(self.seed)

    def write_data(self, data):
        (self.dir / "launcher-data.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def data(self):
        return json.loads((self.dir / "launcher-data.json").read_text(encoding="utf-8"))

    def _child_code(self):
        return (
            "import os, sys, json\n"
            "sys.path.insert(0, os.getcwd())\n"
            "import server\n"
            "DLG = os.path.join(os.getcwd(), '_dlg.json')\n"
            "def fake_dialog(kind, default_name=''):\n"
            "    try:\n"
            "        with open(DLG, encoding='utf-8') as f:\n"
            "            cfg = json.load(f)\n"
            "        if cfg.get('kind') == kind:\n"
            "            os.remove(DLG)\n"
            "            return cfg.get('path') or ''\n"
            "    except Exception:\n"
            "        pass\n"
            "    return ''\n"
            "server._file_dialog = fake_dialog\n"
            "srv = server.ThreadingHTTPServer(('127.0.0.1', %d), server.Handler)\n"
            "print('READY', flush=True)\n"
            "srv.serve_forever()\n" % self.port
        )

    def start(self):
        self.proc = subprocess.Popen(
            [sys.executable, "-c", self._child_code()], cwd=str(self.dir),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        deadline = time.time() + 30
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(self.base + "api/settings", timeout=0.5) as r:
                    if r.status == 200:
                        return
            except Exception:
                if self.proc.poll() is not None:
                    out = self.proc.stdout.read() if self.proc.stdout else ""
                    raise RuntimeError("server exited early:\n" + out)
                time.sleep(0.12)
        raise RuntimeError("server did not become ready")

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=5)
        self.proc = None

    def restart(self):
        self.stop()
        time.sleep(0.3)
        self.start()

    def cleanup(self):
        self.stop()
        shutil.rmtree(self.dir, ignore_errors=True)


def http_call(inst, path, payload=None):
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(inst.base + path.lstrip("/"), data=data, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            body = r.read().decode("utf-8", "replace")
            try:
                return r.status, json.loads(body)
            except Exception:
                return r.status, {"raw": body}
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        try:
            return e.code, json.loads(body)
        except Exception:
            return e.code, {"raw": body}


def stub_dialog(inst, kind, path):
    (inst.dir / "_dlg.json").write_text(
        json.dumps({"kind": kind, "path": str(path)}, ensure_ascii=False), encoding="utf-8")


class Checks:
    def __init__(self):
        self.rows = []

    def check(self, name, cond, detail):
        self.rows.append({"name": name, "status": "pass" if cond else "fail", "detail": detail})
        print(("PASS  " if cond else "FAIL  ") + name + ("  | " + detail if detail else ""), flush=True)
        return bool(cond)

    def eq(self, name, got, want, extra=""):
        return self.check(name, got == want, "%s got=%r want=%r" % (extra, got, want))

    def summary(self):
        n_pass = sum(1 for r in self.rows if r["status"] == "pass")
        n_fail = sum(1 for r in self.rows if r["status"] == "fail")
        return n_pass, n_fail


def load_temp_server(inst):
    spec = importlib.util.spec_from_file_location("thunderhub_server_api", inst.dir / "server.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["thunderhub_server_api"] = mod
    spec.loader.exec_module(mod)
    return mod


def run(inst, C):
    # ------------------------------------------------------------ 导出/导入
    inst.write_data(inst.seed)
    export_path = inst.dir / "export.json"
    stub_dialog(inst, "save", export_path)
    st, body = http_call(inst, "/api/export", {})
    payload = json.loads(export_path.read_text(encoding="utf-8")) if export_path.exists() else {}
    C.check("export.export_ok", st == 200 and body.get("ok") is True and export_path.exists(),
            "status=%s body=%r exists=%s" % (st, body, export_path.exists()))
    C.eq("export.payload_app", payload.get("app"), "ThunderHub")
    C.eq("export.payload_version", payload.get("version"), 1)
    C.check("export.payload_items", payload.get("items") == inst.seed["items"],
            "items=%r" % (payload.get("items"),))
    C.check("export.payload_cats", payload.get("cats") == inst.seed["cats"],
            "cats=%r" % (payload.get("cats"),))

    # 导入往返：先加一条卡片/分类制造差异，再导入备份
    http_call(inst, "/api/items", {"name": "临时项", "path": "C:\\Windows", "cat": "default"})
    http_call(inst, "/api/cats", {"name": "临时分类"})
    pre_import = inst.data()
    stub_dialog(inst, "open", export_path)
    st, body = http_call(inst, "/api/import", {})
    after = inst.data()
    bak_path = inst.dir / "launcher-data.json.bak"
    bak = json.loads(bak_path.read_text(encoding="utf-8")) if bak_path.exists() else {}
    C.check("import.roundtrip_ok", st == 200 and body.get("ok") is True
            and after["items"] == payload["items"] and after["cats"] == payload["cats"],
            "status=%s body=%r" % (st, body))
    C.check("import.bak_is_pre_import", bak == pre_import,
            "bak_items=%r pre_items=%r" % (len(bak.get("items", [])), len(pre_import["items"])))
    inst.restart()
    st_items, items = http_call(inst, "/api/items")
    st_cats, cats = http_call(inst, "/api/cats")
    C.check("import.persist_after_restart", st_items == 200 and st_cats == 200
            and items == payload["items"] and cats == payload["cats"],
            "items=%d cats=%d" % (len(items), len(cats)))

    # 缺 default 的备份
    backup = {"app": "ThunderHub", "version": 1,
              "items": [{"id": "b1", "name": "无默认分类项", "path": "C:\\Windows",
                         "kind": "folder", "cat": "default", "added": 1}],
              "cats": [{"id": "cx", "name": "自定义"}]}
    bpath = inst.dir / "nodefault.json"
    bpath.write_text(json.dumps(backup, ensure_ascii=False), encoding="utf-8")
    stub_dialog(inst, "open", bpath)
    st, body = http_call(inst, "/api/import", {})
    st_cats, cats = http_call(inst, "/api/cats")
    C.check("import.no_default_added", st == 200 and body.get("ok") is True
            and cats[0].get("id") == "default" and cats[0].get("name") == "常用",
            "cats=%r" % (cats,))

    # 损坏 JSON
    inst.write_data(inst.seed)
    before = inst.data()
    bad = inst.dir / "bad.json"
    bad.write_text("{ not json", encoding="utf-8")
    stub_dialog(inst, "open", bad)
    st, body = http_call(inst, "/api/import", {})
    C.check("import.bad_file", st == 200 and body.get("ok") is False
            and body.get("error") == "bad_file" and inst.data() == before,
            "status=%s body=%r" % (st, body))

    # 取消打开 / 取消保存
    inst.write_data(inst.seed)
    before = inst.data()
    stub_dialog(inst, "open", "")
    st, body = http_call(inst, "/api/import", {})
    C.check("import.cancel_open", body.get("cancelled") is True and inst.data() == before,
            "body=%r" % (body,))
    missing = inst.dir / "should-not-exist.json"
    if missing.exists():
        missing.unlink()
    stub_dialog(inst, "save", "")
    st, body = http_call(inst, "/api/export", {})
    C.check("export.cancel_save", body.get("cancelled") is True and not missing.exists(),
            "body=%r exists=%s" % (body, missing.exists()))

    # ------------------------------------------------------------ set-cat / cats delete / order
    inst.write_data(inst.seed)
    st, body = http_call(inst, "/api/set-cat", {"id": "i1", "cat": "c2"})
    item = [i for i in inst.data()["items"] if i["id"] == "i1"][0]
    C.check("set_cat.move", st == 200 and body.get("ok") is True and item["cat"] == "c2",
            "item=%r" % (item,))
    http_call(inst, "/api/set-cat", {"id": "i1", "cat": "nope"})
    item = [i for i in inst.data()["items"] if i["id"] == "i1"][0]
    C.eq("set_cat.unknown_fallback_default", item["cat"], "default")
    before = inst.data()
    http_call(inst, "/api/set-cat", {"id": "missing", "cat": "c1"})
    C.check("set_cat.missing_id_noop", inst.data() == before, "")

    inst.write_data(inst.seed)
    st, body = http_call(inst, "/api/cats/delete", {"id": "c1"})
    d = inst.data()
    C.check("cats_delete.moves_items", st == 200 and all(c["id"] != "c1" for c in d["cats"])
            and all(i["cat"] == "default" for i in d["items"] if i["id"] in ("i1", "i2"))
            and len(d["items"]) == 3,
            "cats=%r items=%r" % ([c["id"] for c in d["cats"]], [(i["id"], i["cat"]) for i in d["items"]]))
    st, body = http_call(inst, "/api/cats/delete", {"id": "default"})
    C.check("cats_delete.default_protected",
            any(c["id"] == "default" for c in inst.data()["cats"]), "")
    before = inst.data()
    http_call(inst, "/api/cats/delete", {"id": "nope"})
    C.check("cats_delete.unknown_noop", inst.data() == before, "")

    inst.write_data(inst.seed)
    http_call(inst, "/api/cats/order", {"ids": ["c2", "c1"]})
    ids = [c["id"] for c in inst.data()["cats"]]
    C.eq("cats_order.order", ids, ["default", "c2", "c1"])
    http_call(inst, "/api/cats/color", {"id": "c1", "color": "#ff6a00"})
    c1 = [c for c in inst.data()["cats"] if c["id"] == "c1"][0]
    C.eq("cats_color.persist", c1.get("color"), "#ff6a00")
    inst.restart()
    C.eq("cats_order.persist_after_restart", [c["id"] for c in inst.data()["cats"]],
         ["default", "c2", "c1"])

    http_call(inst, "/api/cats/rename", {"id": "c1", "name": "Work"})
    C.eq("cats_rename.ok", [c for c in inst.data()["cats"] if c["id"] == "c1"][0]["name"], "Work")
    st, body = http_call(inst, "/api/cats/rename", {"id": "c1", "name": "  "})
    C.check("cats_rename.empty_rejected", body.get("ok") is False
            and [c for c in inst.data()["cats"] if c["id"] == "c1"][0]["name"] == "Work",
            "body=%r" % (body,))
    st, body = http_call(inst, "/api/cats/rename", {"id": "default", "name": "X"})
    C.check("cats_rename.default_rejected", body.get("ok") is False, "body=%r" % (body,))
    st, body = http_call(inst, "/api/cats/rename", {"id": "nope", "name": "X"})
    C.check("cats_rename.unknown_rejected", body.get("ok") is False, "body=%r" % (body,))

    inst.write_data(inst.seed)
    http_call(inst, "/api/order", {"order": ["i3", "i2", "i1"]})
    C.eq("items_order.order", [i["id"] for i in inst.data()["items"]], ["i3", "i2", "i1"])
    inst.restart()
    C.eq("items_order.persist_after_restart", [i["id"] for i in inst.data()["items"]],
         ["i3", "i2", "i1"])

    # ------------------------------------------------------------ settings
    inst.write_data(inst.seed)
    new_settings = {"start_hidden": True, "hotkey": False, "close_action": "quit",
                    "lang": "en", "onboarded": True, "hotkey_combo": "ctrl+shift+k"}
    st, body = http_call(inst, "/api/settings", new_settings)
    C.check("settings.write_ok", st == 200 and body.get("start_hidden") is True
            and body.get("lang") == "en" and body.get("hotkey_combo") == "ctrl+shift+k",
            "status=%s body=%r" % (st, {k: body.get(k) for k in new_settings}))
    inst.restart()
    st, body = http_call(inst, "/api/settings")
    C.check("settings.persist_after_restart", all(body.get(k) == v for k, v in new_settings.items()),
            "settings=%r" % ({k: body.get(k) for k in new_settings},))
    C.check("settings.autostart_field", isinstance(body.get("autostart"), bool),
            "autostart=%r" % (body.get("autostart"),))
    st, body = http_call(inst, "/api/settings", {"hotkey_combo": "k"})
    C.eq("settings.invalid_combo_rejected", body.get("hotkey_combo"), "ctrl+shift+k")
    st, body = http_call(inst, "/api/settings", {"hotkey_combo": "alt+space"})
    C.eq("settings.valid_combo_accepted", body.get("hotkey_combo"), "alt+space")

    # ------------------------------------------------------------ 纯函数：combo_to_vk 等
    srv = load_temp_server(inst)
    combos = [
        ("alt+d", (0x4001, ord("D"))),
        ("ctrl+shift+k", (0x4006, ord("K"))),
        ("ctrl+alt+f5", (0x4003, 0x74)),
        ("alt+space", (0x4001, 0x20)),
        ("ctrl+up", (0x4002, 0x26)),
        ("control+d", (0x4002, ord("D"))),
        ("ctrl+f12", (0x4002, 0x7B)),
        ("shift+enter", (0x4004, 0x0D)),
    ]
    for combo, want in combos:
        C.eq("combo_to_vk.%s" % combo, srv.combo_to_vk(combo), want)
    for combo in ["d", "ctrl", "ctrl+shift+??", "", "alt+"]:
        C.check("combo_to_vk.invalid.%s" % (combo or "empty"), srv.combo_to_vk(combo) is None,
                "combo_to_vk(%r)=%r" % (combo, srv.combo_to_vk(combo)))

    cache = srv.icon_cache_path("C:\\Windows\\System32\\notepad.exe")
    C.eq("icon_cache_path.md5",
         Path(cache).name,
         hashlib.md5("C:\\Windows\\System32\\notepad.exe".encode("utf-8")).hexdigest() + ".png")
    C.check("extract_icon.missing_returns_none",
            srv.extract_icon("C:\\__nope__\\none.exe") is None, "")
    C.eq("default_item_name.url_slash", srv.default_item_name("https://example.com/"), "example.com")
    C.eq("default_item_name.drive_root", srv.default_item_name("C:\\"), "C:")
    C.eq("default_item_name.folder", srv.default_item_name("C:\\Windows"), "Windows")
    for path, want in [("https://example.com/", "link"), ("C:\\Windows", "folder"),
                       ("C:\\Windows\\System32\\notepad.exe", "app"),
                       (str(inst.probe), "script"), (str(inst.txt), "file")]:
        C.eq("detect_kind.%s" % Path(path).name, srv.detect_kind(path), want)

    # ------------------------------------------------------------ HTTP 状态码
    import urllib.parse as _u
    try:
        with urllib.request.urlopen(inst.base + "api/icon?path=" + _u.quote("C:\\__nope__\\x.exe"),
                                    timeout=10) as r:
            icon_status = r.status
    except urllib.error.HTTPError as e:
        icon_status = e.code
    C.eq("http.icon_missing_404", icon_status, 404)
    st, body = http_call(inst, "/api/launch", {"id": "nope"})
    C.check("http.launch_missing_404", st == 404 and body.get("ok") is False, "status=%s body=%r" % (st, body))
    st, body = http_call(inst, "/api/nonexistent")
    C.check("http.unknown_route_404", st == 404 and body.get("ok") is False, "status=%s body=%r" % (st, body))
    st, created = http_call(inst, "/api/items", {"name": "坏路径", "path": "C:\\__nope__\\none.exe", "cat": "default"})
    st, body = http_call(inst, "/api/launch", {"id": created.get("id")})
    C.check("http.launch_bad_path_500", st == 500 and body.get("ok") is False,
            "status=%s body=%r" % (st, body))


def main():
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    t0 = time.time()
    EVID.mkdir(parents=True, exist_ok=True)
    repo_before = snapshot_repo()
    inst = ApiInstance()
    inst.start()
    C = Checks()
    err = ""
    try:
        run(inst, C)
    except Exception as exc:
        err = "%s: %s" % (type(exc).__name__, exc)
        print("ERROR", err, flush=True)
        traceback.print_exc()
    finally:
        inst.cleanup()
    repo_after = snapshot_repo()
    changed = [k for k in repo_before if repo_before[k] != repo_after.get(k)]
    n_pass, n_fail = C.summary()
    verdict = "PASS" if n_fail == 0 and not changed and not err else "FAIL"
    out = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "started_at": started,
        "duration_s": round(time.time() - t0, 1),
        "command": "python tests/api_acceptance.py",
        "checks": C.rows,
        "summary": {"total": len(C.rows), "pass": n_pass, "fail": n_fail},
        "repo_before": repo_before,
        "repo_after": repo_after,
        "repo_changed": changed,
        "error": err,
        "verdict": verdict,
    }
    (EVID / "api-results.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\nAPI/纯函数断言：%d 通过 / %d 失败 / 共 %d；仓库源码变化=%r；判定=%s"
          % (n_pass, n_fail, len(C.rows), changed, verdict))
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
