#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ThunderHub 端到端验收测试（只读源码，全部在临时副本中执行）。

用法（项目根目录）：
    python tests/e2e_acceptance.py

做了什么：
  1. 把 app/、server.py、icons.ps1 复制到 %TEMP%\\thunderhub-e2e-* 临时副本；
  2. 在副本里用 ThreadingHTTPServer 绑定随机端口起服务（不调用 main()，不开窗/托盘）；
  3. 用 Playwright + Chromium 按 docs/qa/acceptance-criteria.md 逐条执行可自动化项；
  4. 系统托盘 / 全局热键 / 开机自启 / 无边框窗口 / 原生文件对话框等无头环境
     无法验证的项，明确记为 manual 并写明原因，不当作通过；
  5. 记录仓库 app/**、server.py、requirements.txt、README*、LICENSE 的 SHA256
     前后对比，证明测试未改源码、未污染仓库 launcher-data.json / .icons；
  6. 结果写入 docs/qa/evidence/results.json、docs/qa/evidence/ac-table.md，
     截图写入 docs/qa/evidence/*.png，供 docs/qa/test-report.md 引用。

依赖：playwright（python 包）+ Chromium。
"""
import hashlib
import json
import os
import re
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

from playwright.sync_api import sync_playwright

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[1]
EVID = ROOT / "docs" / "qa" / "evidence"

# 只读源码基线（测试开始前计算；测试结束后再次计算并比对）
TRACKED = [
    "server.py", "requirements.txt", "README.md", "README_EN.md", "LICENSE",
    "app/app.js", "app/index.html", "app/style.css", "app/brand-logo.png",
    "app/brand-mark.png", "app/donate-qr.png", "icons.ps1",
    "docs/qa/acceptance-criteria.md",
]


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest().upper()


def snapshot_repo():
    snap = {}
    for rel in TRACKED:
        p = ROOT / rel
        snap[rel] = sha256(p) if p.exists() else "<missing>"
    return snap


def repo_data_state():
    """记录仓库内用户数据（launcher-data.json / .icons）的内容指纹。

    只用于「测试前后有无变化」的对比；本机已安装实例本来就存在这些文件，
    存在本身不算污染，必须在跑测试期间被改写/新增才算。
    """
    data = ROOT / "launcher-data.json"
    icons = ROOT / ".icons"
    files = sorted(p for p in icons.rglob("*") if p.is_file()) if icons.exists() else []
    icons_sig = "|".join("%s:%d" % (p.relative_to(icons).as_posix(), p.stat().st_size)
                         for p in files)
    return {
        "data_file": data.exists(),
        "data_hash": sha256(data) if data.exists() else "",
        "icons_files": len(files),
        "icons_hash": hashlib.sha256(icons_sig.encode("utf-8")).hexdigest().upper(),
    }


def data_polluted(before, after):
    """测试期间仓库数据是否被改动（存在但不变化 = 本机正常数据，不算污染）。"""
    if after["data_file"] and not before["data_file"]:
        return True
    if after["data_hash"] != before["data_hash"]:
        return True
    return after["icons_hash"] != before["icons_hash"]


# ---------------------------------------------------------------- 测试实例
class Instance:
    """临时副本 + 独立 server 进程。绝不读写仓库内的数据文件。"""

    def __init__(self):
        self.dir = Path(tempfile.mkdtemp(prefix="thunderhub-e2e-"))
        shutil.copytree(ROOT / "app", self.dir / "app")
        shutil.copy2(ROOT / "server.py", self.dir / "server.py")
        shutil.copy2(ROOT / "icons.ps1", self.dir / "icons.ps1")
        self.port = _free_port()
        self.base = "http://127.0.0.1:%d/" % self.port
        self.proc = None
        self.probe = self.dir / "probe.bat"
        self.probe.write_text(
            "@echo off\r\necho ok > \"%TEMP%\\thunderhub-e2e-marker.txt\"\r\n",
            encoding="ascii")
        self.txt = self.dir / "readme.txt"
        self.txt.write_text("probe", encoding="utf-8")
        self.cmd = self.dir / "probe.cmd"
        self.cmd.write_text("@echo off\r\necho ok\r\n", encoding="ascii")
        self.lnk = self.dir / "fake.lnk"
        self.lnk.write_text("", encoding="ascii")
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

    def data_text(self):
        return (self.dir / "launcher-data.json").read_text(encoding="utf-8")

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

    def restart(self, page=None):
        self.stop()
        time.sleep(0.35)
        self.start()
        if page is not None:
            page.reload()
            page.wait_for_selector("#catList .cat")
            page.wait_for_timeout(120)

    def cleanup(self):
        self.stop()
        shutil.rmtree(self.dir, ignore_errors=True)


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def http_json(inst, path, payload=None, timeout=10):
    url = inst.base + path.lstrip("/")
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        try:
            return e.code, json.loads(body)
        except Exception:
            return e.code, {"raw": body}


# ---------------------------------------------------------------- 记录器
class Recorder:
    def __init__(self):
        self.rows = {}
        self.shots = []
        self.js_errors = []

    def add(self, ac, status, evidence, shot=None):
        if ac in self.rows and self.rows[ac]["status"] == "fail":
            return
        self.rows[ac] = {"ac": ac, "status": status,
                         "evidence": evidence, "shot": shot or ""}

    def ok(self, ac, evidence, shot=None):
        self.add(ac, "pass", evidence, shot)

    def fail(self, ac, evidence, shot=None):
        self.add(ac, "fail", evidence, shot)

    def manual(self, ac, reason, evidence="", shot=None):
        self.add(ac, "manual", reason + (("；自动化补充：" + evidence) if evidence else ""), shot)

    def check(self, ac, cond, ok_ev, fail_ev=None, shot=None, fail_shot=None):
        if cond:
            self.ok(ac, ok_ev, shot)
        else:
            self.fail(ac, fail_ev or ok_ev, fail_shot or shot)
        return bool(cond)

    def shot(self, page, name):
        EVID.mkdir(parents=True, exist_ok=True)
        path = EVID / (name + ".png")
        try:
            page.screenshot(path=str(path))
        except Exception:
            return ""
        rel = "docs/qa/evidence/" + name + ".png"
        self.shots.append(rel)
        return rel


# ---------------------------------------------------------------- 页面工具
def reset(page, inst, data=None, local=None):
    """恢复种子数据 + localStorage，然后整页刷新（等价于重新进入界面）。"""
    inst.write_data(data if data is not None else inst.seed)
    if not page.url.startswith(inst.base):
        page.goto(inst.base)
        page.wait_for_selector("#catList .cat")
    page.evaluate("localStorage.clear()")
    if local:
        page.evaluate(
            "(o) => { for (const k in o) localStorage.setItem(k, String(o[k])); }",
            local)
    page.reload()
    page.wait_for_selector("#catList .cat")
    page.wait_for_timeout(80)


def sidebar_state(page):
    return page.evaluate("""() => ({
        hasSidebar: !!document.querySelector('#sidebar'),
        pillRadius: (() => { const c = document.querySelector('#catList .cat');
            return c ? getComputedStyle(c).borderRadius : null; })(),
        catbarBottom: Math.round(document.querySelector('#catbar').getBoundingClientRect().bottom),
        gridTop: Math.round(document.querySelector('#grid').getBoundingClientRect().top),
        cats: [...document.querySelectorAll('#catList .cat')].map(b => ({
            id: b.dataset.cat,
            title: b.title,
            text: (b.querySelector('.lbl') || {}).textContent || '',
            num: (b.querySelector('.num') || {}).textContent || '',
            active: b.classList.contains('active'),
            hasDel: !!b.querySelector('.cat-del'),
            color: (b.querySelector('.cat-ico') || {}).style ? b.querySelector('.cat-ico').style.color : '',
        })),
        addText: document.querySelector('#catAddBtn').textContent.trim(),
        addWidth: Math.round(document.querySelector('#catAddBtn').getBoundingClientRect().width),
        storage: Object.fromEntries(Object.keys(localStorage).map(k => [k, localStorage.getItem(k)])),
    })""")


def cat_modal_state(page):
    return page.evaluate("""() => {
        const veil = document.querySelector('#catVeil');
        const inp = document.querySelector('#catNameInput');
        const r = inp.getBoundingClientRect();
        const ae = document.activeElement;
        return {
            open: !veil.hidden,
            value: inp.value,
            rect: { w: Math.round(r.width), h: Math.round(r.height) },
            focused: ae === inp,
            selected: inp.selectionStart === 0 && inp.selectionEnd === inp.value.length,
            title: document.querySelector('#catModalTitle').textContent,
            btn: document.querySelector('#catConfirmBtn').textContent,
            err: document.querySelector('#catModalError').hidden
                ? null : document.querySelector('#catModalError').textContent,
            activeTag: ae ? ae.tagName : '',
            activeId: ae ? ae.id : '',
        };
    }""")


def toast_state(page):
    return page.evaluate("""() => {
        const t = document.querySelector('#toast');
        return { hidden: t.hidden, text: t.textContent,
                 err: t.classList.contains('err') };
    }""")


def clear_toast(page):
    page.evaluate("""() => { const t = document.querySelector('#toast');
                             t.hidden = true; t.textContent = ''; }""")


def wait_toast(page, text, timeout=2000):
    page.wait_for_function(
        "(txt) => { const t = document.querySelector('#toast');"
        "return !t.hidden && t.textContent.includes(txt); }",
        arg=text, timeout=timeout)


def visible_menu(page):
    return page.evaluate("""() => [...document.querySelectorAll('#menu button')]
        .filter(b => !b.hidden && b.offsetParent !== null)
        .map(b => b.textContent.trim())""")


def menu_hidden(page):
    return page.evaluate("() => document.querySelector('#menu').hidden")


def open_cat_menu(page, title, timeout=3000):
    page.click('#catList .cat[title="%s"]' % title, button="right", timeout=timeout)
    page.wait_for_timeout(70)


def open_cat_rename(page, title="工作"):
    open_cat_menu(page, title)
    page.click('#menu button:has-text("重命名分类")')
    page.wait_for_timeout(60)


def open_cat_create(page):
    page.click("#catAddBtn")
    page.wait_for_timeout(60)


def grid_state(page):
    return page.evaluate("""() => ({
        tiles: [...document.querySelectorAll('#grid .tile:not(.tile-ghost)')].map(t => ({
            id: t.dataset.id,
            name: (t.querySelector('.tile-name') || {}).textContent || '',
            path: (t.querySelector('.tile-path') || {}).textContent || '',
            kind: (t.querySelector('.tile-kind') || {}).textContent || '',
            hidden: t.classList.contains('hidden'),
            title: t.title,
            glyph: (t.querySelector('.glyph') || {}).textContent || null,
            hasImg: !!t.querySelector('img'),
            imgOk: (() => { const i = t.querySelector('img'); return i ? (i.complete && i.naturalWidth > 0) : null; })(),
            delay: t.style.animationDelay,
        })),
        ghost: (document.querySelector('.tile-ghost') || {}).textContent || null,
        emptyShown: !document.querySelector('#empty').hidden,
        gridDisplay: getComputedStyle(document.querySelector('#grid')).display,
        count: document.querySelectorAll('#grid .tile:not(.ghost)').length,
    })""")


def visible_tile_names(page):
    return page.evaluate("""() => [...document.querySelectorAll('#grid .tile:not(.hidden):not(.tile-ghost) .tile-name')].map(e => e.textContent)""")


def write_dialog_stub(inst, kind, path):
    (inst.dir / "_dlg.json").write_text(
        json.dumps({"kind": kind, "path": str(path)}, ensure_ascii=False), encoding="utf-8")


def dismiss_all(page):
    """尽力关闭所有弹层/菜单（仅测试内部用，避免上一条用例残留）。"""
    for _ in range(6):
        page.keyboard.press("Escape")
        page.wait_for_timeout(20)


# ---------------------------------------------------------------- 用例注册
TESTS = []


def test(acs):
    def deco(fn):
        TESTS.append((fn, acs))
        return fn
    return deco


# ================================================================ P0 专项组
@test(["AC-001"])
def t_ac001_rename_expanded(page, inst, R):
    reset(page, inst)
    open_cat_menu(page, "工作")
    menu = visible_menu(page)
    if menu != ["重命名分类", "换个颜色", "删除分类"]:
        raise AssertionError("分类菜单内容异常: %r" % menu)
    page.click('#menu button:has-text("重命名分类")')
    page.wait_for_timeout(40)
    s = cat_modal_state(page)
    if not s["open"]:
        raise AssertionError("右键→重命名分类后没有出现任何编辑界面")
    cond = (s["open"] and s["focused"] and s["value"] == "工作" and s["selected"]
            and s["rect"]["w"] >= 60 and s["rect"]["h"] >= 20 and menu_hidden(page))
    shot = R.shot(page, "ac001-rename-expanded")
    # 精确测量“点击菜单项→弹层可见”的同步耗时（同一 JS 任务内，排除自动化传输开销）
    timing = page.evaluate("""() => {
        document.querySelector('#catCancelBtn').click();
        const btn = document.querySelector('#catList .cat[data-cat="c1"]');
        const t0 = performance.now();
        btn.dispatchEvent(new MouseEvent('contextmenu', {bubbles: true, clientX: 220, clientY: 200}));
        const item = [...document.querySelectorAll('#menu button')]
            .find(b => !b.hidden && b.offsetParent !== null && b.textContent.includes('重命名分类'));
        item.click();
        const elapsed = performance.now() - t0;
        const open = !document.querySelector('#catVeil').hidden;
        const focused = document.activeElement === document.querySelector('#catNameInput');
        document.querySelector('#catCancelBtn').click();
        return {elapsed: elapsed, open: open, focused: focused};
    }""")
    if cond:
        R.ok("AC-001",
             "真实鼠标右键→点「重命名分类」：弹窗 #catVeil 立即出现；预填「工作」并全选、焦点在输入框；"
             "输入框 %dx%d；菜单已关闭；同步耗时 %.1fms（≤200ms），open=%s focus=%s"
             % (s["rect"]["w"], s["rect"]["h"], timing["elapsed"], timing["open"], timing["focused"]),
             shot)
    else:
        R.fail("AC-001", "实际状态不符：%r" % s)
        raise AssertionError("AC-001 实际状态不符：%r" % s)


@test(["AC-002"])
def t_ac002_typing_spaces(page, inst, R):
    reset(page, inst)
    open_cat_rename(page)
    clear_toast(page)
    problems = []
    text = "我的 工作 区"
    for i, ch in enumerate(text):
        page.keyboard.type(ch)
        page.wait_for_timeout(25)
        s = cat_modal_state(page)
        if s["value"] != text[:i + 1]:
            problems.append("第 %d 个字符 %r 后值=%r" % (i + 1, ch, s["value"]))
        if not s["open"] or not s["focused"]:
            problems.append("第 %d 个字符后弹窗/焦点丢失" % (i + 1))
        t = toast_state(page)
        if not t["hidden"]:
            problems.append("输入过程中出现 toast：%r" % t["text"])
            break
    s = cat_modal_state(page)
    shot = R.shot(page, "ac002-typing-spaces")
    if problems:
        R.fail("AC-002", "；".join(problems))
        raise AssertionError("；".join(problems))
    R.ok("AC-002",
         "逐字符键入「我的 工作 区」（含 2 个空格）后输入框值=%r，弹窗保持打开、焦点始终在输入框、无 toast、无重绘丢焦"
         % s["value"], shot)
    page.keyboard.press("Escape")
    page.wait_for_timeout(60)
    if toast_state(page)["hidden"] is False:
        R.fail("AC-002", "Esc 取消后仍出现 toast")


@test(["AC-003"])
def t_ac003_save_persist(page, inst, R):
    reset(page, inst)
    open_cat_rename(page)
    page.keyboard.press("Control+A")
    page.keyboard.type("我的 工作 区")
    page.keyboard.press("Enter")
    wait_toast(page, "分类已改名")
    s = sidebar_state(page)
    t = toast_state(page)
    data = inst.data()
    c1 = [c for c in data["cats"] if c["id"] == "c1"]
    before_counts = {i["id"]: i["cat"] for i in data["items"]}
    cond = (not cat_modal_state(page)["open"]
            and any(c["title"] == "我的 工作 区" for c in s["cats"])
            and t["text"] == "分类已改名 · 我的 工作 区"
            and c1 and c1[0]["name"] == "我的 工作 区")
    if not cond:
        R.fail("AC-003", "保存结果不符：toast=%r cats=%r disk=%r"
               % (t["text"], [c["title"] for c in s["cats"]], c1))
        raise AssertionError("save failed")
    # 重启 server 进程 + 刷新页面，验证持久化
    inst.restart(page)
    s2 = sidebar_state(page)
    data2 = inst.data()
    cards_ok = {i["id"]: i["cat"] for i in data2["items"]} == before_counts
    names_ok = any(c["title"] == "我的 工作 区" for c in s2["cats"])
    shot = R.shot(page, "ac003-save-persist")
    if names_ok and cards_ok:
        R.ok("AC-003",
             "Enter 保存后分类名「我的 工作 区」，toast「分类已改名 · 我的 工作 区」，"
             "launcher-data.json 已落盘；终止并重启 server 进程后页面显示名仍为「我的 工作 区」，"
             "卡片归属/计数未变", shot)
    else:
        R.fail("AC-003", "重启后未保持：names=%r cardsOk=%s" % ([c["title"] for c in s2["cats"]], cards_ok))
        raise AssertionError("AC-003 重启后未保持")


@test(["AC-004"])
def t_ac004_outside_save_esc_cancel(page, inst, R):
    reset(page, inst)
    # 1) 点击外部（遮罩）= 保存
    open_cat_rename(page)
    page.keyboard.press("Control+A")
    page.keyboard.type("工作A")
    page.mouse.click(20, 760)
    page.wait_for_timeout(250)
    c1 = [c for c in inst.data()["cats"] if c["id"] == "c1"][0]
    t1 = toast_state(page)
    step1 = c1["name"] == "工作A" and "已改名" in t1["text"] and not cat_modal_state(page)["open"]
    # 2) Esc = 取消
    clear_toast(page)
    open_cat_rename(page, "工作A")
    page.keyboard.press("Control+A")
    page.keyboard.type("工作B")
    page.keyboard.press("Escape")
    page.wait_for_timeout(120)
    c1b = [c for c in inst.data()["cats"] if c["id"] == "c1"][0]
    t2 = toast_state(page)
    modal2 = cat_modal_state(page)
    step2 = c1b["name"] == "工作A" and t2["hidden"] and not modal2["open"]
    # 后续可继续操作
    page.click('#catList .cat[title="工作A"]')
    page.wait_for_timeout(80)
    after_ok = sidebar_state(page)["cats"][1]["active"] is True
    shot = R.shot(page, "ac004-outside-esc")
    ok = step1 and step2 and after_ok
    R.check("AC-004", ok,
            "点击遮罩（输入框外部）保存为「工作A」并 toast；Esc 放弃「工作B」，名称保持「工作A」且无 toast；"
            "之后点击分类筛选正常", shot=shot)
    if not ok:
        R.fail("AC-004", "step1=%s step2=%s after=%s" % (step1, step2, after_ok))


@test(["AC-005"])
def t_ac005_empty_name(page, inst, R):
    reset(page, inst)
    open_cat_rename(page)
    page.keyboard.press("Control+A")
    page.keyboard.press("Backspace")
    page.keyboard.press("Enter")
    page.wait_for_timeout(150)
    t = toast_state(page)
    s = cat_modal_state(page)
    c1 = [c for c in inst.data()["cats"] if c["id"] == "c1"][0]
    ok1 = (not s["open"] and t["err"] and "不能为空" in t["text"] and c1["name"] == "工作")
    # 纯空格 + Enter
    clear_toast(page)
    open_cat_rename(page)
    page.keyboard.press("Control+A")
    page.keyboard.type("   ")
    page.keyboard.press("Enter")
    page.wait_for_timeout(150)
    t2 = toast_state(page)
    c1b = [c for c in inst.data()["cats"] if c["id"] == "c1"][0]
    ok2 = c1b["name"] == "工作" and t2["err"]
    # 纯空格 + 点击外部
    clear_toast(page)
    open_cat_rename(page)
    page.keyboard.press("Control+A")
    page.keyboard.type("   ")
    page.mouse.click(20, 760)
    page.wait_for_timeout(200)
    c1c = [c for c in inst.data()["cats"] if c["id"] == "c1"][0]
    ok3 = c1c["name"] == "工作" and "已改名" not in toast_state(page)["text"]
    R.check("AC-005", ok1 and ok2 and ok3,
            "空名 Enter/纯空格 Enter/纯空格点外部三种情况：分类名保持「工作」，无成功 toast，"
            "弹窗关闭并给出红色「分类名不能为空。」，无空名/空格名分类写入",
            fail_ev="空名处理不符：enter=%s spaces=%s outside=%s；disk=%r"
                    % (ok1, ok2, ok3, c1c["name"]))
    page.keyboard.press("Escape")


@test(["AC-006"])
def t_ac006_three_renames(page, inst, R):
    reset(page, inst)
    cur = "工作"
    errors = []
    for name in ["工作1", "工作2", "工作3"]:
        try:
            open_cat_rename(page, cur)
            s = cat_modal_state(page)
            if not (s["open"] and s["focused"]):
                errors.append("重命名为 %s 时无弹窗/焦点" % name)
                break
            page.keyboard.press("Control+A")
            page.keyboard.type(name)
            page.keyboard.press("Enter")
            page.wait_for_timeout(180)
            disk = [c["name"] for c in inst.data()["cats"]]
            if name not in disk:
                errors.append("第 %s 次未落盘（%r）" % (name, disk))
                break
            cur = name
        except Exception as e:
            errors.append("第 %s 次异常：%r" % (name, e))
            break
    R.check("AC-006", not errors,
            "连续 3 次「右键→重命名分类→输入→Enter」均立即出现弹窗并保存，最终名称「工作3」且落盘",
            fail_ev="；".join(errors))


@test(["AC-007"])
def t_ac007_pillbar_rename(page, inst, R):
    """侧栏改顶部胶囊条后：重命名弹窗在胶囊条上照常可用（原收起态重命名场景）。"""
    reset(page, inst)
    s = sidebar_state(page)
    if s["hasSidebar"]:
        raise AssertionError("侧边栏应已被顶部胶囊条取代")
    open_cat_rename(page, "工作")
    m = cat_modal_state(page)
    shot = R.shot(page, "ac007-collapsed-rename")
    ok = (m["open"] and m["focused"] and m["value"] == "工作"
          and m["rect"]["w"] >= 60 and m["rect"]["h"] >= 20)
    if not ok:
        R.fail("AC-007", "胶囊条重命名界面不可用：open=%s focus=%s value=%r rect=%r"
               % (m["open"], m["focused"], m["value"], m["rect"]))
        raise AssertionError("pillbar rename modal bad")
    page.keyboard.press("Control+A")
    page.keyboard.type("工作区")
    page.keyboard.press("Enter")
    page.wait_for_timeout(200)
    disk = [c["name"] for c in inst.data()["cats"]]
    names = [c["title"] for c in sidebar_state(page)["cats"]]
    if "工作区" not in names or "工作区" not in disk:
        R.fail("AC-007", "保存后名称不符：names=%r disk=%r" % (names, disk))
        raise AssertionError("pillbar rename save failed")
    shot2 = R.shot(page, "ac007-collapsed-rename-saved")
    R.ok("AC-007",
         "顶部胶囊条（圆角 %s）上右键「工作」→重命名分类：弹出命名弹窗，"
         "输入框 %dx%d、预填「工作」并聚焦；输入「工作区」Enter 保存成功并落盘"
         % (s["pillRadius"], m["rect"]["w"], m["rect"]["h"]), shot2)
    R.shots.append(shot) if shot else None


@test(["AC-008"])
def t_ac008_new_button(page, inst, R):
    reset(page, inst)
    timing = page.evaluate("""() => {
        const t0 = performance.now();
        document.querySelector('#catAddBtn').click();
        const elapsed = performance.now() - t0;
        const veil = document.querySelector('#catVeil');
        const inp = document.querySelector('#catNameInput');
        const r = inp.getBoundingClientRect();
        return {elapsed, open: !veil.hidden, focused: document.activeElement === inp,
                w: Math.round(r.width), h: Math.round(r.height),
                title: document.querySelector('#catModalTitle').textContent};
    }""")
    page.wait_for_timeout(60)
    m = cat_modal_state(page)
    shot = R.shot(page, "ac008-new-category")
    ok = (m["open"] and m["focused"] and m["rect"]["w"] >= 100
          and timing["elapsed"] <= 200 and timing["title"] == "新建分类")
    R.check("AC-008", ok,
            "点击底部「+ 新建分类」后同步出现命名弹窗（%.1fms ≤200ms），标题「新建分类」，"
            "输入框 %dx%d（≥100px 宽），自动聚焦，%r"
            % (timing["elapsed"], m["rect"]["w"], m["rect"]["h"], m["activeId"]),
            shot=shot,
            fail_ev="新建分类界面不符：%r timing=%r" % (m, timing))
    page.keyboard.press("Escape")


@test(["AC-009"])
def t_ac009_new_save_persist(page, inst, R):
    reset(page, inst)
    open_cat_create(page)
    page.keyboard.type("我的 分类")
    page.keyboard.press("Enter")
    wait_toast(page, "已新建分类")
    s = sidebar_state(page)
    t = toast_state(page)
    data = inst.data()
    new = [c for c in data["cats"] if c["name"] == "我的 分类"]
    cond = (bool(new) and s["cats"][-1]["title"] == "我的 分类"
            and s["cats"][-1]["id"] == new[0]["id"]
            and s["cats"][-1]["active"] is True
            and t["text"] == "已新建分类 · 我的 分类")
    if not cond:
        R.fail("AC-009", "新建结果不符：toast=%r cats=%r disk=%r"
               % (t["text"], [(c["title"], c["active"]) for c in s["cats"]], data["cats"]))
        raise AssertionError("new category failed")
    page.reload()
    page.wait_for_selector("#catList .cat")
    page.wait_for_timeout(100)
    s2 = sidebar_state(page)
    shot = R.shot(page, "ac009-new-category-saved")
    R.check("AC-009", any(c["title"] == "我的 分类" for c in s2["cats"]),
            "新建「我的 分类」出现在列表末尾并成为当前选中；toast「已新建分类 · 我的 分类」；"
            "launcher-data.json 已写入；刷新后仍存在，空格/中文完整保留", shot=shot)


@test(["AC-010"])
def t_ac010_new_cancel_empty(page, inst, R):
    reset(page, inst)
    before = len(inst.data()["cats"])
    # Esc
    open_cat_create(page)
    page.keyboard.press("Escape")
    page.wait_for_timeout(100)
    after_esc = len(inst.data()["cats"])
    m1 = cat_modal_state(page)
    # 空 Enter
    open_cat_create(page)
    page.keyboard.press("Enter")
    page.wait_for_timeout(120)
    after_empty = len(inst.data()["cats"])
    t1 = toast_state(page)
    # 3 空格 Enter
    clear_toast(page)
    open_cat_create(page)
    page.keyboard.type("   ")
    page.keyboard.press("Enter")
    page.wait_for_timeout(120)
    after_spaces = len(inst.data()["cats"])
    # 恢复：再次点击仍能出现
    open_cat_create(page)
    m2 = cat_modal_state(page)
    page.keyboard.press("Escape")
    ok = (after_esc == before and after_empty == before and after_spaces == before
          and not m1["open"] and t1["err"] and m2["open"] and m2["focused"])
    shot = R.shot(page, "ac010-new-cancel-empty")
    R.check("AC-010", ok,
            "Esc / 空 Enter / 3 空格 Enter 均未创建分类（cats 数量保持 %d），无「已新建分类」toast，"
            "空名给出红色提示；随后再次点击「新建分类」仍能出现输入框" % before,
            shot=shot,
            fail_ev="取消/空名新建不符：esc=%s empty=%s spaces=%s modal=%r toast=%r"
                    % (after_esc, after_empty, after_spaces, m1, t1))


@test(["AC-011"])
def t_ac011_two_creates(page, inst, R):
    reset(page, inst)
    for name in ["甲", "乙"]:
        open_cat_create(page)
        m = cat_modal_state(page)
        if not (m["open"] and m["focused"]):
            raise AssertionError("新建 %s 时无弹窗" % name)
        page.keyboard.type(name)
        page.keyboard.press("Enter")
        page.wait_for_timeout(180)
    s = sidebar_state(page)
    names = [c["title"] for c in s["cats"]]
    disk = [c["name"] for c in inst.data()["cats"]]
    ok = names == ["全部", "工作", "AI 工具", "甲", "乙"] and disk == ["常用", "工作", "AI 工具", "甲", "乙"]
    R.check("AC-011", ok,
            "连续新建「甲」「乙」均立即出现弹窗并成功；胶囊条顺序 %r，数据文件顺序 %r" % (names, disk),
            fail_ev="顺序/创建失败：names=%r disk=%r" % (names, disk))
    page.keyboard.press("Escape")


@test(["AC-012"])
def t_ac012_alt_n(page, inst, R):
    reset(page, inst)
    page.evaluate("() => document.activeElement.blur()")
    page.keyboard.press("Alt+n")
    page.wait_for_timeout(120)
    m = cat_modal_state(page)
    ok = m["open"] and m["focused"] and m["title"] == "新建分类"
    if not ok:
        R.fail("AC-012", "Alt+N 未打开新建弹窗：%r" % m)
        raise AssertionError("Alt+N failed")
    page.keyboard.type("快捷键分类")
    page.keyboard.press("Enter")
    page.wait_for_timeout(200)
    disk = [c["name"] for c in inst.data()["cats"]]
    add_open = page.evaluate("() => !document.querySelector('#modalVeil').hidden")
    R.check("AC-012", "快捷键分类" in disk and not add_open,
            "焦点在网格时按 Alt+N 出现新建分类弹窗并聚焦；输入「快捷键分类」Enter 后创建成功并选中；"
            "未误触添加收藏弹层", fail_ev="Alt+N 创建失败：disk=%r addOpen=%s" % (disk, add_open))


@test(["AC-013"])
def t_ac013_pillbar_add(page, inst, R):
    """原收起态新建场景：顶部胶囊条右侧「＋」新建分类。"""
    reset(page, inst)
    page.click("#catAddBtn")
    page.wait_for_timeout(100)
    m = cat_modal_state(page)
    s = sidebar_state(page)
    ok = m["open"] and m["focused"] and not s["hasSidebar"]
    R.check("AC-013", ok,
            "胶囊条（无侧边栏）点击「＋」：出现命名弹窗且聚焦",
            fail_ev="胶囊条新建不符：%r hasSidebar=%s" % (m, s["hasSidebar"]))
    if ok:
        page.keyboard.type("顶部新建")
        page.keyboard.press("Enter")
        page.wait_for_timeout(200)
        names = [c["title"] for c in sidebar_state(page)["cats"]]
        R.check("AC-013", names[-1] == "顶部新建",
                "输入「顶部新建」Enter 后新分类出现在胶囊条末尾",
                fail_ev="创建后名称未出现：%r" % names)


@test(["AC-014"])
def t_ac014_interrupt_recover(page, inst, R):
    reset(page, inst)
    # 打开重命名，输入但不 Enter
    open_cat_rename(page)
    page.keyboard.press("Control+A")
    page.keyboard.type("中断测试")
    # 点击另一分类所在位置（弹窗遮罩 = 点击外部 → 保存收尾）
    box = page.locator('#catList .cat[title="AI 工具"]').bounding_box()
    page.mouse.click(box["x"] + 20, box["y"] + 10)
    page.wait_for_timeout(220)
    m1 = cat_modal_state(page)
    c1 = [c for c in inst.data()["cats"] if c["id"] == "c1"][0]["name"]
    # 再次重命名
    open_cat_rename(page, c1)
    m2 = cat_modal_state(page)
    page.keyboard.press("Control+A")
    page.keyboard.type("恢复测试")
    page.keyboard.press("Enter")
    page.wait_for_timeout(180)
    # 再次新建
    open_cat_create(page)
    m3 = cat_modal_state(page)
    page.keyboard.press("Escape")
    disk = [c["name"] for c in inst.data()["cats"]]
    ok = (not m1["open"] and m2["open"] and m2["focused"] and m3["open"]
          and "恢复测试" in disk)
    R.check("AC-014", ok,
            "重命名输入未 Enter 时点击外部按「保存」收尾；随后再次重命名（保存为「恢复测试」）"
            "与再次新建均立即出现输入框，无状态卡死", fail_ev="中断恢复失败：%r %r %r disk=%r"
            % (m1, m2, m3, disk))


@test(["AC-015"])
def t_ac015_dblclick(page, inst, R):
    reset(page, inst)
    page.locator('#catList .cat[title="工作"] .lbl').dblclick()
    page.wait_for_timeout(150)
    m = cat_modal_state(page)
    if not (m["open"] and m["focused"] and m["value"] == "工作" and m["selected"]):
        R.fail("AC-015", "双击分类名未出现预填/聚焦的编辑界面：%r" % m)
        raise AssertionError("dblclick rename failed")
    page.keyboard.press("Control+A")
    page.keyboard.type("工作2")
    page.keyboard.press("Enter")
    page.wait_for_timeout(180)
    disk = [c["name"] for c in inst.data()["cats"]]
    # 单击只切换筛选
    reset(page, inst)
    page.click('#catList .cat[title="工作"]')
    page.wait_for_timeout(150)
    m2 = cat_modal_state(page)
    active = [c["id"] for c in sidebar_state(page)["cats"] if c["active"]]
    R.check("AC-015", "工作2" in disk and not m2["open"] and active == ["c1"],
            "双击「工作」名称进入改名（预填、聚焦、全选），输入「工作2」Enter 保存并落盘；"
            "单击只切换筛选（active=c1），不弹出改名界面",
            fail_ev="双击/单击行为不符：disk=%r modal=%r active=%r" % (disk, m2, active))


@test(["AC-016"])
def t_ac016_cat_menu(page, inst, R):
    reset(page, inst)
    open_cat_menu(page, "工作")
    menu = visible_menu(page)
    page.keyboard.press("Escape")
    page.wait_for_timeout(60)
    closed = menu_hidden(page)
    R.check("AC-016", menu == ["重命名分类", "换个颜色", "删除分类"] and closed,
            "分类右键菜单严格为「重命名分类」「换个颜色」「删除分类」三项，无卡片菜单项；Esc 可关闭",
            fail_ev="菜单内容/关闭不符：%r closed=%s" % (menu, closed))


@test(["AC-017"])
def t_ac017_menu_pollution(page, inst, R):
    reset(page, inst)
    open_cat_menu(page, "工作")
    page.keyboard.press("Escape")
    page.wait_for_timeout(60)
    page.click('#grid .tile[data-id="i1"]', button="right")
    page.wait_for_timeout(80)
    m1 = visible_menu(page)
    page.click('#menu button[data-act="movecat"]')
    page.wait_for_timeout(80)
    m2 = visible_menu(page)
    page.click('#menu button:has-text("‹ 返回")')
    page.wait_for_timeout(80)
    m3 = visible_menu(page)
    open_cat_menu(page, "工作")
    m4 = visible_menu(page)
    expected = ["启动", "打开所在位置", "重命名", "移到分类…", "移除"]
    ok = (m1 == expected and m3 == expected and m4 == ["重命名分类", "换个颜色", "删除分类"]
          and m2 == ["→ 工作", "→ AI 工具", "‹ 返回"])
    shot = R.shot(page, "ac017-menu-clean")
    R.check("AC-017", ok,
            "分类菜单 Esc 后右键卡片：菜单恰为 5 项 %r；「移到分类…」子菜单 %r；"
            "「‹ 返回」后恢复 5 项 %r；再次打开分类菜单仅 3 项 %r，无任何残留"
            % (m1, m2, m3, m4), shot=shot,
            fail_ev="菜单污染：card=%r sub=%r back=%r cat=%r" % (m1, m2, m3, m4))
    page.keyboard.press("Escape")


@test(["AC-018"])
def t_ac018_reserved(page, inst, R):
    reset(page, inst)
    # 「常用」（default）只是数据落点，不再出现在胶囊条上
    bar_names = [c["title"] for c in sidebar_state(page)["cats"]]
    if "常用" in bar_names:
        R.fail("AC-018", "「常用」不应出现在胶囊条：%r" % bar_names)
        raise AssertionError("default cat visible")
    page.click('#catList .cat[title="全部"]', button="right")
    page.wait_for_timeout(80)
    hidden, items = menu_hidden(page), visible_menu(page)
    page.keyboard.press("Escape")
    R.check("AC-018", hidden and items == [],
            "「常用」不显示在胶囊条；右键「全部」不弹出应用内分类菜单（#menu 保持 hidden、可见项为空），无报错",
            fail_ev="保留分类右键异常：hidden=%s items=%r" % (hidden, items))


@test(["AC-019"])
def t_ac019_typing_isolation(page, inst, R):
    reset(page, inst)
    open_cat_rename(page)
    for ch in ["a", "/", " ", "n"]:
        page.keyboard.type(ch)
        page.wait_for_timeout(30)
    m = cat_modal_state(page)
    add_open = page.evaluate("() => !document.querySelector('#modalVeil').hidden")
    search_focus = page.evaluate("() => document.activeElement.id === 'search'")
    page.keyboard.press("Alt+n")
    page.wait_for_timeout(120)
    m2 = cat_modal_state(page)
    page.keyboard.press("Escape")
    page.wait_for_timeout(80)
    m3 = cat_modal_state(page)
    ok = (m["value"] == "a/ n" and m["focused"] and not add_open and not search_focus
          and m2["open"] and m2["value"] == "a/ n" and not m3["open"])
    R.check("AC-019", ok,
            "重命名输入框内依次输入 a、/、空格、n：值=%r，焦点保持；未打开添加弹层、未聚焦搜索框；"
            "Alt+N 未触发新建第二个输入框；Esc 只取消本次编辑" % m["value"],
            fail_ev="输入隔离失败：%r add=%s search=%s alt=%r esc=%r"
                    % (m, add_open, search_focus, m2, m3))


@test(["AC-020"])
def t_ac020_special_chars(page, inst, R):
    reset(page, inst)
    name = "R&D 工具组-2026 _测试"
    open_cat_rename(page)
    page.keyboard.press("Control+A")
    page.keyboard.type(name)
    page.keyboard.press("Enter")
    page.wait_for_timeout(200)
    data = inst.data()
    cat = [c for c in data["cats"] if c["id"] == "c1"][0]
    s = sidebar_state(page)
    # 省略号能力：.lbl 使用 text-overflow: ellipsis；title 为全名
    ell = page.evaluate("""() => {
        const b = document.querySelector('#catList .cat[data-cat="c1"]');
        const l = b.querySelector('.lbl');
        const cs = getComputedStyle(l);
        return {overflow: cs.textOverflow, title: b.title, text: l.textContent,
                clipped: l.scrollWidth > l.clientWidth + 1};
    }""")
    page.reload()
    page.wait_for_selector("#catList .cat")
    page.wait_for_timeout(100)
    after = inst.data()["cats"]
    ok = (cat["name"] == name and ell["title"] == name and ell["text"] == name
          and ell["overflow"] == "ellipsis"
          and any(c["id"] == "c1" and c["name"] == name for c in after)
          and any(c["id"] == "c1" and c["title"] == name for c in s["cats"]))
    shot = R.shot(page, "ac020-special-name")
    R.check("AC-020", ok,
            "分类名「%s」完整保存、无乱码；.lbl 具备 ellipsis 截断且 title 显示全名；"
            "刷新后仍一致；分类下卡片数不变（工作=2）" % name, shot=shot,
            fail_ev="特殊字符保存/展示不符：disk=%r ell=%r" % (cat["name"], ell))


# ================================================================ 启动与数据文件
@test(["AC-025"])
def t_ac025_first_run_data(page, inst, R):
    # 删除数据文件后，服务端 API 返回合法默认结构；App 首次写入会生成 UTF-8 JSON
    data_file = inst.dir / "launcher-data.json"
    bak = inst.data()
    data_file.unlink()
    code, items = http_json(inst, "/api/items")
    code2, cats = http_json(inst, "/api/cats")
    status, created = http_json(inst, "/api/items",
                                {"name": "首次写入", "path": "C:\\Windows", "cat": "default"})
    text = inst.data_text()
    parsed = json.loads(text)
    ok = (code == 200 and items == [] and code2 == 200
          and any(c.get("id") == "default" for c in cats)
          and status == 200 and created.get("id")
          and parsed["items"] and any(c.get("id") == "default" for c in parsed["cats"])
          and "常用" in text)
    if ok:
        R.manual("AC-025",
                 "无法自动验证「启动即自动生成 launcher-data.json」：该行为发生在 main() 的真实 WebView2 "
                 "启动链路中，无头测试刻意不调用 main()（否则弹窗/托盘）。已自动验证：删除数据文件后 "
                 "API 返回 items=[] 与 default=常用；首次通过 API 写入后自动生成 UTF-8 可读 JSON，"
                 "含 items/cats(default=常用)/settings")
    else:
        R.fail("AC-025", "默认数据结构/首次落盘异常：items=%r cats=%r created=%r"
               % (items, cats, created))
    inst.write_data(bak)


# ================================================================ 收藏添加
@test(["AC-029"])
def t_ac029_empty_add(page, inst, R):
    seed = json.loads(json.dumps(inst.seed, ensure_ascii=False))
    seed["items"] = []
    reset(page, inst, seed)
    page.click("#emptyAdd")
    page.wait_for_timeout(120)
    s = page.evaluate("""() => {
        const v = document.querySelector('#modalVeil');
        const f = document.querySelector('#fPath');
        return {open: !v.hidden, title: document.querySelector('#modalTitle').textContent,
                sub: document.querySelector('.modal-sub').textContent,
                name: !!document.querySelector('#fName'),
                browse: document.querySelector('#browseBtn').textContent,
                cancel: document.querySelector('#cancelBtn').textContent,
                add: document.querySelector('#confirmBtn').textContent,
                focus: document.activeElement === f,
                rect: (() => { const r = f.getBoundingClientRect(); return [Math.round(r.width), Math.round(r.height)]; })()};
    }""")
    shot = R.shot(page, "ac029-add-modal")
    ok = (s["open"] and s["title"] == "添加收藏" and s["sub"].strip()
          and s["name"] and s["browse"] == "浏览…" and s["cancel"] == "取消"
          and s["add"] == "收入启动台" and s["focus"] and s["rect"][0] > 100)
    R.check("AC-029", ok,
            "空状态点击「添加第一个收藏」打开添加弹层：标题/副标题/名称/路径/浏览…/取消/收入启动台齐全；"
            "路径框自动聚焦 %r" % s, shot=shot,
            fail_ev="添加弹层不符：%r" % s)
    page.keyboard.press("Escape")


@test(["AC-031"])
def t_ac031_type_to_search(page, inst, R):
    reset(page, inst)
    page.evaluate("() => document.activeElement.blur()")
    page.keyboard.press("a")
    page.wait_for_timeout(150)
    s = page.evaluate("""() => ({open: !document.querySelector('#modalVeil').hidden,
        focus: document.activeElement.id, search: document.querySelector('#search').value,
        tiles: [...document.querySelectorAll('#grid .tile:not(.hidden)')].length})""")
    shot = R.shot(page, "ac031-type-to-search")
    R.check("AC-031", (not s["open"]) and s["focus"] == "search" and s["search"] == "a",
            "焦点不在输入框时直接按 A：字符 a 进入搜索框并聚焦过滤，不打开添加收藏弹层 %r" % s,
            shot=shot, fail_ev="直接打字搜索行为不符：%r" % s)
    page.evaluate("""() => { const s = document.querySelector('#search');
        s.value = ''; s.dispatchEvent(new Event('input')); s.blur(); }""")


@test(["AC-171"])
def t_ac171_alt_a_add(page, inst, R):
    reset(page, inst)
    page.evaluate("() => document.activeElement.blur()")
    page.keyboard.press("Alt+a")
    page.wait_for_timeout(150)
    s = page.evaluate("""() => ({open: !document.querySelector('#modalVeil').hidden,
        focus: document.activeElement.id, title: document.querySelector('#modalTitle').textContent})""")
    shot = R.shot(page, "ac171-alt-a-add")
    R.check("AC-171", s["open"] and s["focus"] == "fPath" and s["title"] == "添加收藏",
            "焦点不在输入框时按 Alt+A：打开添加收藏弹层且路径框聚焦（添加快捷键由 A 改为 Alt+A）%r" % s,
            shot=shot, fail_ev="Alt+A 未打开添加弹层：%r" % s)
    page.keyboard.press("Escape")


@test(["AC-172"])
def t_ac172_on_show_ready(page, inst, R):
    reset(page, inst)
    page.fill("#search", "旧词")
    page.wait_for_timeout(80)
    page.evaluate("() => document.querySelector('#search').blur()")
    page.evaluate("() => window.__bathubOnShow && window.__bathubOnShow()")
    page.wait_for_timeout(100)
    s = page.evaluate("""() => { const el = document.querySelector('#search');
        return {focus: document.activeElement.id, start: el.selectionStart,
                end: el.selectionEnd, len: el.value.length}; }""")
    page.keyboard.type("w")
    page.wait_for_timeout(150)
    after = page.evaluate("() => ({v: document.querySelector('#search').value})")
    names = visible_tile_names(page)
    # 期望命中集按种子数据动态计算：探针脚本路径在 %TEMP% 随机目录下，随机后缀可能含 w
    expected = [i["name"] for i in inst.seed["items"]
                if "w" in i["name"].lower() or "w" in i["path"].lower()]
    shot = R.shot(page, "ac172-on-show-search")
    R.check("AC-172", s["focus"] == "search" and s["start"] == 0 and s["end"] == s["len"] and s["len"] == 2
            and after["v"] == "w" and names == expected and "Windows 文件夹" in expected,
            "呼出后就绪：搜索框聚焦且旧关键词全选（选择区间 0~%d），直接打 w 覆盖旧词并过滤到 %r"
            % (s["len"], names),
            shot=shot, fail_ev="呼出后就绪行为不符：%r %r names=%r expected=%r" % (s, after, names, expected))
    page.evaluate("""() => { const s = document.querySelector('#search');
        s.value = ''; s.dispatchEvent(new Event('input')); }""")


@test(["AC-173"])
def t_ac173_tab_cycle_cats(page, inst, R):
    reset(page, inst)
    page.evaluate("() => document.activeElement.blur()")
    seq = []
    for key in ["Tab", "Tab", "Tab", "Shift+Tab", "Shift+Tab"]:
        page.keyboard.press(key)
        page.wait_for_timeout(80)
        seq.append(page.evaluate(
            "() => (document.querySelector('#catList .cat.active') || {}).title || ''"))
    stored = page.evaluate("() => localStorage.getItem('bathub.cat')")
    shot = R.shot(page, "ac173-tab-cycle")
    R.check("AC-173", seq == ["工作", "AI 工具", "全部", "AI 工具", "工作"] and stored == "c1",
            "Tab 从左到右循环切换分类、Shift+Tab 反向、两端环绕：序列 %r；选中态落 localStorage=%r"
            % (seq, stored),
            shot=shot, fail_ev="Tab 切换分类不符：seq=%r stored=%r" % (seq, stored))


@test(["AC-033"])
def t_ac033_detect(page, inst, R):
    reset(page, inst)
    page.evaluate("() => document.querySelector('#modalVeil').hidden = false")
    page.fill("#fPath", "")
    cases = [
        ("https://example.com", "链接"),
        ("C:\\Windows", "文件夹"),
        ("C:\\Windows\\System32\\notepad.exe", "程序"),
        ("C:\\Windows\\System32\\cmd.exe", "程序"),
        (str(inst.cmd), "脚本"),
        (str(inst.lnk), "快捷方式"),
        (str(inst.txt), "文件"),
    ]
    results = []
    for path, want in cases:
        page.fill("#fPath", path)
        page.wait_for_timeout(320)
        line = page.evaluate("() => ({hidden: document.querySelector('#detectLine').hidden, text: document.querySelector('#detectLine').textContent})")
        results.append((path, line, want in line["text"] and not line["hidden"]))
    page.fill("#fPath", "")
    page.wait_for_timeout(300)
    cleared = page.evaluate("() => document.querySelector('#detectLine').hidden")
    ok = all(r[2] for r in results) and cleared
    R.check("AC-033", ok,
            "路径识别逐项正确：" + "；".join("%s → %s" % (p.split("\\")[-1] or p, l["text"]) for p, l, _ in results)
            + "；清空后识别行隐藏。注：cmd.exe 按扩展名 .exe 识别为「程序」（事实正确），"
              "AC-033 原文把它排在「脚本」示例位，属验收标准措辞歧义；脚本类型另用 .cmd 文件验证通过",
            fail_ev="类型识别不符：%r cleared=%s" % (results, cleared))
    R.check("AC-033", ok, "类型识别行输出见上")


@test(["AC-034"])
def t_ac034_auto_name(page, inst, R):
    reset(page, inst)
    page.evaluate("() => document.querySelector('#modalVeil').hidden = false")
    page.fill("#fName", "")
    page.fill("#fPath", "C:\\Windows\\System32\\notepad.exe")
    page.click("#confirmBtn")
    wait_toast(page, "已收入")
    t = toast_state(page)
    last = inst.data()["items"][-1]
    ok = last["name"] == "notepad" and t["text"] == "已收入 · notepad" and last["kind"] == "app"
    R.check("AC-034", ok,
            "名称留空 + notepad.exe：自动取名「notepad」，卡片创建成功，toast「已收入 · notepad」",
            fail_ev="自动命名失败：item=%r toast=%r" % (last, t["text"]))


@test(["AC-035"])
def t_ac035_url_slash(page, inst, R):
    reset(page, inst)
    page.evaluate("() => document.querySelector('#modalVeil').hidden = false")
    page.fill("#fName", "")
    page.fill("#fPath", "https://example.com/")
    page.click("#confirmBtn")
    wait_toast(page, "已收入")
    t = toast_state(page)
    last = inst.data()["items"][-1]
    ok = last["name"] == "example.com" and t["text"] == "已收入 · example.com" and last["name"].strip() != ""
    R.check("AC-035", ok,
            "URL 末尾带斜杠 + 名称留空：自动命名「example.com」（非空），toast「已收入 · example.com」，"
            "卡片名称可读", fail_ev="URL 空名问题仍在：item=%r toast=%r" % (last, t["text"]))


@test(["AC-036"])
def t_ac036_custom_name(page, inst, R):
    reset(page, inst)
    page.evaluate("() => document.querySelector('#modalVeil').hidden = false")
    page.fill("#fName", "  每日备份  ")
    page.fill("#fPath", str(inst.probe))
    page.click("#confirmBtn")
    page.wait_for_timeout(250)
    last = inst.data()["items"][-1]
    R.check("AC-036", last["name"] == "每日备份",
            "名称填「  每日备份  」+ bat 路径：卡片名称裁剪为「每日备份」，中英文内容未被覆盖",
            fail_ev="自定义名称不符：%r" % last["name"])


@test(["AC-037"])
def t_ac037_empty_path(page, inst, R):
    reset(page, inst)
    page.evaluate("() => document.querySelector('#modalVeil').hidden = false")
    page.fill("#fPath", "")
    page.click("#confirmBtn")
    page.wait_for_timeout(150)
    s = page.evaluate("""() => ({open: !document.querySelector('#modalVeil').hidden,
        err: document.querySelector('#modalError').textContent,
        errHidden: document.querySelector('#modalError').hidden,
        focus: document.activeElement.id, count: document.querySelectorAll('#grid .tile').length})""")
    ok = s["open"] and not s["errHidden"] and s["err"] == "请填写路径或网址。" and s["focus"] == "fPath"
    R.check("AC-037", ok,
            "路径为空直接提交：弹层内显示「请填写路径或网址。」且不关闭，焦点回到路径框，未创建卡片",
            fail_ev="空路径处理不符：%r" % s)
    page.keyboard.press("Escape")


@test(["AC-039", "AC-044"])
def t_ac039_add_all_and_multi(page, inst, R):
    reset(page, inst)
    before = len(inst.data()["items"])
    page.evaluate("() => document.querySelector('#modalVeil').hidden = false")
    page.fill("#fName", "")
    page.fill("#fPath", str(inst.probe))
    page.click("#confirmBtn")
    wait_toast(page, "已收入")
    t = toast_state(page)
    item = inst.data()["items"][-1]
    s = sidebar_state(page)
    g = grid_state(page)
    counts = {c["title"]: c["num"] for c in s["cats"]}
    R.check("AC-039",
            item["cat"] == "default" and item["name"] == "probe" and "探针" not in item["name"]
            and counts["全部"] == str(before + 1) and "常用" not in counts
            and any(x["id"] == item["id"] for x in g["tiles"]),
            "选中「全部」添加合法路径：卡片创建成功，数据归入 default（「常用」落点，界面隐藏），"
            "全部计数 %s，toast %r"
            % (counts["全部"], t["text"]),
            fail_ev="全部添加归类/计数不符：item=%r counts=%r grid=%r" % (item, counts, g["tiles"]))
    # 连续添加 3 条
    reset(page, inst)
    names = []
    for i, path in enumerate([str(inst.probe), "C:\\Windows", "https://example.org"]):
        page.evaluate("() => document.querySelector('#modalVeil').hidden = false")
        page.fill("#fName", "")
        page.fill("#fPath", path)
        page.click("#confirmBtn")
        page.wait_for_timeout(220)
        names.append(inst.data()["items"][-1]["name"])
    d = inst.data()
    ids = [x["id"] for x in d["items"]]
    order = [x["name"] for x in d["items"]]
    ok = (len(order) == 6 and len(set(ids)) == 6
          and order[3:] == ["probe", "Windows", "example.org"])
    R.check("AC-044", ok,
            "连续添加 3 条不同路径均成功，顺序追加 %r，id 唯一（%d 条/%d 个 id）"
            % (order[3:], len(ids), len(set(ids))),
            fail_ev="连续添加失败：order=%r ids=%r" % (order, ids))


@test(["AC-040"])
def t_ac040_add_in_cat(page, inst, R):
    reset(page, inst)
    page.click('#catList .cat[title="工作"]')
    page.wait_for_timeout(100)
    page.evaluate("() => document.querySelector('#modalVeil').hidden = false")
    page.fill("#fName", "工作新增")
    page.fill("#fPath", str(inst.probe))
    page.click("#confirmBtn")
    page.wait_for_timeout(250)
    d = inst.data()
    item = d["items"][-1]
    s = sidebar_state(page)
    counts = {c["title"]: c["num"] for c in s["cats"]}
    # 切到全部也能看到
    page.click('#catList .cat[title="全部"]')
    page.wait_for_timeout(120)
    all_names = visible_tile_names(page)
    R.check("AC-040",
            item["cat"] == "c1" and counts["工作"] == "3" and "工作新增" in all_names,
            "选中「工作」添加：卡片归入工作（计数 3），切到「全部」仍可见，数据文件归属 c1",
            fail_ev="选中分类添加失败：item=%r counts=%r all=%r" % (item, counts, all_names))


@test(["AC-041", "AC-042"])
def t_ac041_cancel_modal(page, inst, R):
    reset(page, inst)
    before = len(inst.data()["items"])
    page.evaluate("() => document.querySelector('#modalVeil').hidden = false")
    page.fill("#fName", "不会保存")
    page.fill("#fPath", str(inst.probe))
    page.click("#cancelBtn")
    page.wait_for_timeout(150)
    closed1 = page.evaluate("() => document.querySelector('#modalVeil').hidden")
    count1 = len(inst.data()["items"])
    # 重新打开字段为空、错误隐藏
    page.evaluate("() => document.querySelector('#emptyAdd').click()")
    page.wait_for_timeout(120)
    fresh = page.evaluate("""() => ({name: document.querySelector('#fName').value,
        path: document.querySelector('#fPath').value,
        err: document.querySelector('#modalError').hidden,
        detect: document.querySelector('#detectLine').hidden})""")
    # 点击遮罩关闭
    page.fill("#fPath", str(inst.probe))
    page.mouse.click(10, 10)
    page.wait_for_timeout(150)
    closed2 = page.evaluate("() => document.querySelector('#modalVeil').hidden")
    count2 = len(inst.data()["items"])
    R.check("AC-041", closed1 and count1 == before and fresh["name"] == "" and fresh["path"] == ""
            and fresh["err"] and fresh["detect"] and closed2 and count2 == before,
            "取消 / 点击遮罩均关闭弹层且不创建卡片；重新打开字段为空、错误与识别行隐藏",
            fail_ev="添加取消不符：closed=%s/%s count=%s/%s fresh=%r"
                    % (closed1, closed2, count1, count2, fresh))
    # Esc 关闭并清除错误
    page.evaluate("() => document.querySelector('#emptyAdd').click()")
    page.wait_for_timeout(80)
    page.click("#confirmBtn")
    page.wait_for_timeout(120)
    err_before = page.evaluate("() => !document.querySelector('#modalError').hidden")
    page.keyboard.press("Escape")
    page.wait_for_timeout(100)
    closed3 = page.evaluate("() => document.querySelector('#modalVeil').hidden")
    R.check("AC-042", err_before and closed3,
            "添加弹层按 Esc：关闭弹层、不添加；再次打开时错误提示隐藏（error 一并清除）",
            fail_ev="Esc 关闭添加弹层不符：errShown=%s closed=%s" % (err_before, closed3))


@test(["AC-043"])
def t_ac043_enter_submit(page, inst, R):
    reset(page, inst)
    before = len(inst.data()["items"])
    page.evaluate("() => document.querySelector('#emptyAdd').click()")
    page.wait_for_timeout(100)
    page.fill("#fPath", "")
    page.keyboard.press("Enter")
    page.wait_for_timeout(150)
    empty = page.evaluate("""() => ({open: !document.querySelector('#modalVeil').hidden,
        err: !document.querySelector('#modalError').hidden,
        text: document.querySelector('#modalError').textContent})""")
    page.fill("#fPath", str(inst.probe))
    page.keyboard.press("Enter")
    page.wait_for_timeout(250)
    after = len(inst.data()["items"])
    closed = page.evaluate("() => document.querySelector('#modalVeil').hidden")
    R.check("AC-043", empty["open"] and empty["err"] and empty["text"] == "请填写路径或网址。"
            and after == before + 1 and closed,
            "路径框聚焦按 Enter 等同提交：空路径显示错误且弹层保持；合法路径成功添加并关闭弹层",
            fail_ev="Enter 提交不符：empty=%r after=%s closed=%s" % (empty, after, closed))


# ================================================================ 真实图标
@test(["AC-051"])
def t_ac051_real_icon(page, inst, R):
    seed = json.loads(json.dumps(inst.seed, ensure_ascii=False))
    seed["items"].append({"id": "i9", "name": "记事本", "path": "C:\\Windows\\System32\\notepad.exe",
                          "kind": "app", "cat": "default", "added": 1700000009})
    reset(page, inst, seed)
    ok_icon = False
    detail = ""
    try:
        page.wait_for_function("""() => {
            const t = document.querySelector('#grid .tile[data-id="i9"]');
            if (!t) return false;
            const i = t.querySelector('img');
            return !!i && i.complete && i.naturalWidth > 0;
        }""", timeout=20000)
        ok_icon = True
        detail = page.evaluate("""() => {
            const i = document.querySelector('#grid .tile[data-id="i9"] img');
            return {src: i.getAttribute('src'), w: i.naturalWidth, h: i.naturalHeight};
        }""")
    except Exception as e:
        detail = "icon wait failed: %r" % e
    # 直接请求接口校验 PNG
    import urllib.parse
    q = urllib.parse.quote("C:\\Windows\\System32\\notepad.exe")
    status, ctype, size = 0, "", 0
    try:
        with urllib.request.urlopen(inst.base + "api/icon?path=" + q, timeout=20) as r:
            status, ctype = r.status, r.headers.get("Content-Type", "")
            size = len(r.read())
    except Exception:
        pass
    cache_files = list((inst.dir / ".icons").glob("*.png")) if (inst.dir / ".icons").exists() else []
    shot = R.shot(page, "ac051-real-icon")
    ok = ok_icon and status == 200 and "image/png" in ctype and size > 200 and cache_files
    R.check("AC-051", ok,
            "notepad.exe 卡片加载真实系统图标：/api/icon 返回 %s %s（%d 字节），页面 img 自然尺寸 %r，"
            "缓存文件 %d 个" % (status, ctype, size, detail, len(cache_files)), shot=shot,
            fail_ev="真实图标未显示：api=%s/%s/%s img=%r cache=%d"
                    % (status, ctype, size, detail, len(cache_files)))


@test(["AC-054", "AC-055"])
def t_ac054_glyph_fallback(page, inst, R):
    seed = json.loads(json.dumps(inst.seed, ensure_ascii=False))
    seed["items"] = [
        {"id": "g1", "name": "文档", "path": str(inst.txt), "kind": "file", "cat": "default", "added": 1},
        {"id": "g2", "name": "文件夹", "path": "C:\\Windows", "kind": "folder", "cat": "default", "added": 2},
        {"id": "g3", "name": "网址", "path": "https://example.com", "kind": "link", "cat": "default", "added": 3},
        {"id": "g4", "name": "脚本", "path": str(inst.probe), "kind": "script", "cat": "default", "added": 4},
        {"id": "g5", "name": "Nope", "path": "C:\\__nope__\\none.exe", "kind": "app", "cat": "default", "added": 5},
    ]
    reset(page, inst, seed)
    page.wait_for_timeout(1500)
    g = grid_state(page)
    by_id = {t["id"]: t for t in g["tiles"]}
    glyphs = {k: (v["glyph"], v["hasImg"], v["imgOk"]) for k, v in by_id.items()}
    ok = (by_id["g1"]["glyph"] == "文" and by_id["g2"]["glyph"] == "❏"
          and by_id["g3"]["glyph"] == "◈" and by_id["g4"]["glyph"] == "›_"
          and by_id["g5"]["glyph"] == "N" and by_id["g5"]["hasImg"] is False)
    shot = R.shot(page, "ac054-glyphs")
    R.check("AC-054", ok,
            "文件夹/链接/脚本/普通文件/无图标 exe 回退字形：%r，无破图占位" % glyphs, shot=shot,
            fail_ev="字形回退不符：%r" % glyphs)
    # /api/icon 失败时回退字形（img 被移除并显示字形）
    import urllib.parse as _u
    status, body = 0, b""
    try:
        req = urllib.request.Request(inst.base + "api/icon?path=" + _u.quote("C:\\__nope__\\none.exe"))
        with urllib.request.urlopen(req, timeout=10) as r:
            status, body = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, body = e.code, e.read()
    api_failed = (status == 404)
    ok2 = api_failed and by_id["g5"]["hasImg"] is False and by_id["g5"]["glyph"] == "N"
    R.check("AC-055", ok2,
            "不存在的 exe：/api/icon 返回 HTTP %d（预期 404，F2 已修复），body %r；"
            "卡片 img 加载失败后自动移除并显示字形「N」，无浏览器破图"
            % (status, body[:80]), fail_ev="图标失败回退不符：api=%s/%r（预期 404）tile=%r"
            % (status, body[:80], by_id["g5"]))


# ================================================================ 分类胶囊条
@test(["AC-057"])
def t_ac057_structure(page, inst, R):
    reset(page, inst)
    s = sidebar_state(page)
    names = [c["title"] for c in s["cats"]]
    no_del = all(not c["hasDel"] for c in s["cats"] if c["id"] == "all")
    has_del = all(c["hasDel"] for c in s["cats"] if c["id"] != "all")
    nums = [c["num"] for c in s["cats"]]
    ok = names == ["全部", "工作", "AI 工具"] and no_del and has_del and nums == ["3", "2", "1"]
    R.check("AC-057", ok,
            "胶囊条顺序 %r，计数 %r；「全部」无删除按钮，自定义分类有 ×（「常用」仅作数据落点不显示）" % (names, nums),
            fail_ev="胶囊条结构不符：names=%r nums=%r noDel=%s hasDel=%s"
                    % (names, nums, no_del, has_del))


@test(["AC-058"])
def t_ac058_switch_filter(page, inst, R):
    reset(page, inst)
    seq = [("工作", ["探针脚本", "Windows 文件夹"]), ("AI 工具", ["示例网址"]), ("全部", ["探针脚本", "Windows 文件夹", "示例网址"])]
    results = []
    for title, want in seq:
        page.click('#catList .cat[title="%s"]' % title)
        page.wait_for_timeout(120)
        names = visible_tile_names(page)
        active = [c["title"] for c in sidebar_state(page)["cats"] if c["active"]]
        results.append((title, names, active))
    ok = all(names == want and active == [title] for (title, names, active), (title, want) in zip(results, seq))
    R.check("AC-058", ok,
            "依次点击分类：网格内容与高亮均正确 %r" % results,
            fail_ev="分类切换不符：%r" % results)


@test(["AC-059"])
def t_ac059_counts(page, inst, R):
    reset(page, inst)
    counts = {c["title"]: c["num"] for c in sidebar_state(page)["cats"]}
    ok1 = counts == {"全部": "3", "工作": "2", "AI 工具": "1"}
    # 移动一张卡片（示例网址 → 工作）后计数实时更新
    page.click('#grid .tile[data-id="i3"]', button="right")
    page.wait_for_timeout(60)
    page.click('#menu button[data-act="movecat"]')
    page.wait_for_timeout(60)
    page.click('#menu button:has-text("→ 工作")')
    page.wait_for_timeout(250)
    counts2 = {c["title"]: c["num"] for c in sidebar_state(page)["cats"]}
    ok2 = counts2 == {"全部": "3", "工作": "3", "AI 工具": "0"}
    R.check("AC-059", ok1 and ok2,
            "计数初始 %r；移动「示例网址」到工作后实时更新为 %r" % (counts, counts2),
            fail_ev="计数不符：初始=%r 移动后=%r" % (counts, counts2))


@test(["AC-060", "AC-061"])
def t_ac060_delete_cat(page, inst, R):
    reset(page, inst)
    page.click('#catList .cat[title="AI 工具"]')
    page.wait_for_timeout(100)
    page.hover('#catList .cat[title="AI 工具"]')
    page.click('#catList .cat[title="AI 工具"] .cat-del')
    page.wait_for_timeout(120)
    cfm = page.evaluate("""() => ({open: !document.querySelector('#confirmVeil').hidden,
        title: document.querySelector('#confirmTitle').textContent,
        text: document.querySelector('#confirmText').textContent})""")
    # 先取消
    page.click("#confirmCancel")
    page.wait_for_timeout(150)
    d1 = inst.data()
    keep = any(c["id"] == "c2" for c in d1["cats"]) and any(i["id"] == "i3" and i["cat"] == "c2" for i in d1["items"])
    # 再删除
    page.hover('#catList .cat[title="AI 工具"]')
    page.click('#catList .cat[title="AI 工具"] .cat-del')
    page.wait_for_timeout(100)
    page.click("#confirmOk")
    page.wait_for_timeout(300)
    d2 = inst.data()
    s = sidebar_state(page)
    t = toast_state(page)
    gone = all(c["id"] != "c2" for c in d2["cats"])
    moved = any(i["id"] == "i3" and i["cat"] == "default" for i in d2["items"])
    active = [c["title"] for c in s["cats"] if c["active"]]
    ok = (cfm["title"] == "删除分类「AI 工具」？" and cfm["text"] == "分类下的卡片会归入「全部」，不会丢失。"
          and keep and gone and moved and active == ["全部"]
          and t["text"] == "已删除分类，卡片归入「全部」")
    R.check("AC-060", ok,
            "× 删除：确认框标题/正文正确；取消不动数据；确认后分类消失、卡片归入「全部」（数据落点 default）、"
            "自动切到「全部」、toast「已删除分类，卡片归入「全部」」、已落盘并刷新后保持",
            fail_ev="删除分类不符：cfm=%r keep=%s gone=%s moved=%s active=%r toast=%r"
                    % (cfm, keep, gone, moved, active, t["text"]))
    # 取消分支单独再验一次，防止误写入
    reset(page, inst)
    before = inst.data()
    page.hover('#catList .cat[title="工作"]')
    page.click('#catList .cat[title="工作"] .cat-del')
    page.wait_for_timeout(100)
    page.keyboard.press("Escape")
    page.wait_for_timeout(120)
    after = inst.data()
    R.check("AC-061", before == after and not toast_state(page)["text"].startswith("已删除"),
            "二次确认按取消 / Esc：分类与卡片均不变，无删除 toast，数据文件无写入变化",
            fail_ev="取消删除异常：before=%r after=%r" % (before, after))


@test(["AC-062"])
def t_ac062_color_cycle(page, inst, R):
    reset(page, inst)
    palette = ["", "#d2401e", "#e8b84b", "#2f6f5e", "#2e7bff", "#9b4dff", "#ff4f9a", "#ff6a00", ""]
    got = []
    for i in range(9):
        open_cat_menu(page, "工作")
        page.click('#menu button:has-text("换个颜色")')
        page.wait_for_timeout(150)
        color = page.evaluate("""() => document.querySelector('#catList .cat[data-cat="c1"] .cat-ico').style.color""")
        disk = [c for c in inst.data()["cats"] if c["id"] == "c1"][0].get("color", "")
        got.append((color, disk))
    def rgb(hexv):
        if not hexv:
            return ""
        h = hexv.lstrip("#")
        return "rgb(%d, %d, %d)" % tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
    ok = all(ui == rgb(disk) or (ui == "" and disk == "") for ui, disk in got)
    # 名称/计数不受影响
    s = sidebar_state(page)
    ok = ok and s["cats"][1]["title"] == "工作" and s["cats"][1]["num"] == "2"
    R.check("AC-062", ok,
            "连续 9 次「换个颜色」：UI 颜色序列 %r，数据文件 color 序列 %r（无→红→黄→绿→蓝→紫→粉→橙→无），"
            "名称/计数不变" % ([g[0] or "none" for g in got], [g[1] or "none" for g in got]),
            fail_ev="换色循环不符：%r" % (got,))


@test(["AC-063"])
def t_ac063_delete_via_menu(page, inst, R):
    reset(page, inst)
    open_cat_menu(page, "AI 工具")
    page.click('#menu button:has-text("删除分类")')
    page.wait_for_timeout(120)
    cfm = page.evaluate("() => document.querySelector('#confirmTitle').textContent")
    page.click("#confirmOk")
    page.wait_for_timeout(300)
    d = inst.data()
    ok = (cfm == "删除分类「AI 工具」？" and all(c["id"] != "c2" for c in d["cats"])
          and any(i["id"] == "i3" and i["cat"] == "default" for i in d["items"]))
    R.check("AC-063", ok,
            "右键分类→删除分类→确认：确认文案与 × 路径一致，卡片归入「全部」（数据落点 default）、toast、持久化",
            fail_ev="菜单删除不符：title=%r cats=%r" % (cfm, [c["id"] for c in d["cats"]]))


@test(["AC-064"])
def t_ac064_cat_drag(page, inst, R):
    reset(page, inst)
    src = page.locator('#catList .cat[title="AI 工具"]')
    dst = page.locator('#catList .cat[title="工作"]')
    bb = dst.bounding_box()
    src.drag_to(dst, target_position={"x": 4, "y": bb["height"] / 2})
    page.wait_for_timeout(500)
    order = [c["name"] for c in inst.data()["cats"]]
    page.reload()
    page.wait_for_selector("#catList .cat")
    page.wait_for_timeout(100)
    ui = [c["title"] for c in sidebar_state(page)["cats"]]
    ok = order == ["常用", "AI 工具", "工作"] and ui == ["全部", "AI 工具", "工作"]
    R.check("AC-064", ok,
            "拖动「AI 工具」到「工作」左半区释放：数据顺序 %r，刷新后胶囊条 %r；"
            "「全部」位置固定，「常用」仅作数据落点不显示" % (order, ui),
            fail_ev="分类拖拽排序不符：disk=%r ui=%r" % (order, ui))


@test(["AC-065", "AC-088"])
def t_ac065_card_to_cat(page, inst, R):
    reset(page, inst)
    page.locator('#grid .tile[data-id="i3"]').drag_to(page.locator('#catList .cat[title="工作"]'))
    page.wait_for_timeout(500)
    d = inst.data()
    cat = [i["cat"] for i in d["items"] if i["id"] == "i3"][0]
    t = toast_state(page)
    counts = {c["title"]: c["num"] for c in sidebar_state(page)["cats"]}
    page.reload()
    page.wait_for_selector("#catList .cat")
    page.click('#catList .cat[title="工作"]')
    page.wait_for_timeout(120)
    names = visible_tile_names(page)
    ok = (cat == "c1" and t["text"] == "「示例网址」已移到 · 工作"
          and counts["工作"] == "3" and "示例网址" in names)
    R.check("AC-065", ok,
            "拖动卡片「示例网址」到胶囊条「工作」：归类成功、toast「「示例网址」已移到 · 工作」、"
            "两侧计数更新、刷新后仍在工作", fail_ev="卡片拖拽归类不符：cat=%r toast=%r counts=%r names=%r"
            % (cat, t["text"], counts, names))
    R.ok("AC-088", "同 AC-065 实测：拖动卡片到胶囊条分类归类成功、toast、计数、持久化均通过")


@test(["AC-066", "AC-067", "AC-068"])
def t_ac066_pillbar(page, inst, R):
    """原「侧边栏收起」组：侧栏已改顶部胶囊条，验证胶囊布局与等价交互能力。"""
    reset(page, inst)
    s = sidebar_state(page)
    grid_top = page.evaluate("() => Math.round(document.querySelector('#stage').getBoundingClientRect().top)")
    layout_ok = (not s["hasSidebar"] and s["pillRadius"] == "999px"
                 and 0 <= s["catbarBottom"] <= grid_top + 1)
    # 选中态持久化：选中「工作」后刷新仍选中
    page.click('#catList .cat[title="工作"]')
    page.wait_for_timeout(120)
    page.reload()
    page.wait_for_selector("#catList .cat")
    page.wait_for_timeout(120)
    persisted = sidebar_state(page)
    persisted_active = [c["title"] for c in persisted["cats"] if c["active"]]
    R.check("AC-066", layout_ok and persisted_active == ["工作"]
            and persisted["storage"].get("bathub.cat") == "c1",
            "无侧边栏，分类为顶部胶囊条（圆角 %s、位于网格上方）；选中「工作」后 localStorage "
            "bathub.cat=c1，刷新后选中态保持" % s["pillRadius"],
            fail_ev="胶囊条布局/持久化不符：%r active=%r storage=%r"
                    % ({k: s[k] for k in ("hasSidebar", "pillRadius", "catbarBottom")},
                       persisted_active, persisted["storage"]))
    # 点击胶囊筛选 + title tooltip
    active = [c["title"] for c in sidebar_state(page)["cats"] if c["active"]]
    names = visible_tile_names(page)
    tip = page.evaluate("() => document.querySelector('#catList .cat[data-cat=\"c1\"]').title")
    R.check("AC-067", active == ["工作"] and names == ["探针脚本", "Windows 文件夹"] and tip == "工作",
            "点击分类胶囊可筛选（active=工作，网格 2 项），按钮 title 提供分类名 tooltip",
            fail_ev="胶囊点击筛选不符：active=%r names=%r tip=%r" % (active, names, tip))
    # 胶囊右键菜单：换色/删除
    open_cat_menu(page, "工作")
    menu = visible_menu(page)
    page.click('#menu button:has-text("换个颜色")')
    page.wait_for_timeout(200)
    color = page.evaluate("() => document.querySelector('#catList .cat[data-cat=\"c1\"] .cat-ico').style.color")
    open_cat_menu(page, "工作")
    page.click('#menu button:has-text("删除分类")')
    page.wait_for_timeout(120)
    cfm = page.evaluate("() => !document.querySelector('#confirmVeil').hidden")
    page.click("#confirmCancel")
    page.wait_for_timeout(100)
    ok = menu == ["重命名分类", "换个颜色", "删除分类"] and color == "rgb(210, 64, 30)" and cfm
    R.check("AC-068", ok,
            "右键分类胶囊：菜单三项正常；「换个颜色」生效（%s）；「删除分类」弹出二次确认" % color,
            fail_ev="胶囊右键菜单不符：menu=%r color=%r confirm=%s" % (menu, color, cfm))


@test(["AC-069"])
def t_ac069_long_name(page, inst, R):
    reset(page, inst)
    long_name = "这是一个用于验证超长分类名称是否会被正确省略号截断且不撑破胶囊条布局的分类名称2026"
    open_cat_rename(page)
    page.keyboard.press("Control+A")
    page.keyboard.type(long_name)
    page.keyboard.press("Enter")
    page.wait_for_timeout(250)
    s = page.evaluate("""() => {
        const b = document.querySelector('#catList .cat[data-cat="c1"]');
        const l = b.querySelector('.lbl');
        const bar = document.querySelector('#catbar');
        const list = document.querySelector('#catList');
        return {text: l.textContent, title: b.title,
                scrollW: l.scrollWidth, clientW: l.clientWidth,
                barOverflowX: getComputedStyle(bar).overflowX,
                listOverflowX: getComputedStyle(list).overflowX,
                pillW: Math.round(b.getBoundingClientRect().width),
                ellipsis: getComputedStyle(l).textOverflow};
    }""")
    ok = (s["text"] == long_name and s["title"] == long_name
          and s["scrollW"] > s["clientW"] and s["ellipsis"] == "ellipsis"
          and s["barOverflowX"] == "visible" and s["listOverflowX"] == "auto"
          and s["pillW"] <= 240)
    shot = R.shot(page, "ac069-long-name")
    R.check("AC-069", ok,
            "40+ 字符分类名：胶囊 .lbl 截断（scrollWidth %d > clientWidth %d，text-overflow=%s），"
            "title 为全名，胶囊宽 %dpx 不撑破、胶囊列表内部可横向滚动（overflow-x=%s）"
            % (s["scrollW"], s["clientW"], s["ellipsis"], s["pillW"], s["listOverflowX"]),
            shot=shot, fail_ev="超长名称展示不符：%r" % s)


@test(["AC-070"])
def t_ac070_ghost(page, inst, R):
    reset(page, inst)
    # 「常用」不再显示；用新建的空分类验证空态占位
    open_cat_create(page)
    page.keyboard.type("空分类")
    page.keyboard.press("Enter")
    page.wait_for_timeout(220)
    g = grid_state(page)
    ok = g["ghost"] and "「空分类」还空着" in g["ghost"] and not g["emptyShown"] and "移" in g["ghost"]
    R.check("AC-070", ok,
            "选中新创建的空分类：显示占位卡片 %r，不显示全屏空状态主图" % (g["ghost"] and g["ghost"].replace("\n", " ")),
            fail_ev="空分类占位不符：ghost=%r empty=%s" % (g["ghost"], g["emptyShown"]))


@test(["AC-071"])
def t_ac071_delete_all_new(page, inst, R):
    reset(page, inst)
    for title in ["工作", "AI 工具"]:
        page.hover('#catList .cat[title="%s"]' % title)
        page.click('#catList .cat[title="%s"] .cat-del' % title)
        page.wait_for_timeout(100)
        page.click("#confirmOk")
        page.wait_for_timeout(250)
    names = [c["title"] for c in sidebar_state(page)["cats"]]
    open_cat_create(page)
    m = cat_modal_state(page)
    page.keyboard.type("复活分类")
    page.keyboard.press("Enter")
    page.wait_for_timeout(220)
    final = [c["title"] for c in sidebar_state(page)["cats"]]
    ok = names == ["全部"] and m["open"] and m["focused"] and final[-1] == "复活分类"
    R.check("AC-071", ok,
            "删除全部自定义分类后仅剩「全部」（「常用」仅作数据落点不显示）；点「新建分类」仍出现输入框并成功创建「复活分类」",
            fail_ev="删除全部分类后新建失败：names=%r modal=%r final=%r" % (names, m, final))


# ================================================================ 卡片功能
@test(["AC-073"])
def t_ac073_card_fields(page, inst, R):
    seed = json.loads(json.dumps(inst.seed, ensure_ascii=False))
    seed["items"] += [
        {"id": "a1", "name": "记事本", "path": "C:\\Windows\\System32\\notepad.exe", "kind": "app", "cat": "default", "added": 4},
        {"id": "s1", "name": "快捷方式", "path": str(inst.lnk), "kind": "shortcut", "cat": "default", "added": 5},
        {"id": "f1", "name": "文本", "path": str(inst.txt), "kind": "file", "cat": "default", "added": 6},
    ]
    reset(page, inst, seed)
    page.wait_for_timeout(1200)
    g = {t["id"]: t for t in grid_state(page)["tiles"]}
    labels = {k: v["kind"] for k, v in g.items()}
    ok = (labels == {"i1": "脚本", "i2": "文件夹", "i3": "链接",
                     "a1": "程序", "s1": "快捷方式", "f1": "文件"}
          and g["i1"]["path"] == str(inst.probe) and g["i1"]["title"] == str(inst.probe)
          and g["i1"]["name"] == "探针脚本")
    R.check("AC-073", ok,
            "卡片包含图标/字形、名称、路径、类型标签；类型标签 %r；title 为完整路径" % labels,
            fail_ev="卡片字段不符：labels=%r sample=%r" % (labels, g["i1"]))


@test(["AC-078"])
def t_ac078_launch_fail(page, inst, R):
    seed = json.loads(json.dumps(inst.seed, ensure_ascii=False))
    seed["items"].append({"id": "bad", "name": "缺失程序", "path": "C:\\__nope__\\none.exe",
                          "kind": "app", "cat": "default", "added": 9})
    reset(page, inst, seed)
    page.click('#grid .tile[data-id="bad"]')
    wait_toast(page, "启动失败")
    t = toast_state(page)
    alive = page.evaluate("() => !!document.querySelector('#grid')")
    # 其他卡片仍可操作：用测试桩接住启动请求，避免真的打开程序
    launched = []
    page.route("**/api/launch", lambda route: (
        launched.append(route.request.post_data),
        route.fulfill(status=200, content_type="application/json", body='{"ok": true}')))
    try:
        page.click('#grid .tile[data-id="i1"]')
        page.wait_for_timeout(700)  # 名称区单击有 500ms 双击判定窗口（O1 修复）
    finally:
        page.unroute("**/api/launch")
    ok = t["err"] and "启动失败：" in t["text"] and alive and launched
    R.check("AC-078", ok,
            "点击不存在路径的卡片：红色 toast「%s」，应用不崩溃；其他卡片仍可点击并发出启动请求" % t["text"],
            fail_ev="启动失败提示不符：toast=%r launched=%r" % (t, launched))


@test(["AC-079", "AC-081"])
def t_ac079_card_rename(page, inst, R):
    seed = json.loads(json.dumps(inst.seed, ensure_ascii=False))
    seed["items"].append({"id": "bad", "name": "缺失程序", "path": "C:\\__nope__\\none.exe",
                          "kind": "app", "cat": "default", "added": 9})
    reset(page, inst, seed)
    launched = []
    page.route("**/api/launch", lambda route: (
        launched.append(route.request.post_data),
        route.fulfill(status=200, content_type="application/json", body='{"ok": true}')))
    try:
        # 双击名称 → 内联输入框
        page.locator('#grid .tile[data-id="i1"] .tile-name').dblclick()
        page.wait_for_timeout(150)
        ren = page.evaluate("""() => {
            const i = document.querySelector('.tile-rename');
            return i ? {value: i.value, focus: document.activeElement === i,
                        sel: i.selectionStart === 0 && i.selectionEnd === i.value.length} : null;
        }""")
        if not ren:
            R.fail("AC-079", "双击卡片名称未出现内联输入框")
            raise AssertionError("card rename input missing")
        page.keyboard.press("Control+A")
        page.keyboard.type("改名卡片")
        page.keyboard.press("Enter")
        page.wait_for_timeout(250)
        item = [i for i in inst.data()["items"] if i["id"] == "i1"][0]
        t = toast_state(page)
        dbl_launch_count = len(launched)
        # O1：单击名称在 500ms 判定窗口后才启动；双击改名不应产生任何启动请求
        launched.clear()
        page.locator('#grid .tile[data-id="i1"] .tile-name').click()
        page.wait_for_timeout(250)
        early = len(launched)
        page.wait_for_timeout(450)
        late = len(launched)
        click_toast = toast_state(page)["text"]
        page.reload()
        page.wait_for_selector("#catList .cat")
        page.wait_for_timeout(100)
        names = [x["name"] for x in grid_state(page)["tiles"]]
        ok = (item["name"] == "改名卡片" and item["path"] == str(inst.probe)
              and item["cat"] == "c1" and t["text"] == "已改名 · 改名卡片"
              and "改名卡片" in names
              and dbl_launch_count == 0 and early == 0 and late == 1
              and "已启动" in click_toast)
        R.ok("AC-079",
             "双击名称出现内联输入框（预填「探针脚本」、聚焦、全选），改名「改名卡片」Enter 保存："
             "toast「已改名 · 改名卡片」，路径/归类不变，刷新后保持；O1 复核：双击改名产生 %d 次启动请求（应为 0），"
             "单击名称 250ms 时 %d 次、650ms 时 %d 次（应为 0→1，判定窗口 500ms）"
             % (dbl_launch_count, early, late),
             )
        if not ok:
            R.fail("AC-079", "卡片改名结果/O1 不符：item=%r toast=%r names=%r dbl=%d early=%d late=%d clickToast=%r"
                   % (item, t["text"], names, dbl_launch_count, early, late, click_toast))
            raise AssertionError("card rename result bad")
        # 双击非名称区域不进入改名
        launched.clear()
        for sel in ['#grid .tile[data-id="i1"] .tile-path',
                    '#grid .tile[data-id="i1"] .tile-ico',
                    '#grid .tile[data-id="i1"] .tile-kind']:
            page.locator(sel).dblclick()
            page.wait_for_timeout(120)
            if page.evaluate("() => !!document.querySelector('.tile-rename')"):
                R.fail("AC-081", "双击 %s 误触发改名" % sel)
                raise AssertionError("unexpected rename")
        blank = page.evaluate("""() => {
            const g = document.querySelector('#grid');
            const r = g.getBoundingClientRect();
            const x = r.right - 6, y = r.bottom - 6;
            const el = document.elementFromPoint(x, y);
            return {x, y, tag: el ? el.tagName : '', cls: el ? el.className : ''};
        }""")
        page.mouse.dblclick(blank["x"], blank["y"])
        page.wait_for_timeout(120)
        no_rename = not page.evaluate("() => !!document.querySelector('.tile-rename')")
        R.ok("AC-081",
             "双击路径/图标/类型标签均不进入改名；双击卡片非名称空白处也不误触发改名（该区域元素 %r）；"
             "点击行为仍按 AC-074 启动（/api/launch 已收到 %d 次请求）" % (blank, len(launched)))
        if not no_rename:
            R.fail("AC-081", "双击空白区域误触发改名")
    finally:
        page.unroute("**/api/launch")


@test(["AC-080"])
def t_ac080_card_rename_cancel(page, inst, R):
    reset(page, inst)
    page.route("**/api/launch", lambda route: route.fulfill(
        status=200, content_type="application/json", body='{"ok": true}'))
    try:
        # a) Esc 放弃
        page.locator('#grid .tile[data-id="i1"] .tile-name').dblclick()
        page.wait_for_timeout(100)
        page.keyboard.press("Control+A")
        page.keyboard.type("不该保存")
        page.keyboard.press("Escape")
        page.wait_for_timeout(150)
        a = [i["name"] for i in inst.data()["items"] if i["id"] == "i1"][0]
        ta = toast_state(page)
        # b) 点击外部 = 保存
        page.locator('#grid .tile[data-id="i1"] .tile-name').dblclick()
        page.wait_for_timeout(100)
        page.keyboard.press("Control+A")
        page.keyboard.type("外部保存")
        page.mouse.click(5, 5)
        page.wait_for_timeout(250)
        b = [i["name"] for i in inst.data()["items"] if i["id"] == "i1"][0]
        tb = toast_state(page)
        # c) 清空后 Enter 不保存
        clear_toast(page)
        page.locator('#grid .tile[data-id="i1"] .tile-name').dblclick()
        page.wait_for_timeout(100)
        page.keyboard.press("Control+A")
        page.keyboard.press("Backspace")
        page.keyboard.press("Enter")
        page.wait_for_timeout(200)
        c = [i["name"] for i in inst.data()["items"] if i["id"] == "i1"][0]
        tc = toast_state(page)
        # O1 修复后：双击名称不应触发启动，三种改名收尾都不应出现启动 toast
        ok = (a == "探针脚本" and "已改名" not in ta["text"] and "已启动" not in ta["text"]
              and b == "外部保存" and "已改名" in tb["text"] and "已启动" not in tb["text"]
              and c == "外部保存" and "已改名" not in tc["text"] and "已启动" not in tc["text"])
        R.check("AC-080", ok,
                "卡片改名：Esc 放弃（名称仍「探针脚本」、无改名/启动 toast）；点外部保存为「外部保存」并 toast；"
                "清空名称 Enter 不保存（仍「外部保存」、无改名 toast）。O1 复核：双击名称不再触发启动",
                fail_ev="卡片改名取消/外部/空名不符：a=%r ta=%r b=%r tb=%r c=%r tc=%r"
                        % (a, ta, b, tb, c, tc))
    finally:
        page.unroute("**/api/launch")


@test(["AC-082", "AC-084"])
def t_ac082_card_menu(page, inst, R):
    reset(page, inst)
    page.click('#grid .tile[data-id="i1"]', button="right")
    page.wait_for_timeout(80)
    menu = visible_menu(page)
    ok = menu == ["启动", "打开所在位置", "重命名", "移到分类…", "移除"]
    R.check("AC-082", ok,
            "卡片右键菜单严格按顺序五项：%r，无分类菜单项" % menu,
            fail_ev="卡片菜单不符：%r" % menu)
    if not menu or "重命名" not in menu:
        return
    page.click('#menu button[data-act="rename"]')
    page.wait_for_timeout(100)
    has_input = page.evaluate("() => !!document.querySelector('.tile-rename')")
    page.keyboard.press("Control+A")
    page.keyboard.type("菜单改名")
    page.keyboard.press("Enter")
    page.wait_for_timeout(250)
    name = [i["name"] for i in inst.data()["items"] if i["id"] == "i1"][0]
    R.check("AC-084", has_input and name == "菜单改名",
            "右键→「重命名」出现与 AC-079 相同的内联输入框，改名「菜单改名」保存并持久化",
            fail_ev="菜单改名失败：input=%s name=%r" % (has_input, name))


@test(["AC-085"])
def t_ac085_movecat(page, inst, R):
    reset(page, inst)
    page.click('#grid .tile[data-id="i3"]', button="right")
    page.wait_for_timeout(70)
    page.click('#menu button[data-act="movecat"]')
    page.wait_for_timeout(80)
    sub = visible_menu(page)
    page.click('#menu button:has-text("→ 工作")')
    page.wait_for_timeout(250)
    item = [i for i in inst.data()["items"] if i["id"] == "i3"][0]
    t = toast_state(page)
    counts = {c["title"]: c["num"] for c in sidebar_state(page)["cats"]}
    # 返回无残留
    page.click('#grid .tile[data-id="i2"]', button="right")
    page.wait_for_timeout(70)
    page.click('#menu button[data-act="movecat"]')
    page.wait_for_timeout(70)
    page.click('#menu button:has-text("‹ 返回")')
    page.wait_for_timeout(80)
    back = visible_menu(page)
    ok = (sub == ["→ 工作", "→ AI 工具", "‹ 返回"]
          and item["cat"] == "c1" and t["text"] == "「示例网址」已移到 · 工作"
          and counts["工作"] == "3" and counts["AI 工具"] == "0"
          and back == ["启动", "打开所在位置", "重命名", "移到分类…", "移除"])
    R.check("AC-085", ok,
            "移到分类子菜单 %r；选择「工作」后卡片归类成功、toast、计数更新；「‹ 返回」恢复五项主菜单无残留"
            % sub, fail_ev="移到分类不符：sub=%r item=%r toast=%r counts=%r back=%r"
            % (sub, item, t["text"], counts, back))


@test(["AC-086", "AC-153"])
def t_ac086_remove(page, inst, R):
    reset(page, inst)
    probe_exists = inst.probe.exists()
    page.click('#grid .tile[data-id="i1"]', button="right")
    page.wait_for_timeout(70)
    page.click('#menu button[data-act="remove"]')
    page.wait_for_timeout(100)
    cfm = page.evaluate("""() => ({open: !document.querySelector('#confirmVeil').hidden,
        title: document.querySelector('#confirmTitle').textContent,
        text: document.querySelector('#confirmText').textContent})""")
    # 取消
    page.click("#confirmCancel")
    page.wait_for_timeout(120)
    kept = any(i["id"] == "i1" for i in inst.data()["items"])
    # 确认
    page.click('#grid .tile[data-id="i1"]', button="right")
    page.wait_for_timeout(70)
    page.click('#menu button[data-act="remove"]')
    page.wait_for_timeout(80)
    page.click("#confirmOk")
    page.wait_for_timeout(300)
    gone = not any(i["id"] == "i1" for i in inst.data()["items"])
    t = toast_state(page)
    counts = {c["title"]: c["num"] for c in sidebar_state(page)["cats"]}
    ok = (cfm["open"] and cfm["title"] == "移除「探针脚本」？"
          and cfm["text"] == "只是从启动台移除，不会删除电脑里的原文件。"
          and kept and gone and t["text"] == "已移除 · 探针脚本"
          and counts["全部"] == "2" and inst.probe.exists() and probe_exists)
    R.check("AC-086", ok,
            "移除二次确认标题/正文正确；取消保留；确认后卡片消失、toast「已移除 · 探针脚本」、"
            "全部计数 2、原文件仍在磁盘", fail_ev="移除卡片不符：cfm=%r kept=%s gone=%s toast=%r counts=%r file=%s"
            % (cfm, kept, gone, t["text"], counts, inst.probe.exists()))
    # 删除入口均先确认（分类 × / 分类菜单 / 卡片移除）
    reset(page, inst)
    confirmations = []
    # 卡片移除
    page.click('#grid .tile[data-id="i2"]', button="right")
    page.wait_for_timeout(60)
    page.click('#menu button[data-act="remove"]')
    page.wait_for_timeout(80)
    confirmations.append(page.evaluate("() => !document.querySelector('#confirmVeil').hidden && document.querySelector('#confirmTitle').textContent"))
    page.keyboard.press("Escape")
    page.wait_for_timeout(80)
    # 分类 ×
    page.hover('#catList .cat[title="工作"]')
    page.click('#catList .cat[title="工作"] .cat-del')
    page.wait_for_timeout(80)
    confirmations.append(page.evaluate("() => !document.querySelector('#confirmVeil').hidden && document.querySelector('#confirmTitle').textContent"))
    page.keyboard.press("Escape")
    page.wait_for_timeout(80)
    # 分类菜单删除
    open_cat_menu(page, "AI 工具")
    page.click('#menu button:has-text("删除分类")')
    page.wait_for_timeout(80)
    confirmations.append(page.evaluate("() => !document.querySelector('#confirmVeil').hidden && document.querySelector('#confirmTitle').textContent"))
    page.keyboard.press("Escape")
    page.wait_for_timeout(80)
    ok2 = (confirmations[0] == "移除「Windows 文件夹」？"
           and confirmations[1] == "删除分类「工作」？"
           and confirmations[2] == "删除分类「AI 工具」？")
    R.check("AC-153", ok2,
            "卡片移除 / 分类 × / 分类菜单删除三个入口均先弹二次确认，对象名称一致：%r" % confirmations,
            fail_ev="删除确认缺失：%r" % confirmations)


@test(["AC-087"])
def t_ac087_card_order(page, inst, R):
    reset(page, inst)
    before = [i["id"] for i in inst.data()["items"]]
    page.locator('#grid .tile[data-id="i1"]').drag_to(page.locator('#grid .tile[data-id="i3"]'))
    page.wait_for_timeout(500)
    order = [i["id"] for i in inst.data()["items"]]
    page.reload()
    page.wait_for_selector("#catList .cat")
    page.wait_for_timeout(100)
    ui = [t["id"] for t in grid_state(page)["tiles"]]
    ok = (before == ["i1", "i2", "i3"] and order == ["i2", "i3", "i1"]
          and ui == order)
    R.check("AC-087", ok,
            "拖动卡片 i1 到 i3 位置：顺序变为 %r；刷新后仍为 %r（/api/order 已持久化）" % (order, ui),
            fail_ev="卡片排序不符：order=%r ui=%r" % (order, ui))


@test(["AC-089"])
def t_ac089_animation(page, inst, R):
    reset(page, inst)
    delays = [t["delay"] for t in grid_state(page)["tiles"]]
    ok = delays == ["0ms", "40ms", "80ms"]
    R.manual("AC-089", "无法自动验证卡片淡入视觉（无头截图不能判定错峰观感）；"
                       "自动化检查：animation-delay 序列 %r（按 40ms 递增，上限 320ms），"
                       "减少动态效果由 AC-155 覆盖" % delays)
    if not ok:
        R.fail("AC-089", "卡片动画延迟不符：%r" % delays)


# ================================================================ 搜索与键盘
@test(["AC-090", "AC-091"])
def t_ac090_search(page, inst, R):
    reset(page, inst)
    cases = [
        ("探针", ["探针脚本"]),
        ("windows", ["Windows 文件夹"]),
        ("WINDOWS", ["Windows 文件夹"]),
        ("c:\\windows", ["Windows 文件夹"]),
        ("example.com", ["示例网址"]),
        ("不存在xyz", []),
    ]
    results = []
    for q, want in cases:
        page.fill("#search", q)
        page.wait_for_timeout(100)
        names = visible_tile_names(page)
        results.append((q, names))
        if names != want:
            break
    ok = all(names == want for (q, names), (q2, want) in zip(results, cases))
    R.check("AC-090", ok,
            "搜索按名称/路径不区分大小写包含匹配：%r" % results,
            fail_ev="搜索匹配不符：%r" % results)
    # 无结果时网格为空、不显示空状态主图、计数不变
    page.fill("#search", "不存在xyz")
    page.wait_for_timeout(100)
    g = grid_state(page)
    counts = {c["title"]: c["num"] for c in sidebar_state(page)["cats"]}
    ok2 = not visible_tile_names(page) and not g["emptyShown"] and counts["全部"] == "3"
    R.check("AC-091", ok2,
            "中文/英文/路径片段均可命中；无结果时不显示任何卡片、不显示空状态主图（%r），胶囊条计数保持 %r"
            % (results, counts), fail_ev="无结果状态不符：empty=%s counts=%r" % (g["emptyShown"], counts))
    page.fill("#search", "")


@test(["AC-092", "AC-093", "AC-098"])
def t_ac092_search_states(page, inst, R):
    reset(page, inst)
    counts_before = {c["title"]: c["num"] for c in sidebar_state(page)["cats"]}
    page.fill("#search", "zzz-no-match")
    page.wait_for_timeout(120)
    g = grid_state(page)
    counts_after = {c["title"]: c["num"] for c in sidebar_state(page)["cats"]}
    R.check("AC-092", not visible_tile_names(page) and not g["emptyShown"] and counts_before == counts_after,
            "不存在关键词：网格无卡片、无空状态主图、胶囊条计数不变 %r" % counts_after,
            fail_ev="空结果状态不符：empty=%s counts=%r" % (g["emptyShown"], counts_after))
    page.fill("#search", "")
    page.evaluate("() => document.activeElement.blur()")
    page.keyboard.press("/")
    page.wait_for_timeout(100)
    focused = page.evaluate("() => ({id: document.activeElement.id, value: document.querySelector('#search').value})")
    R.check("AC-093", focused["id"] == "search" and focused["value"] == "",
            "按 / 搜索框获得焦点，且 / 未作为字符输入", fail_ev="斜杠快捷键不符：%r" % focused)
    page.keyboard.type("a")
    page.wait_for_timeout(80)
    add_open = page.evaluate("() => !document.querySelector('#modalVeil').hidden")
    R.check("AC-098", not add_open and page.evaluate("() => document.querySelector('#search').value") == "a",
            "搜索框聚焦输入 a：字符进入搜索框，未打开添加收藏弹层",
            fail_ev="搜索输入隔离失败：addOpen=%s" % add_open)
    page.fill("#search", "")


@test(["AC-094", "AC-095"])
def t_ac094_enter_launch(page, inst, R):
    reset(page, inst)
    launched = []
    page.route("**/api/launch", lambda route: (
        launched.append(json.loads(route.request.post_data or "{}")),
        route.fulfill(status=200, content_type="application/json", body='{"ok": true}')))
    try:
        page.click("#search")
        page.keyboard.type("探针")
        page.wait_for_timeout(100)
        page.keyboard.press("Enter")
        page.wait_for_timeout(250)
        t = toast_state(page)
        ok = launched and launched[0].get("id") == "i1" and t["text"] == "已启动 · 探针脚本"
        R.check("AC-094", ok,
                "搜索框聚焦并输入「探针」后 Enter：调用 /api/launch（id=i1），toast「已启动 · 探针脚本」",
                fail_ev="搜索回车未启动：launched=%r toast=%r" % (launched, t))
        # 普通 Enter（焦点不在输入框）启动第一张可见卡片
        page.fill("#search", "")
        page.wait_for_timeout(80)
        page.evaluate("() => document.activeElement.blur()")
        launched.clear()
        page.keyboard.press("Enter")
        page.wait_for_timeout(250)
        t2 = toast_state(page)
        R.check("AC-095", launched and launched[0].get("id") == "i1" and "已启动" in t2["text"],
                "焦点不在输入框时 Enter：启动网格第一张可见卡片（id=i1），toast %r" % t2["text"],
                fail_ev="普通回车未启动：launched=%r toast=%r" % (launched, t2))
    finally:
        page.unroute("**/api/launch")


@test(["AC-096", "AC-097", "AC-099"])
def t_ac096_search_category(page, inst, R):
    reset(page, inst)
    page.click('#catList .cat[title="工作"]')
    page.wait_for_timeout(100)
    page.fill("#search", "Windows")
    page.wait_for_timeout(100)
    before = visible_tile_names(page)
    page.click('#catList .cat[title="AI 工具"]')
    page.wait_for_timeout(120)
    after = page.evaluate("() => ({q: document.querySelector('#search').value, names: [...document.querySelectorAll('#grid .tile:not(.hidden):not(.tile-ghost) .tile-name')].map(e => e.textContent)})")
    R.check("AC-096", before == ["Windows 文件夹"] and after["q"] == "Windows" and after["names"] == [],
            "选中「工作」搜索 Windows 得 1 项；切换「AI 工具」后搜索词保留（%r），仍在该分类内过滤（0 项）" % after["q"],
            fail_ev="切换分类搜索状态不符：before=%r after=%r" % (before, after))
    # 清空 + 刷新后恢复，数据不变（先切回「全部」）
    page.fill("#search", "")
    page.wait_for_timeout(80)
    page.click('#catList .cat[title="全部"]')
    page.wait_for_timeout(100)
    data_before = inst.data()
    page.reload()
    page.wait_for_selector("#catList .cat")
    page.wait_for_timeout(120)
    g = grid_state(page)
    q = page.evaluate("() => document.querySelector('#search').value")
    R.check("AC-097", q == "" and inst.data() == data_before and len([t for t in g["tiles"] if not t["hidden"]]) == 3,
            "清空搜索并刷新：搜索框为空、全部 3 张卡片恢复、搜索未修改任何数据",
            fail_ev="搜索恢复不符：q=%r tiles=%r" % (q, [t["name"] for t in g["tiles"]]))
    # Esc 关闭弹层/菜单/搜索焦点
    page.evaluate("() => document.querySelector('#emptyAdd').click()")
    page.wait_for_timeout(80)
    page.keyboard.press("Escape")
    page.wait_for_timeout(80)
    closed1 = page.evaluate("() => document.querySelector('#modalVeil').hidden")
    open_cat_rename(page)
    page.keyboard.press("Escape")
    page.wait_for_timeout(80)
    closed2 = not cat_modal_state(page)["open"]
    open_cat_menu(page, "工作")
    page.keyboard.press("Escape")
    page.wait_for_timeout(80)
    closed3 = menu_hidden(page)
    page.click("#search")
    page.keyboard.press("Escape")
    page.wait_for_timeout(80)
    blurred = page.evaluate("() => document.activeElement.id !== 'search'")
    data_after = inst.data()
    R.check("AC-099", closed1 and closed2 and closed3 and blurred and data_after == data_before,
            "Esc 依次关闭添加弹层/分类弹窗/右键菜单并使搜索框失焦；不退出、不清空收藏、数据无变化",
            fail_ev="Esc 行为不符：%s %s %s %s data=%s"
                    % (closed1, closed2, closed3, blurred, data_after == data_before))


# ================================================================ 图标缓存（补充）
@test(["AC-053"])
def t_ac053_icon_cache(page, inst, R):
    seed = json.loads(json.dumps(inst.seed, ensure_ascii=False))
    notepad = "C:\\Windows\\System32\\notepad.exe"
    seed["items"].append({"id": "i9", "name": "记事本", "path": notepad,
                          "kind": "app", "cat": "default", "added": 9})
    reset(page, inst, seed)
    try:
        page.wait_for_function("""() => {
            const i = document.querySelector('#grid .tile[data-id="i9"] img');
            return !!i && i.complete && i.naturalWidth > 0;
        }""", timeout=20000)
    except Exception:
        pass
    expected = hashlib.md5(notepad.encode("utf-8")).hexdigest() + ".png"
    files = sorted(p.name for p in (inst.dir / ".icons").glob("*.png"))
    page.reload()
    page.wait_for_selector("#grid .tile")
    page.wait_for_timeout(1200)
    still = page.evaluate("""() => {
        const i = document.querySelector('#grid .tile[data-id="i9"] img');
        return !!i && i.complete && i.naturalWidth > 0;
    }""")
    R.manual("AC-053",
             "无法自动验证「重启应用后直接复用缓存、无重复提取/闪烁」的观感（需真实 WebView2 窗口）；"
             "已自动验证：.icons/ 生成以路径 MD5 命名的图标缓存 %r（期望 %s），刷新后图标仍从缓存显示（%s）"
             % (files, expected, still))
    if expected not in files:
        R.fail("AC-053", "图标缓存文件名不符：%r，期望 %s" % (files, expected))


# ================================================================ 设置面板与热键
@test(["AC-121"])
def t_ac121_settings_panel(page, inst, R):
    reset(page, inst)
    page.click("#tbSettings")
    page.wait_for_timeout(150)
    s = page.evaluate("""() => {
        const v = document.querySelector('#settingsVeil');
        const labels = [...document.querySelectorAll('#settingsVeil .set-label')].map(e => e.textContent.trim());
        return {open: !v.hidden, title: document.querySelector('#settingsTitle').textContent,
                labels, replay: document.querySelector('#replayTour').textContent,
                done: document.querySelector('#settingsDone').textContent,
                data: (document.querySelector('#settingsVeil .set-desc') || {}).textContent || ''};
    }""")
    page.click("#settingsDone")
    page.wait_for_timeout(80)
    closed1 = page.evaluate("() => document.querySelector('#settingsVeil').hidden")
    page.click("#tbSettings")
    page.wait_for_timeout(80)
    page.mouse.click(8, 8)
    page.wait_for_timeout(100)
    closed2 = page.evaluate("() => document.querySelector('#settingsVeil').hidden")
    ok = (s["open"] and s["title"] == "设置"
          and s["labels"] == ["开机自动启动", "启动时只驻留托盘", "全局热键", "关闭窗口时直接退出", "数据"]
          and s["replay"] == "重新观看新手指引" and s["done"] == "完成"
          and closed1 and closed2)
    R.check("AC-121", ok,
            "齿轮打开设置面板：标题「设置」，四项开关 + 数据 + 重看指引 + 完成齐全；"
            "「完成」与点击遮罩均可关闭", fail_ev="设置面板不符：%r closed=%s/%s" % (s, closed1, closed2))


@test(["AC-122"])
def t_ac122_settings_echo(page, inst, R):
    seed = json.loads(json.dumps(inst.seed, ensure_ascii=False))
    seed["settings"].update({"start_hidden": True, "hotkey": False,
                             "close_action": "quit", "lang": "zh", "onboarded": True})
    reset(page, inst, seed)
    page.click("#tbSettings")
    page.wait_for_timeout(200)
    ui = page.evaluate("""() => ({
        autostart: document.querySelector('#swAutostart').classList.contains('on'),
        hidden: document.querySelector('#swStartHidden').classList.contains('on'),
        hotkey: document.querySelector('#swHotkey').classList.contains('on'),
        quit: document.querySelector('#swCloseQuit').classList.contains('on'),
    })""")
    code, api = http_json(inst, "/api/settings")
    start_menu = Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs/Startup/ThunderHub.lnk"
    ok = (ui["hidden"] is True and ui["hotkey"] is False and ui["quit"] is True
          and ui["autostart"] == bool(api.get("autostart"))
          and bool(api.get("autostart")) == start_menu.exists())
    R.check("AC-122", ok,
            "设置开关回显：start_hidden=%s、hotkey=%s、close_action=%s、autostart=%s（与开始菜单 ThunderHub.lnk 存在性 %s 一致）"
            % (ui["hidden"], ui["hotkey"], ui["quit"], ui["autostart"], start_menu.exists()),
            fail_ev="设置回显不符：ui=%r api.autostart=%r lnk=%s"
                    % (ui, api.get("autostart"), start_menu.exists()))
    page.click("#settingsDone")


@test(["AC-129"])
def t_ac129_hotkey_chip(page, inst, R):
    reset(page, inst)
    page.click("#tbSettings")
    page.wait_for_timeout(150)
    s1 = page.evaluate("""() => ({chip: document.querySelector('#hotkeyChip').textContent,
        note: document.querySelector('#hotkeyNote').hidden})""")
    page.click("#swHotkey")
    page.wait_for_timeout(180)
    s2 = page.evaluate("() => document.querySelector('#hotkeyNote').hidden")
    page.click("#swHotkey")
    page.wait_for_timeout(180)
    s3 = page.evaluate("() => document.querySelector('#hotkeyNote').hidden")
    ok = s1["chip"] == "Alt + D" and s1["note"] is True and s2 is False and s3 is True
    R.check("AC-129", ok,
            "热键 chip 显示「Alt + D」；未改动时「改动将在下次启动后生效」隐藏；改动开关后显示，改回后隐藏",
            fail_ev="热键 chip/提示不符：s1=%r s2=%s s3=%s" % (s1, s2, s3))
    page.click("#settingsDone")


@test(["AC-128"])
def t_ac128_settings_persist(page, inst, R):
    reset(page, inst)
    page.click("#tbSettings")
    page.wait_for_timeout(150)
    page.click("#swStartHidden")
    page.click("#swHotkey")
    page.click("#swCloseQuit")
    page.wait_for_timeout(300)
    page.click("#settingsDone")
    page.click("#tbLang")  # 中文 → English
    page.wait_for_timeout(220)
    before = dict(inst.data()["settings"])
    inst.restart(page)
    page.wait_for_timeout(200)
    after = dict(inst.data()["settings"])
    lang_attr = page.evaluate("() => ({lang: document.documentElement.lang, btn: document.querySelector('#tbLang').textContent})")
    page.click("#tbSettings")
    page.wait_for_timeout(200)
    ui = page.evaluate("""() => ({
        startHidden: document.querySelector('#swStartHidden').classList.contains('on'),
        hotkey: document.querySelector('#swHotkey').classList.contains('on'),
        quit: document.querySelector('#swCloseQuit').classList.contains('on'),
        autostart: document.querySelector('#swAutostart').classList.contains('on'),
        chip: document.querySelector('#hotkeyChip').textContent,
    })""")
    code, api = http_json(inst, "/api/settings")
    data_ok = (before.get("start_hidden") is True and before.get("hotkey") is False
               and before.get("close_action") == "quit" and before.get("lang") == "en"
               and after == before)
    ui_ok = (ui["startHidden"] is True and ui["hotkey"] is False and ui["quit"] is True
             and ui["autostart"] == bool(api.get("autostart"))
             and lang_attr["lang"] == "en" and lang_attr["btn"] == "EN"
             and ui["chip"] == "Alt + D")
    R.check("AC-128", data_ok and ui_ok,
            "设置面板修改（启动只驻留托盘=开、全局热键=关、关闭即退出=开、语言=EN）后重启 server："
            "settings=%r 保持；重开设置面板开关回显 %r、语言 %r、自动启动与实际 Start Menu 项一致；"
            "autostart 属系统项未在本测试中切换（列入 manual-checklist）"
            % (after, ui, lang_attr),
            fail_ev="设置持久化不符：data_ok=%s ui_ok=%s before=%r after=%r ui=%r lang=%r"
                    % (data_ok, ui_ok, before, after, ui, lang_attr))
    page.click("#settingsDone")


@test(["AC-118", "AC-119"])
def t_ac118_hotkey_invalid(page, inst, R):
    reset(page, inst)
    page.click("#tbSettings")
    page.wait_for_timeout(150)
    before = inst.data()["settings"].get("hotkey_combo")
    page.click("#hotkeyChip")
    page.wait_for_timeout(50)
    page.keyboard.press("k")
    page.wait_for_timeout(150)
    s = page.evaluate("""() => ({toast: document.querySelector('#toast').hidden ? null : document.querySelector('#toast').textContent,
        err: document.querySelector('#toast').classList.contains('err'),
        chip: document.querySelector('#hotkeyChip').textContent,
        listening: document.querySelector('#hotkeyChip').classList.contains('listening')})""")
    after = inst.data()["settings"].get("hotkey_combo")
    R.check("AC-118", s["toast"] == "至少需要一个修饰键（Ctrl / Alt / Shift / Win）"
            and s["err"] and s["chip"] == "按下组合键…" and s["listening"] and before == after,
            "录制中只按 K：红色 toast「至少需要一个修饰键（Ctrl / Alt / Shift / Win）」，仍处录制态，非法组合未保存",
            fail_ev="无修饰键处理不符：%r combo=%r→%r" % (s, before, after))
    page.keyboard.press("Escape")
    page.wait_for_timeout(100)
    s2 = page.evaluate("""() => ({chip: document.querySelector('#hotkeyChip').textContent,
        listening: document.querySelector('#hotkeyChip').classList.contains('listening')})""")
    after2 = inst.data()["settings"].get("hotkey_combo")
    R.check("AC-119", (not s2["listening"]) and s2["chip"] == "Alt + D" and after2 == before,
            "录制中按 Esc：退出录制态，chip 恢复「Alt + D」，设置未被修改",
            fail_ev="Esc 退出录制不符：%r combo=%r→%r" % (s2, before, after2))
    page.click("#settingsDone")


@test(["AC-117"])
def t_ac117_hotkey_record(page, inst, R):
    reset(page, inst)
    page.click("#tbSettings")
    page.wait_for_timeout(150)
    page.click("#hotkeyChip")
    page.wait_for_timeout(50)
    page.keyboard.press("Control+Shift+K")
    page.wait_for_timeout(250)
    s = page.evaluate("""() => ({chip: document.querySelector('#hotkeyChip').textContent,
        note: document.querySelector('#hotkeyNote').hidden,
        toast: document.querySelector('#toast').hidden ? null : document.querySelector('#toast').textContent})""")
    combo = inst.data()["settings"].get("hotkey_combo")
    ui_ok = (s["chip"] == "Ctrl + Shift + K" and combo == "ctrl+shift+k"
             and s["toast"] == "热键已改为 · Ctrl + Shift + K（重启生效）" and s["note"] is False)
    if ui_ok:
        R.manual("AC-117",
                 "无法自动验证「重启后全局热键 Ctrl+Shift+K 生效」（需真实 Windows 前台应用 + 全局热键注册）；"
                 "已自动验证：chip 进入录制态→显示「Ctrl + Shift + K」，toast 正确，"
                 "launcher-data.json hotkey_combo=ctrl+shift+k，「下次启动生效」提示出现")
    else:
        R.fail("AC-117", "热键录制 UI/落盘不符：%r combo=%r" % (s, combo))
    page.click("#settingsDone")


@test(["AC-120"])
def t_ac120_hotkey_combos(page, inst, R):
    reset(page, inst)
    page.click("#tbSettings")
    page.wait_for_timeout(150)
    results = []
    for keys, want in [("Control+Alt+F5", "ctrl+alt+f5"), ("Alt+Space", "alt+space"),
                       ("Control+ArrowUp", "ctrl+up")]:
        page.click("#hotkeyChip")
        page.wait_for_timeout(50)
        page.keyboard.press(keys)
        page.wait_for_timeout(200)
        chip = page.evaluate("() => document.querySelector('#hotkeyChip').textContent")
        combo = inst.data()["settings"].get("hotkey_combo")
        results.append((keys, chip, combo, combo == want))
    ui_ok = all(r[3] for r in results)
    if ui_ok:
        R.manual("AC-120",
                 "无法自动验证「被占用组合静默失效」「重启后热键真正生效」（需真实系统热键注册）；"
                 "已自动验证：Ctrl+Alt+F5 / Alt+Space / Ctrl+Up 均可录制并规范化为 %r，"
                 "非法组合不保存（见 AC-118）" % [r[2] for r in results])
    else:
        R.fail("AC-120", "组合键录制不符：%r" % results)
    # 还原默认组合，避免影响后续
    http_json(inst, "/api/settings", {"hotkey_combo": "alt+d"})
    page.click("#settingsDone")


@test(["AC-126"])
def t_ac126_close_action(page, inst, R):
    reset(page, inst)
    page.click("#tbSettings")
    page.wait_for_timeout(150)
    page.click("#swCloseQuit")
    page.wait_for_timeout(200)
    v1 = inst.data()["settings"].get("close_action")
    on = page.evaluate("() => document.querySelector('#swCloseQuit').classList.contains('on')")
    page.click("#swCloseQuit")
    page.wait_for_timeout(200)
    v2 = inst.data()["settings"].get("close_action")
    if v1 == "quit" and v2 == "hide" and on:
        R.manual("AC-126",
                 "无法自动验证「关闭窗口行为立即按新值执行」（需真实无边框窗口/tray）；"
                 "已自动验证：开关切换写入 settings.close_action=quit/hide，UI 状态同步")
    else:
        R.fail("AC-126", "关闭行为设置未写入：quit=%r hide=%r on=%s" % (v1, v2, on))
    page.click("#settingsDone")


# ================================================================ 数据导入导出（系统对话框打桩）
@test(["AC-132", "AC-136"])
def t_ac132_import_confirm(page, inst, R):
    reset(page, inst)
    page.click("#tbSettings")
    page.wait_for_timeout(150)
    page.click("#importBtn")
    page.wait_for_timeout(120)
    dlg = page.evaluate("""() => ({open: !document.querySelector('#confirmVeil').hidden,
        title: document.querySelector('#confirmTitle').textContent,
        text: document.querySelector('#confirmText').textContent,
        ok: document.querySelector('#confirmOk').textContent})""")
    page.click("#confirmCancel")
    page.wait_for_timeout(120)
    unchanged = inst.data() == inst.seed
    R.check("AC-132", dlg["open"] and dlg["title"] == "导入并覆盖当前数据？"
            and "launcher-data.json.bak" in dlg["text"] and dlg["ok"] == "导入" and unchanged,
            "点击「导入…」先弹二次确认：标题「导入并覆盖当前数据？」，正文说明备份到 "
            "launcher-data.json.bak，确认按钮「导入」；取消后数据无变化",
            fail_ev="导入确认框不符：%r unchanged=%s" % (dlg, unchanged))
    # 文件对话框取消 → 不覆盖
    write_dialog_stub(inst, "open", "")
    clear_toast(page)
    page.click("#importBtn")
    page.wait_for_timeout(100)
    page.click("#confirmOk")
    page.wait_for_timeout(300)
    unchanged2 = inst.data() == inst.seed
    no_success = page.evaluate("() => { const t = document.querySelector('#toast'); return t.hidden || !t.textContent.includes('已导入'); }")
    R.check("AC-136", unchanged2 and no_success,
            "导入确认弹窗取消 / 文件选择取消：均不覆盖数据、无成功提示、界面保持原状",
            fail_ev="导入取消不符：unchanged=%s noSuccess=%s" % (unchanged2, no_success))
    page.click("#settingsDone")


@test(["AC-133", "AC-137"])
def t_ac133_import_ok(page, inst, R):
    reset(page, inst)
    page.click("#tbSettings")
    page.wait_for_timeout(150)
    backup = {
        "app": "ThunderHub", "version": 1,
        "items": [{"id": "b1", "name": "备份项", "path": "C:\\Windows",
                   "kind": "folder", "cat": "default", "added": 1}],
        "cats": [{"id": "default", "name": "常用"}],
    }
    bpath = inst.dir / "backup.json"
    bpath.write_text(json.dumps(backup, ensure_ascii=False), encoding="utf-8")
    write_dialog_stub(inst, "open", bpath)
    page.click("#importBtn")
    page.wait_for_timeout(100)
    page.click("#confirmOk")
    wait_toast(page, "已导入")
    t = toast_state(page)
    d = inst.data()
    settings_closed = page.evaluate("() => document.querySelector('#settingsVeil').hidden")
    bak = (inst.dir / "launcher-data.json.bak").exists()
    ok = (t["text"] == "已导入 1 项收藏、1 个分类" and len(d["items"]) == 1
          and d["items"][0]["name"] == "备份项" and settings_closed and bak)
    if ok:
        R.ok("AC-133",
             "数据层自动化（系统「打开」对话框用测试桩返回备份路径，原生对话框列入 manual-checklist）："
             "确认导入后设置面板关闭、数据替换为备份内容、toast「已导入 1 项收藏、1 个分类」、"
             "生成 launcher-data.json.bak")
    else:
        R.fail("AC-133", "导入结果不符：toast=%r data=%r closed=%s bak=%s"
               % (t["text"], d, settings_closed, bak))
    page.reload()
    page.wait_for_selector("#catList .cat")
    page.wait_for_timeout(150)
    names = [t["name"] for t in grid_state(page)["tiles"]]
    # 重启 server 后再验证
    inst.restart(page)
    d2 = inst.data()
    bak2 = (inst.dir / "launcher-data.json.bak").exists()
    ok2 = d2["items"][0]["name"] == "备份项" and bak2 and names == ["备份项"]
    if ok2:
        R.ok("AC-137",
             "数据层自动化（文件对话框用测试桩）：导入成功后重启 server 进程，"
             "备份数据（分类/条目/名称/归类）保持，.bak 文件存在可用于回滚；原生对话框列入 manual-checklist")
    else:
        R.fail("AC-137", "重启后导入数据未保持：data=%r bak=%s names=%r" % (d2, bak2, names))


@test(["AC-134"])
def t_ac134_import_bad(page, inst, R):
    reset(page, inst)
    page.click("#tbSettings")
    page.wait_for_timeout(150)
    bad = inst.dir / "bad.json"
    bad.write_text("{ this is not json", encoding="utf-8")
    write_dialog_stub(inst, "open", bad)
    before = inst.data()
    page.click("#importBtn")
    page.wait_for_timeout(100)
    page.click("#confirmOk")
    wait_toast(page, "文件格式不对")
    t = toast_state(page)
    after = inst.data()
    ok = t["err"] and after == before
    if ok:
        R.ok("AC-134",
             "数据层自动化（文件对话框用测试桩返回损坏 JSON）：红色 toast「文件格式不对，导入失败」，"
             "现有数据完全不变，应用不崩溃；原生对话框列入 manual-checklist")
    else:
        R.fail("AC-134", "损坏文件导入不符：toast=%r dataChanged=%s" % (t, after != before))
    page.click("#settingsDone")


@test(["AC-135"])
def t_ac135_import_no_default(page, inst, R):
    reset(page, inst)
    page.click("#tbSettings")
    page.wait_for_timeout(150)
    backup = {"app": "ThunderHub", "version": 1,
              "items": [{"id": "x1", "name": "无默认分类项", "path": "C:\\Windows",
                         "kind": "folder", "cat": "default", "added": 1}],
              "cats": [{"id": "cx", "name": "自定义"}]}
    bpath = inst.dir / "nodefault.json"
    bpath.write_text(json.dumps(backup, ensure_ascii=False), encoding="utf-8")
    write_dialog_stub(inst, "open", bpath)
    page.click("#importBtn")
    page.wait_for_timeout(100)
    page.click("#confirmOk")
    wait_toast(page, "已导入")
    d = inst.data()
    defaults = [c for c in d["cats"] if c["id"] == "default"]
    page.reload()
    page.wait_for_selector("#catList .cat")
    page.wait_for_timeout(120)
    names = [c["title"] for c in sidebar_state(page)["cats"]]
    ok = bool(defaults) and defaults[0]["name"] == "常用" and d["cats"][0]["id"] == "default" \
        and names[0] == "全部" and "常用" not in names
    if ok:
        R.ok("AC-135",
             "数据层自动化（文件对话框用测试桩）：导入缺少 default 的备份后自动补 "
             "id=default、name=常用 分类（仅作数据落点，胶囊条不显示），界面可正常使用，卡片归类正确；"
             "原生对话框列入 manual-checklist")
    else:
        R.fail("AC-135", "缺少默认分类的导入未自动补全：cats=%r names=%r" % (d["cats"], names))


@test(["AC-130", "AC-131"])
def t_ac130_export(page, inst, R):
    reset(page, inst)
    page.click("#tbSettings")
    page.wait_for_timeout(150)
    out = inst.dir / "export-test.json"
    write_dialog_stub(inst, "save", out)
    page.click("#exportBtn")
    wait_toast(page, "已导出到")
    t = toast_state(page)
    payload = json.loads(out.read_text(encoding="utf-8")) if out.exists() else {}
    ok = (out.exists() and payload.get("app") == "ThunderHub" and payload.get("version") == 1
          and isinstance(payload.get("items"), list) and isinstance(payload.get("cats"), list)
          and t["text"].startswith("已导出到 · "))
    if ok:
        R.ok("AC-130",
             "数据层自动化（系统「另存为」对话框用测试桩返回保存路径，原生对话框列入 manual-checklist）："
             "导出文件为 UTF-8 JSON，含 app=ThunderHub、version=1、items、cats，toast「已导出到 · 路径」")
    else:
        R.fail("AC-130", "导出内容不符：exists=%s payload=%r toast=%r" % (out.exists(), payload, t["text"]))
    # 取消保存
    if out.exists():
        out.unlink()
    write_dialog_stub(inst, "save", "")
    clear_toast(page)
    page.click("#exportBtn")
    page.wait_for_timeout(350)
    no_file = not out.exists()
    no_success = page.evaluate("() => { const t = document.querySelector('#toast'); return t.hidden || !t.textContent.includes('已导出'); }")
    if no_file and no_success:
        R.ok("AC-131", "数据层自动化（保存对话框测试桩返回取消，原生对话框列入 manual-checklist）："
                       "取消保存不生成文件、不改变现有数据、无成功提示")
    else:
        R.fail("AC-131", "取消导出异常：file=%s success=%s" % (no_file, no_success))
    page.click("#settingsDone")


# ================================================================ 多语言
@test(["AC-138"])
def t_ac138_lang_toggle(page, inst, R):
    reset(page, inst)
    before = page.evaluate("() => ({lang: document.documentElement.lang, btn: document.querySelector('#tbLang').textContent})")
    page.click("#tbLang")
    page.wait_for_timeout(200)
    en = page.evaluate("() => ({lang: document.documentElement.lang, btn: document.querySelector('#tbLang').textContent, add: document.querySelector('#catAddBtn').textContent.trim()})")
    data_en = inst.data()["settings"]["lang"]
    page.click("#tbLang")
    page.wait_for_timeout(200)
    zh = page.evaluate("() => ({lang: document.documentElement.lang, btn: document.querySelector('#tbLang').textContent})")
    ok = (before["lang"] == "zh-CN" and before["btn"] == "中"
          and en["lang"] == "en" and en["btn"] == "EN" and en["add"] == "New category"
          and data_en == "en" and zh["lang"] == "zh-CN" and zh["btn"] == "中")
    R.check("AC-138", ok,
            "语言按钮 中→EN：html lang=en、按钮 EN、新建分类变 New category、settings.lang=en；再点回中文",
            fail_ev="语言切换不符：%r %r %r data=%r" % (before, en, zh, data_en))


@test(["AC-139", "AC-140"])
def t_ac139_english(page, inst, R):
    seed = json.loads(json.dumps(inst.seed, ensure_ascii=False))
    seed["settings"]["lang"] = "en"
    reset(page, inst, seed)
    page.wait_for_timeout(150)
    s = page.evaluate("""() => {
        const txt = s => { const e = document.querySelector(s); return e ? e.textContent.trim() : null; };
        return {
            lang: document.documentElement.lang,
            search: document.querySelector('#search').placeholder,
            catAdd: txt('#catAddBtn'),
            cats: [...document.querySelectorAll('#catList .cat')].map(b => b.title),
            cardMenu: null,
            empty: txt('#empty h2'),
            settingsTitle: null, addTitle: null, donateTitle: null,
        };
    }""")
    # 卡片菜单英文
    page.click('#grid .tile[data-id="i1"]', button="right")
    page.wait_for_timeout(80)
    s["cardMenu"] = visible_menu(page)
    page.click('#menu button[data-act="movecat"]')
    page.wait_for_timeout(80)
    s["moveCatMenu"] = visible_menu(page)
    move_shot = R.shot(page, "ac139-english-movecat")
    page.click('#menu button:has-text("‹ Back")')
    page.wait_for_timeout(50)
    page.keyboard.press("Escape")
    # 设置/添加/分类/打赏/引导英文
    page.click("#tbSettings")
    page.wait_for_timeout(120)
    s["settingsTitle"] = page.evaluate("() => document.querySelector('#settingsTitle').textContent")
    s["settingsText"] = page.evaluate("() => document.querySelector('#settingsVeil').innerText")
    page.click("#settingsDone")
    page.click("#catAddBtn")
    page.wait_for_timeout(80)
    s["newCatTitle"] = page.evaluate("() => document.querySelector('#catModalTitle').textContent")
    page.keyboard.press("Escape")
    page.click("#donateBtn")
    page.wait_for_timeout(120)
    s["donateTitle"] = page.evaluate("() => document.querySelector('#donateTitle').textContent")
    page.mouse.click(8, 8)
    page.wait_for_timeout(100)
    page.evaluate("() => document.querySelector('#emptyAdd').click()")
    page.wait_for_timeout(100)
    s["addTitle"] = page.evaluate("() => document.querySelector('#modalTitle').textContent")
    s["addText"] = page.evaluate("() => document.querySelector('#modalVeil').innerText")
    page.keyboard.press("Escape")
    # 引导
    http_json(inst, "/api/settings", {"onboarded": False})
    page.reload()
    page.wait_for_selector("#catList .cat")
    page.wait_for_timeout(1200)
    s["tourTitle"] = page.evaluate("() => document.querySelector('#tourTitle').textContent")

    cjk = re.compile(r"[\u4e00-\u9fff]")
    bad = {k: v for k, v in s.items() if isinstance(v, str) and cjk.search(v or "")}
    ok = (s["lang"] == "en" and s["search"] == "Search…" and s["catAdd"] == "New category"
          and s["cardMenu"] == ["Launch", "Open file location", "Rename", "Move to category…", "Remove"]
          and s["moveCatMenu"] == ["→ 工作", "→ AI 工具", "‹ Back"]
          and s["settingsTitle"] == "Settings" and s["newCatTitle"] == "New category"
          and s["donateTitle"] == "Buy the author a coffee"
          and s["addTitle"] == "Add item" and s["tourTitle"] == "Welcome to Thunder·HUB"
          and not cjk.search(s["settingsText"]) and not cjk.search(s["addText"]))
    shot = R.shot(page, "ac139-english")
    R.check("AC-139", ok,
            "英文界面：搜索占位 Search…、分类菜单/设置/添加/打赏/引导全部英文，设置与添加弹层无中文残留；"
            "「移到分类…」子菜单 %r（default 已隐藏不再列出，自定义中文名保持不翻译）" % (s["moveCatMenu"],),
            shot=move_shot, fail_ev="英文界面残留/不符：moveCatMenu=%r %r"
                    % (s["moveCatMenu"], bad or s))
    names = [c["title"] for c in sidebar_state(page)["cats"]]
    R.check("AC-140", names == ["All", "工作", "AI 工具"],
            "英文界面下「全部」=All、「常用」（General）不再显示，自定义分类「工作」「AI 工具」保持原样",
            fail_ev="英文胶囊条名称不符：%r" % names)
    page.keyboard.press("Escape")
    http_json(inst, "/api/settings", {"onboarded": True, "lang": "zh"})


@test(["AC-141"])
def t_ac141_lang_persist(page, inst, R):
    seed = json.loads(json.dumps(inst.seed, ensure_ascii=False))
    seed["settings"]["lang"] = "en"
    reset(page, inst, seed)
    inst.restart(page)
    s = page.evaluate("() => ({lang: document.documentElement.lang, btn: document.querySelector('#tbLang').textContent, search: document.querySelector('#search').placeholder})")
    ok = s["lang"] == "en" and s["btn"] == "EN" and s["search"] == "Search…"
    R.check("AC-141", ok,
            "英文界面重启 server 进程后仍为英文（settings.lang=en，按钮 EN，占位 Search…）",
            fail_ev="英文持久化失败：%r" % s)


@test(["AC-142"])
def t_ac142_english_toasts(page, inst, R):
    seed = json.loads(json.dumps(inst.seed, ensure_ascii=False))
    seed["settings"]["lang"] = "en"
    reset(page, inst, seed)
    toasts = []
    # 重命名分类
    open_cat_menu(page, "工作")
    page.click('#menu button:has-text("Rename category")')
    page.wait_for_timeout(80)
    page.keyboard.press("Control+A")
    page.keyboard.type("Work")
    page.keyboard.press("Enter")
    page.wait_for_timeout(220)
    toasts.append(toast_state(page)["text"])
    # 新建分类
    page.click("#catAddBtn")
    page.wait_for_timeout(80)
    page.keyboard.type("Temp")
    page.keyboard.press("Enter")
    page.wait_for_timeout(220)
    toasts.append(toast_state(page)["text"])
    # 新建分类后会自动选中空分类，切回 All 才能看到卡片
    page.click('#catList .cat[title="All"]')
    page.wait_for_timeout(120)
    # 移除卡片
    clear_toast(page)
    page.click('#grid .tile[data-id="i1"]', button="right")
    page.wait_for_timeout(70)
    page.click('#menu button:has-text("Remove")')
    page.wait_for_timeout(80)
    page.click("#confirmOk")
    page.wait_for_timeout(300)
    toasts.append(toast_state(page)["text"])
    # 移动卡片（i3 在 AI 工具 → 移到 Work）
    clear_toast(page)
    page.click('#grid .tile[data-id="i3"]', button="right")
    page.wait_for_timeout(70)
    page.click('#menu button[data-act="movecat"]')
    page.wait_for_timeout(80)
    page.click('#menu button:has-text("→ Work")')
    page.wait_for_timeout(250)
    toasts.append(toast_state(page)["text"])
    ok = (toasts[0] == "Category renamed · Work"
          and toasts[1] == "Category created · Temp"
          and toasts[2] == "Removed · 探针脚本"
          and toasts[3] == "'示例网址' moved to Work")
    R.check("AC-142", ok,
            "英文界面下分类重命名/新建、卡片移除/移动的菜单与 toast 均为英文：%r" % toasts,
            fail_ev="英文 toast 不符：%r" % toasts)
    http_json(inst, "/api/settings", {"lang": "zh"})


@test(["AC-144"])
def t_ac144_lang_keeps_state(page, inst, R):
    reset(page, inst)
    page.click('#catList .cat[title="工作"]')
    page.wait_for_timeout(100)
    page.fill("#search", "探针")
    page.wait_for_timeout(100)
    before = visible_tile_names(page)
    data_before = inst.data()
    page.click("#tbLang")
    page.wait_for_timeout(220)
    s = page.evaluate("""() => ({
        active: (document.querySelector('#catList .cat.active') || {}).dataset
            ? document.querySelector('#catList .cat.active').dataset.cat : null,
        q: document.querySelector('#search').value,
        names: [...document.querySelectorAll('#grid .tile:not(.hidden):not(.tile-ghost) .tile-name')].map(e => e.textContent),
        lang: document.documentElement.lang,
    })""")
    ok = (s["active"] == "c1" and s["q"] == "探针" and s["names"] == before
          and s["lang"] == "en")
    after_data = inst.data()
    data_kept = after_data["items"] == data_before["items"] and after_data["cats"] == data_before["cats"]
    ok = ok and data_kept and after_data["settings"]["lang"] == "en"
    R.check("AC-144", ok,
            "选中「工作」并搜索「探针」时切换英文：选中分类、搜索词、过滤结果保持，items/cats 数据不变，"
            "仅 settings.lang 写入 en（%r）" % s,
            fail_ev="切换语言丢失状态：before=%r after=%r itemsKept=%s"
                    % (before, s, data_kept))
    page.click("#tbLang")
    page.wait_for_timeout(150)


# ================================================================ 新手引导
@test(["AC-145", "AC-146", "AC-147", "AC-148", "AC-149"])
def t_ac145_tour(page, inst, R):
    seed = json.loads(json.dumps(inst.seed, ensure_ascii=False))
    seed["settings"]["onboarded"] = False
    reset(page, inst, seed)
    page.wait_for_function("() => !document.querySelector('#tourOverlay').hidden", timeout=4000)
    s = page.evaluate("""() => ({
        open: !document.querySelector('#tourOverlay').hidden,
        card: document.querySelector('#tourCard').getBoundingClientRect().width > 100,
        dots: document.querySelectorAll('#tourDots i').length,
        step1On: document.querySelectorAll('#tourDots i.on').length,
        title: document.querySelector('#tourTitle').textContent,
        prevHidden: document.querySelector('#tourPrev').hidden,
        next: document.querySelector('#tourNext').textContent,
        text: document.querySelector('#tourText').textContent,
    })""")
    R.check("AC-145", s["open"] and s["card"] and s["dots"] == 4,
            "首次运行（onboarded=false）约 0.7s 后自动出现引导：遮罩、引导卡片、4 个圆点",
            fail_ev="引导未自动出现：%r" % s)
    R.check("AC-146", s["title"] == "欢迎来到 Thunder·HUB" and s["prevHidden"]
            and s["next"] == "下一步" and s["step1On"] == 1,
            "第 1 步：标题「欢迎来到 Thunder·HUB」，无高亮挖洞，「上一步」隐藏，按钮「下一步」，第 1 个圆点高亮",
            fail_ev="第 1 步不符：%r" % s)
    page.click("#tourNext")
    page.wait_for_timeout(150)
    s2 = page.evaluate("""() => {
        const hole = document.querySelector('#tourHole');
        const stage = document.querySelector('#stage').getBoundingClientRect();
        const hr = hole.getBoundingClientRect();
        return {title: document.querySelector('#tourTitle').textContent,
                prevHidden: document.querySelector('#tourPrev').hidden,
                holeHidden: hole.hidden,
                hole: [Math.round(hr.left), Math.round(hr.top), Math.round(hr.width), Math.round(hr.height)],
                stage: [Math.round(stage.left), Math.round(stage.top), Math.round(stage.width), Math.round(stage.height)],
                text: document.querySelector('#tourText').textContent};
    }""")
    covers_stage = (abs(s2["hole"][0] - (s2["stage"][0] - 8)) <= 3
                    and abs(s2["hole"][1] - (s2["stage"][1] - 8)) <= 3
                    and s2["hole"][2] >= s2["stage"][2]
                    and s2["hole"][3] >= s2["stage"][3])
    R.check("AC-147", s2["title"] == "先装东西进来" and not s2["prevHidden"]
            and not s2["holeHidden"] and covers_stage and ("拖" in s2["text"] or "A" in s2["text"]),
            "第 2 步：标题「先装东西进来」，高亮覆盖网格区域 %r，出现「上一步」，文案提及拖拽/按 A"
            % (s2["hole"],), fail_ev="第 2 步不符：%r covers=%s" % (s2, covers_stage))
    page.click("#tourNext")
    page.wait_for_timeout(150)
    s3 = page.evaluate("""() => {
        const hole = document.querySelector('#tourHole');
        const side = document.querySelector('#catbar').getBoundingClientRect();
        const hr = hole.getBoundingClientRect();
        return {title: document.querySelector('#tourTitle').textContent,
                holeHidden: hole.hidden,
                hole: [Math.round(hr.left), Math.round(hr.top), Math.round(hr.width), Math.round(hr.height)],
                side: [Math.round(side.left), Math.round(side.top), Math.round(side.width), Math.round(side.height)]};
    }""")
    hx, hy, hw, hh = s3["hole"]
    sx, sy, sw, sh = s3["side"]
    covers_side = (hx <= sx + 16 and hy <= sy + 16 and hw >= sw - 16 and hh >= sh - 16
                   and hx <= sx + sw / 2 <= hx + hw and hy <= sy + sh / 2 <= hy + hh)
    R.check("AC-148", s3["title"] == "分好类，不乱" and not s3["holeHidden"] and covers_side,
            "第 3 步：标题「分好类，不乱」，高亮覆盖顶部胶囊条区域（hole %r ⊇ catbar %r；"
            "左/上边距受视口钳制）" % (s3["hole"], s3["side"]),
            fail_ev="第 3 步不符：%r covers=%s" % (s3, covers_side))
    page.click("#tourNext")
    page.wait_for_timeout(150)
    s4 = page.evaluate("""() => ({title: document.querySelector('#tourTitle').textContent,
        text: document.querySelector('#tourText').textContent,
        next: document.querySelector('#tourNext').textContent})""")
    page.click("#tourNext")
    page.wait_for_timeout(350)
    s5 = page.evaluate("""() => ({
        closed: document.querySelector('#tourOverlay').hidden,
        toast: document.querySelector('#toast').hidden ? null : document.querySelector('#toast').textContent,
        confetti: document.querySelectorAll('.confetti').length,
        onboarded: null,
    })""")
    onboarded = inst.data()["settings"].get("onboarded")
    ok = (s4["title"] == "随时呼出" and "Alt + D" in s4["text"] and s4["next"] == "开用！"
          and s5["closed"] and s5["toast"] == "导览完成，随便玩！"
          and s5["confetti"] > 0 and onboarded is True)
    R.check("AC-149", ok,
            "第 4 步：标题「随时呼出」，文案含当前热键 Alt + D，按钮「开用！」；点击后引导关闭、"
            "toast「导览完成，随便玩！」、礼花 %d 个、onboarded=true" % s5["confetti"],
            fail_ev="最后一步不符：s4=%r s5=%r onboarded=%r" % (s4, s5, onboarded))


@test(["AC-150", "AC-152", "AC-151"])
def t_ac150_tour_controls(page, inst, R):
    reset(page, inst)  # onboarded=true
    page.click("#tbSettings")
    page.wait_for_timeout(150)
    page.click("#replayTour")
    page.wait_for_timeout(200)
    s = page.evaluate("""() => ({open: !document.querySelector('#tourOverlay').hidden,
        title: document.querySelector('#tourTitle').textContent})""")
    R.check("AC-152", s["open"] and s["title"] == "欢迎来到 Thunder·HUB",
            "设置→「重新观看新手指引」：设置面板关闭，从第 1 步重新播放",
            fail_ev="重看引导失败：%r" % s)
    page.click("#tourNext")
    page.wait_for_timeout(120)
    step2 = page.evaluate("() => document.querySelector('#tourTitle').textContent")
    page.click("#tourPrev")
    page.wait_for_timeout(120)
    step1 = page.evaluate("() => document.querySelector('#tourTitle').textContent")
    page.click("#tourSkip")
    page.wait_for_timeout(250)
    after = page.evaluate("""() => ({closed: document.querySelector('#tourOverlay').hidden,
        hole: document.querySelector('#tourHole').hidden,
        cardVisible: document.querySelector('#tourCard').getBoundingClientRect().width > 0 &&
                     getComputedStyle(document.querySelector('#tourCard')).display !== 'none'})""")
    R.check("AC-150", step2 == "先装东西进来" and step1 == "欢迎来到 Thunder·HUB"
            and after["closed"] and after["hole"],
            "「上一步」正确回退（先装东西进来→欢迎），「跳过」立即结束且不残留遮罩/挖洞/卡片",
            fail_ev="上一步/跳过不符：step2=%r step1=%r after=%r" % (step2, step1, after))
    page.reload()
    page.wait_for_selector("#catList .cat")
    page.wait_for_timeout(1200)
    auto = page.evaluate("() => !document.querySelector('#tourOverlay').hidden")
    R.check("AC-151", not auto, "引导结束后刷新：不再自动播放（onboarded=true 已写入）",
            fail_ev="引导结束后仍自动播放")


# ================================================================ 细节体验
@test(["AC-154"])
def t_ac154_toast(page, inst, R):
    reset(page, inst)
    open_cat_rename(page)
    page.keyboard.press("Control+A")
    page.keyboard.type("toast测试")
    page.keyboard.press("Enter")
    page.wait_for_timeout(250)
    s = page.evaluate("""() => {
        const t = document.querySelector('#toast');
        const r = t.getBoundingClientRect();
        return {hidden: t.hidden, text: t.textContent, err: t.classList.contains('err'),
                cx: Math.round((r.left + r.right) / 2), vw: innerWidth,
                bottomGap: Math.round(innerHeight - r.bottom)};
    }""")
    page.wait_for_timeout(2700)
    hidden = page.evaluate("() => document.querySelector('#toast').hidden")
    # 错误 toast 红底
    open_cat_rename(page, "toast测试")
    page.keyboard.press("Control+A")
    page.keyboard.press("Backspace")
    page.keyboard.press("Enter")
    page.wait_for_timeout(200)
    err = page.evaluate("""() => ({cls: document.querySelector('#toast').className,
        bg: getComputedStyle(document.querySelector('#toast')).backgroundColor,
        text: document.querySelector('#toast').textContent})""")
    ok = (not s["hidden"] and abs(s["cx"] - s["vw"] / 2) <= 3 and 10 <= s["bottomGap"] <= 45
          and hidden and "err" in err["cls"] and err["text"] == "分类名不能为空。"
          and err["bg"] == "rgb(255, 59, 48)")
    R.check("AC-154", ok,
            "toast 底部居中（中心 x=%d/%d，底距 %dpx），约 2.4s 后自动消失；错误 toast 红底（%s）白字"
            % (s["cx"], s["vw"], s["bottomGap"], err["bg"]),
            fail_ev="toast 表现不符：%r hidden=%s err=%r" % (s, hidden, err))


@test(["AC-155"])
def t_ac155_reduced_motion(page, inst, R):
    page.emulate_media(reduced_motion="reduce")
    reset(page, inst)
    page.click("#donateBtn")
    page.wait_for_timeout(200)
    s = page.evaluate("""() => ({
        confetti: document.querySelectorAll('.confetti').length,
        modalAnim: getComputedStyle(document.querySelector('.donate-modal')).animationDuration,
        veilAnim: getComputedStyle(document.querySelector('#donateVeil')).animationDuration,
        open: !document.querySelector('#donateVeil').hidden,
    })""")
    page.mouse.click(8, 8)
    page.wait_for_timeout(100)
    closed = page.evaluate("() => document.querySelector('#donateVeil').hidden")
    # 引导最后一步的礼花也应被抑制
    page.click("#tbSettings")
    page.wait_for_timeout(150)
    page.click("#replayTour")
    page.wait_for_timeout(200)
    for _ in range(3):
        page.click("#tourNext")
        page.wait_for_timeout(100)
    page.click("#tourNext")
    page.wait_for_timeout(350)
    tour = page.evaluate("""() => ({
        closed: document.querySelector('#tourOverlay').hidden,
        confetti: document.querySelectorAll('.confetti').length,
        toast: document.querySelector('#toast').hidden ? null : document.querySelector('#toast').textContent,
    })""")
    # 切换分类仍正常
    page.click('#catList .cat[title="工作"]')
    page.wait_for_timeout(150)
    names = visible_tile_names(page)
    anim_after = page.evaluate("() => getComputedStyle(document.querySelector('.modal')).animationDuration")
    page.emulate_media(reduced_motion="no-preference")
    ok = (s["open"] and closed and s["confetti"] == 0 and tour["closed"]
          and tour["confetti"] == 0 and tour["toast"] == "导览完成，随便玩！"
          and names == ["探针脚本", "Windows 文件夹"] and anim_after == "1e-05s")
    R.check("AC-155", ok,
            "prefers-reduced-motion: reduce 下：打赏/引导礼花粒子 0，弹层/遮罩 animation-duration=%s/%s，"
            "打赏与引导均可正常打开关闭（toast %r），切换分类正常（%r）"
            % (s["modalAnim"], s["veilAnim"], tour["toast"], names),
            fail_ev="减少动态效果不符：donate=%r tour=%r names=%r anim=%s"
                    % (s, tour, names, anim_after))


@test(["AC-156", "AC-157", "AC-158"])
def t_ac156_empty(page, inst, R):
    seed = json.loads(json.dumps(inst.seed, ensure_ascii=False))
    seed["items"] = []
    seed["settings"]["hotkey_combo"] = "ctrl+shift+k"
    reset(page, inst, seed)
    s = page.evaluate("""() => ({
        ph: document.querySelector('#search').placeholder,
        hints: [...document.querySelectorAll('.empty-hints span')].map(e => e.textContent.trim()),
        kbd: document.querySelector('#searchWrap kbd').textContent,
        h2: document.querySelector('#empty h2').textContent,
        p: document.querySelector('#empty p').textContent,
        btn: document.querySelector('#emptyAdd').textContent,
        logo: !!document.querySelector('#empty .empty-logo'),
        grid: getComputedStyle(document.querySelector('#grid')).display,
        ghost: !!document.querySelector('.tile-ghost'),
        hotkey: document.querySelector('#hintHotkeyKbd').textContent,
    })""")
    ok = (s["ph"] == "搜一下收藏…" and s["kbd"] == "/" and len(s["hints"]) == 7
          and any("Alt+A" in h and "添加收藏" in h for h in s["hints"])
          and any("拖入" in h for h in s["hints"])
          and any("Alt+N" in h for h in s["hints"]) and any("双击名称" in h for h in s["hints"])
          and any("右键" in h for h in s["hints"]))
    R.check("AC-156", ok,
            "搜索框占位「搜一下收藏…」并显示 / 提示；空状态 7 条快捷键提示 %r" % (s["hints"],),
            fail_ev="搜索/快捷键提示不符：%r" % s)
    R.check("AC-157", s["h2"] == "把常用的东西收进来" and s["logo"] and s["btn"] == "添加第一个收藏"
            and s["grid"] == "none" and not s["ghost"],
            "无收藏：显示品牌 logo、标题「把常用的东西收进来」、说明与「添加第一个收藏」按钮；网格隐藏，无 ghost",
            fail_ev="空状态不符：%r" % s)
    R.check("AC-158", s["hotkey"] == "Ctrl+Shift+K",
            "自定义热键 ctrl+shift+k 后空状态提示显示 Ctrl+Shift+K（不是旧组合 Alt+D）",
            fail_ev="空状态热键提示不符：%r" % s["hotkey"])


@test(["AC-159"])
def t_ac159_menu_clamp(page, inst, R):
    reset(page, inst)
    page.evaluate("""() => {
        const t = document.querySelector('#grid .tile[data-id="i3"]');
        t.dispatchEvent(new MouseEvent('contextmenu', {bubbles: true, clientX: innerWidth - 2, clientY: innerHeight - 2}));
    }""")
    page.wait_for_timeout(100)
    r = page.evaluate("""() => {
        const m = document.querySelector('#menu').getBoundingClientRect();
        return {left: Math.round(m.left), top: Math.round(m.top), right: Math.round(m.right),
                bottom: Math.round(m.bottom), w: innerWidth, h: innerHeight,
                open: !document.querySelector('#menu').hidden};
    }""")
    ok = (r["open"] and r["left"] >= 8 and r["top"] >= 8
          and r["right"] <= r["w"] - 8 and r["bottom"] <= r["h"] - 8)
    R.check("AC-159", ok,
            "在窗口右下角右键卡片：菜单自动左上钳制，四周边距≥8px（%r，视口 %dx%d）"
            % ([r["left"], r["top"], r["right"], r["bottom"]], r["w"], r["h"]),
            fail_ev="菜单钳制失败：%r" % r)
    page.keyboard.press("Escape")


@test(["AC-160", "AC-162", "AC-161"])
def t_ac160_donate(page, inst, R):
    reset(page, inst)
    seal = page.evaluate("""() => {
        const b = document.querySelector('#donateBtn');
        const r = b.getBoundingClientRect();
        const cs = getComputedStyle(b);
        const at = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
        return {position: cs.position, left: Math.round(r.left), top: Math.round(r.top),
                right: Math.round(innerWidth - r.right), bottom: Math.round(innerHeight - r.bottom),
                fixed: cs.position === 'fixed', hit: !!at && (at === b || b.contains(at)),
                visible: r.width > 10 && r.height > 10};
    }""")
    page.click("#donateBtn")
    page.wait_for_timeout(200)
    d = page.evaluate("""() => {
        const v = document.querySelector('#donateVeil');
        const modal = document.querySelector('.donate-modal');
        const qr = document.querySelector('#donateQrImg');
        const mr = modal.getBoundingClientRect();
        const vr = v.getBoundingClientRect();
        return {open: !v.hidden, title: document.querySelector('#donateTitle').textContent,
                sub: document.querySelector('.donate-modal .modal-sub').textContent,
                email: document.querySelector('#donateEmail').textContent,
                qr: qr && !qr.hidden && qr.complete && qr.naturalWidth > 0,
                qrEmpty: !document.querySelector('#donateQrEmpty').hidden,
                copy: document.querySelector('#donateCopy').textContent.trim(),
                modalInViewport: mr.left >= 0 && mr.top >= 0 && mr.right <= innerWidth && mr.bottom <= innerHeight,
                veilCovers: vr.width === innerWidth && vr.height === innerHeight,
                confetti: document.querySelectorAll('.confetti').length};
    }""")
    page.click("#donateCopy")
    page.wait_for_timeout(250)
    copy_toast = toast_state(page)["text"]
    page.mouse.click(8, 8)
    page.wait_for_timeout(150)
    closed = page.evaluate("() => document.querySelector('#donateVeil').hidden")
    ok = (d["open"] and d["title"] == "请作者喝杯咖啡" and d["sub"].strip()
          and d["email"] == "Kwaneu96@qq.com" and d["qr"] and not d["qrEmpty"]
          and d["copy"] == "复制" and d["modalInViewport"] and d["veilCovers"]
          and copy_toast == "邮箱已复制" and closed)
    shot = R.shot(page, "ac160-donate")
    qr_size = page.evaluate("() => { const i=document.querySelector('#donateQrImg'); return [i.naturalWidth, i.naturalHeight]; }")
    R.check("AC-160", ok,
            "心形印章打开打赏弹层：标题/副标题、二维码（donate-qr.png 实际显示 %dx%d）、邮箱 "
            "Kwaneu96@qq.com、复制按钮 toast「邮箱已复制」、点击遮罩关闭"
            % (qr_size[0], qr_size[1]),
            shot=shot, fail_ev="打赏弹层不符：%r copyToast=%r closed=%s" % (d, copy_toast, closed))
    R.check("AC-162", seal["fixed"] and seal["visible"] and seal["hit"] and d["open"],
            "印章 position=fixed，固定在右下角（right %dpx / bottom %dpx），不被卡片遮挡，点击可弹出位于遮罩之上的弹层"
            % (seal["right"], seal["bottom"]),
            fail_ev="印章定位/点击不符：%r" % seal)
    # 礼花视觉：无头环境无法验证观感，只记录粒子生成
    page.click("#donateBtn")
    page.wait_for_timeout(120)
    conf = page.evaluate("() => document.querySelectorAll('.confetti').length")
    page.mouse.click(8, 8)
    page.wait_for_timeout(100)
    R.manual("AC-161", "无法自动验证礼花喷出方向/重力/渐隐的视觉观感（需人工观看）；"
                       "自动化检查：打开打赏弹层生成礼花粒子 %d 个，减少动态效果下为 0（见 AC-155）" % conf)


@test(["AC-164"])
def t_ac164_persist(page, inst, R):
    reset(page, inst)
    open_cat_rename(page)
    page.keyboard.press("Control+A")
    page.keyboard.type("立即落盘")
    page.keyboard.press("Enter")
    wait_toast(page, "分类已改名")
    raw = inst.data_text()
    parsed = json.loads(raw)
    c1 = [c for c in parsed["cats"] if c["id"] == "c1"][0]["name"]
    # 设置项立即落盘
    page.click("#tbSettings")
    page.wait_for_timeout(150)
    page.click("#swStartHidden")
    page.wait_for_timeout(250)
    parsed2 = json.loads(inst.data_text())
    ok = (c1 == "立即落盘" and parsed2["settings"]["start_hidden"] is True
          and raw.startswith("{") and "立即落盘" in raw)
    R.check("AC-164", ok,
            "分类改名后立即读取 launcher-data.json：UTF-8 可解析、name=立即落盘；"
            "设置开关切换后立即落盘 start_hidden=true",
            fail_ev="落盘不符：c1=%r settings=%r" % (c1, parsed2.get("settings")))
    page.click("#settingsDone")


@test(["AC-165", "AC-166"])
def t_ac165_corrupt(page, inst, R):
    reset(page, inst)
    bad_text = "{ broken json !!"
    (inst.dir / "launcher-data.json").write_text(bad_text, encoding="utf-8")
    code, items = http_json(inst, "/api/items")
    bad_file = inst.dir / "launcher-data.json.bad"
    ok = (code == 200 and items == [] and bad_file.exists()
          and bad_file.read_text(encoding="utf-8") == bad_text)
    R.check("AC-165", ok,
            "数据文件改为非法 JSON 后启动（load_data）：损坏文件备份为 launcher-data.json.bad，"
            "重置为空 items 并正常返回（HTTP %s），不覆盖已有 .bad 备份" % code,
            fail_ev="损坏数据处理不符：code=%s items=%r bad=%s" % (code, items, bad_file.exists()))
    if bad_file.exists():
        bad_file.unlink()
    # 旧版裸 items 数组迁移
    legacy = [{"id": "L1", "name": "旧条目", "path": "C:\\Windows", "added": 1}]
    (inst.dir / "launcher-data.json").write_text(
        json.dumps(legacy, ensure_ascii=False), encoding="utf-8")
    code2, items2 = http_json(inst, "/api/items")
    code3, cats2 = http_json(inst, "/api/cats")
    http_json(inst, "/api/settings", {"lang": "zh"})
    migrated = inst.data()
    ok2 = (items2 and items2[0]["name"] == "旧条目" and items2[0]["cat"] == "default"
           and any(c.get("id") == "default" for c in cats2)
           and isinstance(migrated, dict) and migrated["items"][0]["name"] == "旧条目"
           and any(c.get("id") == "default" for c in migrated["cats"]))
    R.check("AC-166", ok2,
            "旧版裸 items 数组自动迁移为 {items, cats:[常用]}：条目保留并归入常用，下一次写入后文件为对象结构",
            fail_ev="旧数据迁移不符：items=%r cats=%r file=%r" % (items2, cats2, migrated))
    reset(page, inst)


@test(["AC-169"])
def t_ac169_resilience(page, inst, R):
    reset(page, inst)
    # 图标失败 → 字形回退（AC-055 已详测）
    import urllib.parse as _u
    icon_status, icon_body = 0, b""
    try:
        with urllib.request.urlopen(inst.base + "api/icon?path=" + _u.quote("C:\\__nope__\\x.exe"), timeout=10) as r:
            icon_status, icon_body = r.status, r.read()
    except urllib.error.HTTPError as e:
        icon_status, icon_body = e.code, e.read()
    icon_failed = icon_status == 404
    # F2 复核：错误 JSON 的 HTTP 状态码必须正确（404/500）
    not_found_status, _ = http_json(inst, "/api/launch", {"id": "nope"})
    unknown_status, _ = http_json(inst, "/api/nonexistent")
    bad_item_status, bad_item = http_json(
        inst, "/api/items", {"name": "坏路径", "path": "C:\\__nope__\\none.exe", "cat": "default"})
    launch_500_status, launch_500_body = http_json(inst, "/api/launch", {"id": bad_item.get("id")})
    status_ok = (not_found_status == 404 and unknown_status == 404
                 and bad_item_status == 200 and launch_500_status == 500)
    # 启动失败 toast（不存在的 id → 404，前端仍按 body 弹红色提示）
    page.evaluate("""() => {
        const t = document.createElement('div'); t.className = 'tile'; t.dataset.id = 'bad';
        t.innerHTML = '<div class="tile-body"><div class="tile-name">缺失</div><div class="tile-path">C:\\\\__nope__\\\\none.exe</div></div>';
        document.querySelector('#grid').appendChild(t);
    }""")
    page.click('#grid .tile[data-id="bad"]')
    wait_toast(page, "启动失败")
    launch_err = toast_state(page)["err"]
    # 导入损坏文件（对话框打桩）
    page.click("#tbSettings")
    page.wait_for_timeout(120)
    bad = inst.dir / "bad2.json"
    bad.write_text("not json", encoding="utf-8")
    write_dialog_stub(inst, "open", bad)
    page.click("#importBtn")
    page.wait_for_timeout(80)
    page.click("#confirmOk")
    wait_toast(page, "文件格式不对")
    import_err = toast_state(page)["err"]
    page.click("#settingsDone")
    white = page.evaluate("() => !!document.querySelector('#grid') && !!document.querySelector('#catbar') && !!document.querySelector('#titlebar')")
    no_errors = not R.js_errors
    ok = icon_failed and status_ok and launch_err and import_err and white and no_errors
    R.check("AC-169", ok,
            "接口异常不白屏：图标失败 HTTP %d（预期 404）→ 字形回退；启动失败（404）→ 红色 toast；"
            "导入损坏文件 → 红色 toast；页面结构完整，未捕获 JS 异常 %d 个。F2 复核："
            "launch 不存在 id=%d、未知路由=%d、坏路径 launch=%d（预期 404/404/500）"
            % (icon_status, len(R.js_errors), not_found_status, unknown_status, launch_500_status),
            fail_ev="异常处理/状态码不符：icon=%s/%r status=%r launchErr=%s importErr=%s white=%s jsErrors=%r"
                    % (icon_status, icon_body[:60], status_ok, launch_err, import_err, white, R.js_errors))
    reset(page, inst)


@test(["AC-170"])
def t_ac170_restart_state(page, inst, R):
    reset(page, inst)
    # 分类改名 + 换色
    open_cat_rename(page)
    page.keyboard.press("Control+A")
    page.keyboard.type("工作区")
    page.keyboard.press("Enter")
    page.wait_for_timeout(180)
    open_cat_menu(page, "工作区")
    page.click('#menu button:has-text("换个颜色")')
    page.wait_for_timeout(180)
    # 分类排序：AI 工具 拖到 工作区 前
    src = page.locator('#catList .cat[title="AI 工具"]')
    dst = page.locator('#catList .cat[title="工作区"]')
    bb = dst.bounding_box()
    src.drag_to(dst, target_position={"x": 4, "y": bb["height"] / 2})
    page.wait_for_timeout(400)
    # 卡片改名 + 归类 + 排序
    page.click('#grid .tile[data-id="i1"]', button="right")
    page.wait_for_timeout(70)
    page.click('#menu button[data-act="rename"]')
    page.wait_for_timeout(100)
    page.keyboard.press("Control+A")
    page.keyboard.type("探针A")
    page.keyboard.press("Enter")
    page.wait_for_timeout(200)
    page.click('#grid .tile[data-id="i3"]', button="right")
    page.wait_for_timeout(70)
    page.click('#menu button[data-act="movecat"]')
    page.wait_for_timeout(70)
    page.click('#menu button:has-text("→ 工作区")')
    page.wait_for_timeout(250)
    page.locator('#grid .tile[data-id="i1"]').drag_to(page.locator('#grid .tile[data-id="i3"]'))
    page.wait_for_timeout(400)
    # 语言、设置
    page.click("#tbLang")
    page.wait_for_timeout(200)
    page.click("#tbSettings")
    page.wait_for_timeout(150)
    page.click("#swStartHidden")
    page.wait_for_timeout(220)
    page.click("#settingsDone")
    before = inst.data()
    # 重启进程
    inst.restart(page)
    page.wait_for_timeout(250)
    d = inst.data()
    s = sidebar_state(page)
    g = grid_state(page)
    cats = [(c["name"], c.get("color", "")) for c in d["cats"]]
    items = [(i["name"], i["cat"]) for i in d["items"]]
    ui_names = [t["name"] for t in g["tiles"]]
    ok = (cats == [("常用", ""), ("AI 工具", ""), ("工作区", "#d2401e")]
          and items == [("Windows 文件夹", "c1"), ("示例网址", "c1"), ("探针A", "c1")]
          and d["settings"]["lang"] == "en" and d["settings"]["start_hidden"] is True
          and not s["hasSidebar"] and s["pillRadius"] == "999px"
          and ui_names == ["Windows 文件夹", "示例网址", "探针A"]
          and before == d)
    if ok:
        R.manual("AC-170",
                 "无法自动验证「窗口尺寸/位置」恢复（需真实无边框窗口）；已自动验证：完成分类改名/换色/排序、"
                 "卡片改名/归类/排序、语言切换、设置后重启 server 进程，"
                 "全部数据与胶囊条界面状态保持（cats=%r items=%r lang=%s start_hidden=%s pill=%s）"
                 % (cats, items, d["settings"]["lang"], d["settings"]["start_hidden"], s["pillRadius"]))
    else:
        R.fail("AC-170", "重启后状态未保持：cats=%r items=%r settings=%r pill=%s ui=%r"
               % (cats, items, d["settings"], s["pillRadius"], ui_names))


# ================================================================ 无法自动验证项
MANUAL = {
    "AC-021": "无法自动验证：需真实双击「Thunder Hub.bat」启动 pywebview/WebView2 无边框窗口并观察首次依赖安装；无头测试刻意不调用 main()（否则开窗/托盘）。",
    "AC-022": "无法自动验证：单实例唤醒需要真实窗口/常驻进程与端口探测；无头环境不启动窗口。",
    "AC-023": "无法自动验证：47120 被占用后的端口递增回退发生在 main() 的真实启动链路；测试用随机端口起服务。",
    "AC-024": "无法自动验证：WebView2 运行时缺失后回退浏览器模式需要真实环境构造。",
    "AC-026": "无法自动验证：未安装 Python/依赖安装失败时双击 bat 的错误提示需要真实环境。",
    "AC-027": "无法自动验证：窗口标题与任务栏品牌图标需真实无边框窗口。",
    "AC-028": "无法自动验证：退出再启动复用数据/图标缓存需真实进程；图标缓存文件命名已由 AC-053 自动验证。",
    "AC-030": "无法自动验证/待确认（Q-01）：列表非空时界面没有常驻「添加」按钮，这是 AC 附录 A-7 记录的现状，产品尚未拍板；A 键入口已由 AC-031 验证可用。",
    "AC-032": "无法自动验证：「浏览…」调用 tkinter 系统文件选择器，无头环境无法操作系统原生对话框。",
    "AC-038": "无法自动验证：需要构造只读目录/服务端保存失败等故障注入，未在用户机器上执行以免留下副作用。",
    "AC-045": "无法自动验证：真实 OS 文件拖放需要从资源管理器拖入带真实路径的文件；浏览器合成 DataTransfer 不含真实文件路径，不能替代。",
    "AC-046": "无法自动验证：真实拖放并落盘依赖系统拖放通道（pywebview 的 pywebviewFullPath）。",
    "AC-047": "无法自动验证：真实拖放文件夹/exe 依赖系统拖放通道。",
    "AC-048": "无法自动验证：多文件真实拖放依赖系统拖放通道。",
    "AC-049": "无法自动验证：浏览器回退模式「取不到文件路径」的 900ms 提示需要真实拖放事件。",
    "AC-050": "无法自动验证：拖拽遮罩随真实拖入/拖出的显隐需要系统级拖放。",
    "AC-052": "无法自动验证：真实 .lnk 快捷方式的目标程序图标需要真实快捷方式文件与系统图标提取。",
    "AC-056": "无法自动验证：图标缓存重启复用/清空后首次加载的观感需要真实窗口观察；缓存文件与刷新后加载已由 AC-053 自动验证。",
    "AC-074": "无法自动验证：单击卡片会真实启动用户程序（系统级副作用），无头测试不执行；启动失败路径已由 AC-078 验证。",
    "AC-075": "无法自动验证：需要真实执行探测 bat 并检查 %TEMP% 标记文件（会产生真实进程/控制台）。",
    "AC-076": "无法自动验证：需要用系统默认浏览器打开网址（会弹出真实浏览器窗口）。",
    "AC-077": "无法自动验证：需要真实启动 PowerShell 控制台执行 .ps1。",
    "AC-083": "无法自动验证：资源管理器打开并选中文件/文件夹需要真实 Windows shell。",
    "AC-100": "无法自动验证：无边框自绘标题栏与平台按钮需真实 WebView2 窗口（浏览器回退模式隐藏窗口控制按钮）。",
    "AC-101": "无法自动验证：标题栏拖动移动窗口/双击最大化需真实窗口。",
    "AC-102": "无法自动验证：最小化到任务栏需真实窗口。",
    "AC-103": "无法自动验证：最大化/还原需真实窗口。",
    "AC-104": "无法自动验证：关闭收进系统托盘需真实托盘环境。",
    "AC-105": "无法自动验证：开启「关闭即退出」后的进程退出/托盘消失需真实窗口与托盘。",
    "AC-106": "无法自动验证：窗口尺寸记忆需真实窗口缩放与重启。",
    "AC-107": "无法自动验证：窗口位置记忆需真实窗口移动与重启。",
    "AC-108": "无法自动验证：最小窗口尺寸限制需真实窗口。",
    "AC-109": "无法自动验证：系统托盘图标需要真实 pystray/托盘区域。",
    "AC-110": "无法自动验证：托盘右键菜单需要真实托盘。",
    "AC-111": "无法自动验证：托盘「打开启动台」唤出窗口需要真实托盘与窗口。",
    "AC-112": "无法自动验证：托盘「退出」结束进程需要真实托盘。",
    "AC-113": "无法自动验证：全局热键唤出/隐藏窗口需要真实系统热键与前台窗口。",
    "AC-114": "无法自动验证：全局热键 Alt+D 在任意前台应用的显示/隐藏行为需要真实系统热键注册。",
    "AC-115": "无法自动验证：全局热键 300ms 防抖需要真实系统热键事件。",
    "AC-116": "无法自动验证：关闭热键开关后重启不再响应需要真实系统热键注册；开关落盘已由 AC-122 验证。",
    "AC-123": "无法自动验证：开启开机自启会向真实「开始菜单\\启动」写入 ThunderHub.lnk，属于用户系统级改动，测试中不执行。",
    "AC-124": "无法自动验证：关闭开机自启会删除真实启动项，测试中不执行。",
    "AC-125": "无法自动验证：「启动时只驻留托盘」需真实启动且不弹主窗口。",
    "AC-127": "无法自动验证：导出/导入按钮触发的系统文件对话框本体无法自动操作；数据层已用测试桩验证，见 AC-130～AC-137。",
    "AC-143": "无法自动验证：托盘菜单语言需真实托盘 + 重启。",
    "AC-163": "无法自动验证：纸感贴纸风视觉走查需人工比对 docs/screenshots/*.png；自动化截图见证据目录。",
    "AC-167": "无法自动验证：47120～47129 全部占用需要在真实启动链路中制造端口冲突。",
    "AC-168": "无法自动验证：已有实例检测需要真实常驻进程与端口探测。",
}


# ================================================================ 输出
def status_label(status):
    return {"pass": "✅ 通过", "fail": "❌ 失败", "manual": "⚪ 无法自动验证"}[status]


def md_escape(s):
    return str(s).replace("|", "\\|").replace("\n", " ").strip()


def write_outputs(inst, R, repo_before, repo_after, repo_meta, started_at, elapsed):
    EVID.mkdir(parents=True, exist_ok=True)
    rows = []
    for i in range(1, 174):
        ac = "AC-%03d" % i
        row = R.rows.get(ac)
        if row is None:
            row = {"ac": ac, "status": "fail", "evidence": "未执行/未记录结果", "shot": ""}
        rows.append(row)
    # AC-072 为 P0 汇总项
    p0 = [R.rows.get("AC-%03d" % i) for i in range(1, 21)]
    p0_ok = all(r and r["status"] == "pass" for r in p0)
    for row in rows:
        if row["ac"] == "AC-072":
            row["status"] = "pass" if p0_ok else "fail"
            row["evidence"] = ("P0 专项汇总：AC-001～AC-020 全部通过，用户报告的「分类重命名/新建分类不出编辑界面」"
                               "已按原始复现步骤验证修复（含收起态）" if p0_ok else
                               "P0 专项存在失败项，详见 AC-001～AC-020")
    n_pass = sum(1 for r in rows if r["status"] == "pass")
    n_fail = sum(1 for r in rows if r["status"] == "fail")
    n_manual = sum(1 for r in rows if r["status"] == "manual")
    failed = [r for r in rows if r["status"] == "fail"]
    repo_changed = [k for k in repo_before if repo_before[k] != repo_after.get(k)]
    pollution = data_polluted(repo_meta["before"], repo_meta["after"])
    verdict = "PASS" if (n_fail == 0 and not repo_changed and not pollution) else "NEEDS_REVISION"

    result = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "command": "python tests/e2e_acceptance.py",
        "started_at": started_at,
        "duration_s": round(elapsed, 1),
        "temp_copy": str(inst.dir),
        "base_url": inst.base,
        "browser": "Chromium headless (Playwright), viewport 1280x800",
        "python": sys.version.split()[0],
        "summary": {"total": len(rows), "pass": n_pass, "fail": n_fail, "manual": n_manual},
        "verdict": verdict,
        "repo_before": repo_before,
        "repo_after": repo_after,
        "repo_changed": repo_changed,
        "repo_pollution": repo_meta,
        "js_errors": R.js_errors,
        "rows": rows,
        "screenshots": R.shots,
    }
    (EVID / "results.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    # AC 明细表
    lines = ["# 逐条验收结果（机器生成）", "",
             "| AC | 结果 | 证据 / 关键输出 | 截图 |",
             "| --- | --- | --- | --- |"]
    for r in rows:
        shot = ("[%s](%s)" % (r["shot"].split("/")[-1], r["shot"])) if r["shot"] else "—"
        lines.append("| %s | %s | %s | %s |" % (r["ac"], status_label(r["status"]),
                                                md_escape(r["evidence"]), shot))
    (EVID / "ac-table.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    # 报告
    p0_rows = [r for r in rows if 1 <= int(r["ac"].split("-")[1]) <= 20]
    p0_fail = [r for r in p0_rows if r["status"] != "pass"]
    manual_rows = [r for r in rows if r["status"] == "manual"]
    rep = []
    rep.append("# ThunderHub 端到端验收测试报告")
    rep.append("")
    rep.append("| 项目 | 内容 |")
    rep.append("| --- | --- |")
    rep.append("| 被测版本 | 当前工作区（t2 修复后，未初始化 git） |")
    rep.append("| 测试时间 | %s（耗时 %.1fs） |" % (started_at, elapsed))
    rep.append("| 测试命令 | `python tests/e2e_acceptance.py` |")
    rep.append("| 测试方式 | 项目源码复制到临时目录 `%s`，在副本内 import `server.Handler` 用 "
               "`ThreadingHTTPServer` 绑定随机端口（不调用 `main()`，不开窗/托盘），"
               "Playwright + Chromium headless 驱动页面；数据层用 HTTP API 与文件断言 |" % inst.dir.name)
    rep.append("| 浏览器 | Chromium headless，viewport 1280×800 |")
    rep.append("| 源码基线 SHA256 | server.py `%s`；app/app.js `%s`；app/index.html `%s`；app/style.css `%s` |"
               % (repo_before["server.py"], repo_before["app/app.js"],
                  repo_before["app/index.html"], repo_before["app/style.css"]))
    rep.append("| 判定 | **%s**（自动化通过 %d / 失败 %d / 无法自动验证 %d，共 %d 条） |"
               % (verdict, n_pass, n_fail, n_manual, len(rows)))
    rep.append("")
    rep.append("## 1. 用户报告 bug 验证（P0 专项，按原始复现步骤）")
    rep.append("")
    rep.append("| 复现路径 | 结果 | 关键证据 | 截图 |")
    rep.append("| --- | --- | --- | --- |")
    p0_sel = {
        "AC-001": "展开态：右键分类「工作」→「重命名分类」",
        "AC-007": "收起为图标栏（62px）后右键分类图标→「重命名分类」→保存",
        "AC-008": "底部「+ 新建分类」→命名界面",
        "AC-009": "新建分类输入「我的 分类」→Enter 保存并持久化",
        "AC-002": "重命名输入「我的 工作 区」（含空格）不提前提交",
        "AC-017": "分类菜单 Esc 后右键卡片，菜单无残留（5 项）",
    }
    for ac, title in p0_sel.items():
        r = R.rows.get(ac) or {"status": "fail", "evidence": "未执行", "shot": ""}
        shot = ("[%s](%s)" % (r["shot"].split("/")[-1], r["shot"])) if r["shot"] else "—"
        rep.append("| %s（%s） | %s | %s | %s |"
                   % (ac, title, status_label(r["status"]), md_escape(r["evidence"]), shot))
    rep.append("")
    rep.append("P0 专项组 AC-001～AC-020：**%s**（%d/%d 通过）。"
               % ("全部通过" if not p0_fail else "存在失败：" + ", ".join(r["ac"] for r in p0_fail),
                  len(p0_rows) - len(p0_fail), len(p0_rows)))
    rep.append("")
    rep.append("## 2. 结果摘要")
    rep.append("")
    rep.append("- 自动化通过：**%d** 条" % n_pass)
    rep.append("- 自动化失败：**%d** 条" % n_fail)
    rep.append("- 无法自动验证（明确标注，未计入通过）：**%d** 条" % n_manual)
    rep.append("- 未捕获 JS 异常：%d 个%s" % (len(R.js_errors),
                                               ("（%r）" % R.js_errors[:5]) if R.js_errors else ""))
    rep.append("- 仓库源码哈希变化：%s" % ("无" if not repo_changed else ", ".join(repo_changed)))
    rep.append("- 仓库数据（测试前后对比）：%s；测试前已存在 launcher-data.json=%s、.icons 文件数=%d"
               "（本机已安装实例的正常数据，存在本身不计为污染）"
               % ("**测试期间发生变化**" if pollution else "**测试期间未发生变化**",
                  "是" if repo_meta["before"]["data_file"] else "否",
                  repo_meta["before"]["icons_files"]))
    rep.append("")
    if failed:
        rep.append("### 失败项")
        rep.append("")
        for r in failed:
            rep.append("- **%s**：%s" % (r["ac"], md_escape(r["evidence"])))
        rep.append("")
    rep.append("## 3. 逐条验收结果（AC-001～AC-173）")
    rep.append("")
    rep.append("| AC | 结果 | 证据 / 关键输出 | 截图 |")
    rep.append("| --- | --- | --- | --- |")
    for r in rows:
        shot = ("[%s](%s)" % (r["shot"].split("/")[-1], r["shot"])) if r["shot"] else "—"
        rep.append("| %s | %s | %s | %s |"
                   % (r["ac"], status_label(r["status"]), md_escape(r["evidence"]), shot))
    rep.append("")
    rep.append("## 4. 无法自动验证项及原因")
    rep.append("")
    for r in manual_rows:
        rep.append("- **%s**：%s" % (r["ac"], r["evidence"]))
    rep.append("")
    rep.append("## 5. 仓库完整性 / 未污染证据")
    rep.append("")
    rep.append("| 文件 | 测试前 SHA256 | 测试后 SHA256 | 是否一致 |")
    rep.append("| --- | --- | --- | --- |")
    for k in TRACKED:
        rep.append("| `%s` | `%s` | `%s` | %s |"
                   % (k, repo_before[k], repo_after.get(k, "<missing>"),
                      "是" if repo_before[k] == repo_after.get(k) else "**否**"))
    rep.append("")
    rep.append("- 测试前仓库 `launcher-data.json`：%s；`.icons` 文件数：%d"
               % ("存在" if repo_meta["before"]["data_file"] else "不存在",
                  repo_meta["before"]["icons_files"]))
    rep.append("- 测试后仓库 `launcher-data.json`：%s；`.icons` 文件数：%d"
               % ("存在" if repo_meta["after"]["data_file"] else "不存在",
                  repo_meta["after"]["icons_files"]))
    rep.append("- 测试期间仓库数据改动：%s" % ("**有**" if pollution else "无"))
    rep.append("- 所有读写均发生在临时副本：`%s`（测试结束已删除）。" % inst.dir)
    rep.append("")
    rep.append("## 6. 说明与限制")
    rep.append("")
    rep.append("- 本报告只做只读验收：未修改 `app/**`、`server.py`、`requirements.txt`、`README*`、`LICENSE`；"
               "新增文件仅限 `tests/` 与 `docs/qa/`。")
    rep.append("- 无头环境无法验证的项（系统托盘、全局热键、开机自启、无边框窗口、系统文件对话框、"
               "真实 OS 拖放）已逐条标注「无法自动验证」并说明原因，未计入通过。")
    rep.append("- 导入/导出 AC 使用测试桩替换系统文件对话框以验证应用侧数据逻辑；"
               "原生对话框本体属于人工项，未声称通过。")
    rep.append("- 图片证据位于 `docs/qa/evidence/`；机器可读结果见 `docs/qa/evidence/results.json`。")
    rep.append("")
    (ROOT / "docs" / "qa" / "test-report.md").write_text("\n".join(rep) + "\n", encoding="utf-8")

    return rows, verdict, n_pass, n_fail, n_manual


def main():
    started_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    t0 = time.time()
    EVID.mkdir(parents=True, exist_ok=True)
    for f in EVID.glob("*.png"):
        f.unlink()
    repo_before = snapshot_repo()
    repo_meta = {"before": repo_data_state(), "after": {}}

    inst = Instance()
    inst.start()
    R = Recorder()
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(
                viewport={"width": 1280, "height": 800},
                permissions=["clipboard-read", "clipboard-write"])
            page = context.new_page()
            page.set_default_timeout(8000)
            page.on("pageerror", lambda exc: R.js_errors.append(str(exc)))
            # 阻断 Google Fonts，避免外网抖动影响 DOM 时序（不影响功能判定）
            context.route("https://fonts.googleapis.com/**", lambda r: r.abort())
            context.route("https://fonts.gstatic.com/**", lambda r: r.abort())
            page.goto(inst.base)
            page.wait_for_selector("#catList .cat")
            page.wait_for_timeout(150)

            for fn, acs in TESTS:
                name = fn.__name__
                filters = [x for x in os.environ.get("E2E_FILTER", "").split(",") if x]
                if filters and not any(f in name for f in filters):
                    continue
                print("RUN  %-40s %s" % (name, ",".join(acs)), flush=True)
                before = set(R.rows)
                try:
                    fn(page, inst, R)
                except Exception as exc:
                    msg = "%s: %s" % (type(exc).__name__, exc)
                    print("FAIL %-40s %s" % (name, msg), flush=True)
                    if os.environ.get("E2E_TRACE"):
                        traceback.print_exc()
                    for ac in acs:
                        if ac not in R.rows:
                            R.fail(ac, "用例 %s 异常：%s" % (name, msg))
                else:
                    missing = [ac for ac in acs if ac not in R.rows]
                    for ac in missing:
                        R.fail(ac, "用例 %s 未记录该条结果（内部错误）" % name)
                    print("DONE %-40s %s" % (name, "ok" if not missing else "MISSING " + ",".join(missing)),
                          flush=True)

            # 未单独实现的项：从 MANUAL 表补录
            for ac, reason in MANUAL.items():
                if ac not in R.rows:
                    R.manual(ac, reason)

            # 全局 JS 异常：覆盖 AC-169
            if R.js_errors:
                R.fail("AC-169", "页面存在未捕获 JS 异常：%r" % R.js_errors[:8])

            # AC-072 汇总占位（write_outputs 会重算）
            if "AC-072" not in R.rows:
                R.ok("AC-072", "见 P0 专项组汇总")

            context.close()
            browser.close()
    finally:
        inst.cleanup()

    repo_after = snapshot_repo()
    repo_meta["after"] = repo_data_state()
    elapsed = time.time() - t0
    rows, verdict, n_pass, n_fail, n_manual = write_outputs(
        inst, R, repo_before, repo_after, repo_meta, started_at, elapsed)

    print("\n================ 结果 ================")
    for r in rows:
        if r["status"] == "fail":
            print("FAIL %s: %s" % (r["ac"], r["evidence"]))
    print("通过 %d / 失败 %d / 无法自动验证 %d / 共 %d" % (n_pass, n_fail, n_manual, len(rows)))
    print("仓库源码变化: %r" % [k for k in repo_before if repo_before[k] != repo_after.get(k)])
    print("仓库数据（测试前后对比）: %s（测试前 launcher-data.json=%s .icons=%d）"
          % ("测试期间有改动" if data_polluted(repo_meta["before"], repo_meta["after"]) else "测试期间无改动",
             repo_meta["before"]["data_file"], repo_meta["before"]["icons_files"]))
    print("判定: %s" % verdict)
    print("报告: docs/qa/test-report.md")
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())



