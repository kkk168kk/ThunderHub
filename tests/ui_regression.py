#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ThunderHub 分类重命名 / 新建分类 与核心功能 UI 回归测试。

用法（项目根目录）：
    python tests/ui_regression.py

测试在临时目录复制一份 app/ + server.py 后启动本地 HTTP 服务，
再用 Chromium（Playwright）实测；不会改动项目目录和用户真实数据。
覆盖 docs/qa/acceptance-criteria.md 中的 P0 专项组（AC-001～AC-020 的可自动化部分）
以及卡片、搜索、菜单、顶部胶囊分类条、多语言等回归项。

依赖：playwright（python 包）及其 Chromium。
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]

FAILS = []
PASSES = []


# ---------------------------------------------------------------- 测试实例
class Instance:
    def __init__(self):
        self.dir = Path(tempfile.mkdtemp(prefix="thunderhub-uitest-"))
        self.proc = None
        self.port = _free_port()
        self.base = "http://127.0.0.1:%d/" % self.port
        # 只复制运行所需文件，不触碰用户 launcher-data.json
        shutil.copytree(ROOT / "app", self.dir / "app")
        shutil.copy2(ROOT / "server.py", self.dir / "server.py")
        self.probe = self.dir / "probe.bat"
        self.probe.write_text(
            '@echo off\r\necho ok > "%TEMP%\\thunderhub-uitest-marker.txt"\r\n',
            encoding="ascii")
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
            "settings": {"lang": "zh", "onboarded": True,
                         "hotkey": True, "hotkey_combo": "alt+d"},
        }
        self.reset_data()

    def reset_data(self):
        (self.dir / "launcher-data.json").write_text(
            json.dumps(self.seed, ensure_ascii=False, indent=2), encoding="utf-8")

    def data(self):
        return json.loads((self.dir / "launcher-data.json").read_text(encoding="utf-8"))

    def start(self):
        code = (
            "import server\n"
            "srv = server.ThreadingHTTPServer(('127.0.0.1', %d), server.Handler)\n"
            "print('READY', flush=True)\n"
            "srv.serve_forever()\n" % self.port
        )
        self.proc = subprocess.Popen(
            [sys.executable, "-c", code], cwd=str(self.dir),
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
                time.sleep(0.15)
        raise RuntimeError("server did not become ready")

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()

    def cleanup(self):
        self.stop()
        shutil.rmtree(self.dir, ignore_errors=True)


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


# ---------------------------------------------------------------- 页面工具
STATE_JS = """() => {
  const veil = document.querySelector('#catVeil');
  const inp = document.querySelector('#catNameInput');
  const ae = document.activeElement;
  const r = inp ? inp.getBoundingClientRect() : null;
  return {
    catModalOpen: !veil.hidden,
    inputValue: inp ? inp.value : null,
    inputRect: r ? {w: Math.round(r.width), h: Math.round(r.height)} : null,
    inputSelected: inp ? (inp.selectionStart === 0 && inp.selectionEnd === inp.value.length) : false,
    focusOnInput: ae === inp,
    activeTag: ae ? ae.tagName : null,
    activeId: ae ? (ae.id || '') : '',
    hasSidebar: !!document.querySelector('#sidebar'),
    catbarRadius: (() => { const c = document.querySelector('#catList .cat');
      return c ? getComputedStyle(c).borderRadius : null; })(),
    catbarAboveGrid: (() => { const b = document.querySelector('#catbar');
      const g = document.querySelector('#grid');
      return b && g ? b.getBoundingClientRect().bottom <= g.getBoundingClientRect().top + 1 : null; })(),
    catNames: [...document.querySelectorAll('#catList .cat')].map(b => b.title),
    activeCat: (document.querySelector('#catList .cat.active') || {}).dataset
      ? document.querySelector('#catList .cat.active').dataset.cat : null,
    catCount: document.querySelectorAll('#catList .cat').length,
    menuHidden: document.querySelector('#menu').hidden,
    visibleMenu: [...document.querySelectorAll('#menu button')]
      .filter(b => !b.hidden && b.offsetParent !== null).map(b => b.textContent),
    catModalError: document.querySelector('#catModalError').hidden
      ? null : document.querySelector('#catModalError').textContent,
    toast: document.querySelector('#toast').hidden
      ? null : document.querySelector('#toast').textContent,
    toastErr: document.querySelector('#toast').classList.contains('err'),
    addModalOpen: !document.querySelector('#modalVeil').hidden,
    tileNames: [...document.querySelectorAll('#grid .tile:not(.hidden):not(.tile-ghost) .tile-name')]
      .map(e => e.textContent),
  };
}"""


def st(page):
    return page.evaluate(STATE_JS)


def reset(page, inst):
    inst.reset_data()
    page.goto(inst.base)
    page.wait_for_selector("#catList .cat")
    page.evaluate("localStorage.clear()")
    page.reload()
    page.wait_for_selector("#catList .cat")


def cat_menu(page, name):
    page.click('#catList .cat[title="%s"]' % name, button="right")
    page.wait_for_timeout(40)


def open_rename(page, name="工作"):
    cat_menu(page, name)
    page.click('#menu button:has-text("重命名分类")')
    page.wait_for_timeout(40)


def cats_on_disk(inst):
    return [(c["id"], c["name"]) for c in inst.data()["cats"]]


def http_status(url, method="GET", payload=None):
    """请求临时服务，返回 (HTTP 状态码, body 文本)，非 2xx 也读取 body。"""
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8")


# ---------------------------------------------------------------- 测试用例
def test_rename_expanded(page, inst):
    reset(page, inst)
    cat_menu(page, "工作")
    s = st(page)
    assert s["visibleMenu"] == ["重命名分类", "换个颜色", "删除分类"], s["visibleMenu"]
    page.click('#menu button:has-text("重命名分类")')
    page.wait_for_timeout(40)
    s = st(page)
    assert s["catModalOpen"], "重命名弹窗未出现"
    assert s["focusOnInput"], "输入框未自动聚焦"
    assert s["inputValue"] == "工作", s["inputValue"]
    assert s["inputSelected"], "预填名称未全选"
    assert s["inputRect"]["w"] >= 60 and s["inputRect"]["h"] >= 20, s["inputRect"]
    assert s["menuHidden"], "菜单未关闭"

    page.keyboard.type("我的 工作 区")
    page.wait_for_timeout(40)
    s = st(page)
    assert s["inputValue"] == "我的 工作 区", s["inputValue"]
    assert s["catModalOpen"] and s["focusOnInput"], "输入过程中弹窗/焦点丢失"
    assert s["toast"] is None, "输入过程过早出现 toast"

    page.keyboard.press("Enter")
    page.wait_for_timeout(200)
    s = st(page)
    assert not s["catModalOpen"], "保存后弹窗未关闭"
    assert "我的 工作 区" in s["catNames"], s["catNames"]
    assert s["toast"] == "分类已改名 · 我的 工作 区", s["toast"]
    assert ("c1", "我的 工作 区") in cats_on_disk(inst), cats_on_disk(inst)


def test_rename_esc_cancel(page, inst):
    reset(page, inst)
    open_rename(page)
    page.keyboard.type("不该保存")
    page.keyboard.press("Escape")
    page.wait_for_timeout(100)
    s = st(page)
    assert not s["catModalOpen"], "Esc 后弹窗未关闭"
    assert s["toast"] is None, "Esc 取消出现了 toast"
    assert ("c1", "工作") in cats_on_disk(inst), cats_on_disk(inst)


def test_rename_mask_click_saves(page, inst):
    reset(page, inst)
    open_rename(page)
    page.keyboard.press("Control+A")
    page.keyboard.type("工作A")
    page.mouse.click(20, 700)
    page.wait_for_timeout(200)
    s = st(page)
    assert not s["catModalOpen"], "点击遮罩后弹窗未关闭"
    assert ("c1", "工作A") in cats_on_disk(inst), cats_on_disk(inst)


def test_rename_cancel_button(page, inst):
    reset(page, inst)
    open_rename(page)
    page.keyboard.type("XYZ")
    page.click("#catCancelBtn")
    page.wait_for_timeout(100)
    s = st(page)
    assert not s["catModalOpen"] and s["toast"] is None
    assert ("c1", "工作") in cats_on_disk(inst)


def test_rename_empty_name(page, inst):
    reset(page, inst)
    open_rename(page)
    page.keyboard.press("Control+A")
    page.keyboard.press("Backspace")
    page.keyboard.press("Enter")
    page.wait_for_timeout(120)
    s = st(page)
    assert not s["catModalOpen"], "空名提交后弹窗未关闭"
    assert s["toastErr"] and s["toast"] == "分类名不能为空。", s["toast"]
    assert ("c1", "工作") in cats_on_disk(inst), cats_on_disk(inst)
    # 之后再打开仍然可用
    open_rename(page)
    s = st(page)
    assert s["catModalOpen"] and s["focusOnInput"]
    page.keyboard.type("工作C")
    page.keyboard.press("Enter")
    page.wait_for_timeout(150)
    assert ("c1", "工作C") in cats_on_disk(inst)


def test_rename_failure_error(page, inst):
    reset(page, inst)
    page.route("**/api/cats/rename", lambda route: route.fulfill(
        status=200, content_type="application/json",
        body='{"ok": false, "error": "not_found"}'))
    try:
        open_rename(page)
        page.keyboard.press("Control+A")
        page.keyboard.type("工作X")
        page.keyboard.press("Enter")
        page.wait_for_timeout(200)
        s = st(page)
        assert s["catModalOpen"], "失败后弹窗不应关闭"
        assert s["catModalError"] == "重命名失败，请重试。", s["catModalError"]
        assert ("c1", "工作") in cats_on_disk(inst)
    finally:
        page.unroute("**/api/cats/rename")
    page.keyboard.press("Control+A")
    page.keyboard.type("工作Y")
    page.keyboard.press("Enter")
    page.wait_for_timeout(200)
    assert ("c1", "工作Y") in cats_on_disk(inst), cats_on_disk(inst)


def test_rename_three_times(page, inst):
    reset(page, inst)
    cur = "工作"
    for name in ["工作1", "工作2", "工作3"]:
        open_rename(page, cur)
        page.keyboard.press("Control+A")
        page.keyboard.type(name)
        page.keyboard.press("Enter")
        page.wait_for_timeout(150)
        assert ("c1", name) in cats_on_disk(inst), (name, cats_on_disk(inst))
        cur = name
    assert "工作3" in st(page)["catNames"]


def test_rename_pillbar(page, inst):
    """原 test_rename_collapsed：侧栏改为顶部胶囊条后，重命名弹窗照常可用。"""
    reset(page, inst)
    s = st(page)
    assert not s["hasSidebar"], "侧边栏应已被顶部胶囊条取代"
    assert s["catbarRadius"] == "999px", s["catbarRadius"]
    open_rename(page)
    s = st(page)
    assert s["catModalOpen"] and s["focusOnInput"], "胶囊条上重命名弹窗不可用"
    assert s["inputRect"]["w"] >= 100, s["inputRect"]
    page.keyboard.press("Control+A")
    page.keyboard.type("工作区")
    page.keyboard.press("Enter")
    page.wait_for_timeout(150)
    assert "工作区" in st(page)["catNames"]
    assert ("c1", "工作区") in cats_on_disk(inst)


def test_new_category(page, inst):
    reset(page, inst)
    page.click("#catAddBtn")
    page.wait_for_timeout(40)
    s = st(page)
    assert s["catModalOpen"] and s["focusOnInput"], "新建分类弹窗未出现/未聚焦"
    assert s["inputValue"] == "", s["inputValue"]
    assert s["inputRect"]["w"] >= 100, s["inputRect"]
    page.keyboard.type("我的 分类")
    page.keyboard.press("Enter")
    page.wait_for_timeout(200)
    s = st(page)
    assert not s["catModalOpen"]
    assert s["catNames"][-1] == "我的 分类", s["catNames"]
    assert s["toast"] == "已新建分类 · 我的 分类", s["toast"]
    assert any(n == "我的 分类" for _, n in cats_on_disk(inst)), cats_on_disk(inst)
    new_id = [c["id"] for c in inst.data()["cats"] if c["name"] == "我的 分类"][0]
    assert s["activeCat"] == new_id, (s["activeCat"], new_id)


def test_new_category_empty_and_repeat(page, inst):
    reset(page, inst)
    before = len(cats_on_disk(inst))
    page.click("#catAddBtn")
    page.keyboard.press("Enter")
    page.wait_for_timeout(120)
    s = st(page)
    assert not s["catModalOpen"], "空名新建后弹窗未关闭"
    assert s["toastErr"], "空名新建缺少错误提示"
    assert len(cats_on_disk(inst)) == before, "空名新建产生了分类"
    # 纯空格
    page.click("#catAddBtn")
    page.keyboard.type("   ")
    page.keyboard.press("Enter")
    page.wait_for_timeout(120)
    assert len(cats_on_disk(inst)) == before
    # 连续新建 2 个
    for name in ["甲", "乙"]:
        page.click("#catAddBtn")
        page.wait_for_timeout(30)
        assert st(page)["catModalOpen"]
        page.keyboard.type(name)
        page.keyboard.press("Enter")
        page.wait_for_timeout(150)
    names = st(page)["catNames"]
    assert names[-2:] == ["甲", "乙"], names
    got = [n for _, n in cats_on_disk(inst)]
    assert "甲" in got and "乙" in got


def test_new_category_shortcut(page, inst):
    reset(page, inst)
    page.click("#grid")
    page.keyboard.press("Alt+n")
    page.wait_for_timeout(60)
    s = st(page)
    assert s["catModalOpen"] and s["focusOnInput"], "Alt+N 未打开新建分类弹窗"
    page.keyboard.type("快捷键分类")
    page.keyboard.press("Enter")
    page.wait_for_timeout(150)
    assert any(n == "快捷键分类" for _, n in cats_on_disk(inst))


def test_new_category_pillbar(page, inst):
    """原 test_new_category_collapsed：从顶部胶囊条的「＋」新建分类。"""
    reset(page, inst)
    s = st(page)
    assert s["catbarAboveGrid"], "胶囊分类条应位于网格上方"
    page.click("#catAddBtn")
    page.wait_for_timeout(60)
    s = st(page)
    assert s["catModalOpen"], "新建分类弹窗未出现"
    page.keyboard.type("顶部新建")
    page.keyboard.press("Enter")
    page.wait_for_timeout(150)
    s = st(page)
    assert "顶部新建" in s["catNames"]


def test_dblclick_category(page, inst):
    reset(page, inst)
    page.locator('#catList .cat[title="工作"] .lbl').dblclick()
    page.wait_for_timeout(120)
    s = st(page)
    assert s["catModalOpen"] and s["focusOnInput"], "双击分类名未进入重命名"
    assert s["inputValue"] == "工作"
    page.keyboard.press("Control+A")
    page.keyboard.type("工作2")
    page.keyboard.press("Enter")
    page.wait_for_timeout(150)
    assert ("c1", "工作2") in cats_on_disk(inst)
    # 单击只切换筛选，不弹改名
    reset(page, inst)
    page.click('#catList .cat[title="工作"]')
    page.wait_for_timeout(120)
    s = st(page)
    assert not s["catModalOpen"], "单击分类不应进入改名"
    assert s["activeCat"] == "c1"


def test_menu_pollution(page, inst):
    reset(page, inst)
    cat_menu(page, "工作")
    page.keyboard.press("Escape")
    page.wait_for_timeout(40)
    assert st(page)["menuHidden"]
    page.click("#grid .tile", button="right")
    page.wait_for_timeout(60)
    s = st(page)
    assert s["visibleMenu"] == ["启动", "打开所在位置", "重命名", "移到分类…", "移除"], s["visibleMenu"]
    page.click('#menu button[data-act="movecat"]')
    page.wait_for_timeout(60)
    s = st(page)
    assert s["visibleMenu"] == ["→ 工作", "→ AI 工具", "‹ 返回"], s["visibleMenu"]
    page.click('#menu button:has-text("‹ 返回")')
    page.wait_for_timeout(60)
    s = st(page)
    assert s["visibleMenu"] == ["启动", "打开所在位置", "重命名", "移到分类…", "移除"], s["visibleMenu"]
    cat_menu(page, "工作")
    page.wait_for_timeout(40)
    s = st(page)
    assert s["visibleMenu"] == ["重命名分类", "换个颜色", "删除分类"], s["visibleMenu"]


def test_reserved_category_menu(page, inst):
    reset(page, inst)
    # 「常用」（default）只是数据落点，不再出现在胶囊条上
    assert "常用" not in st(page)["catNames"], st(page)["catNames"]
    page.click('#catList .cat[title="全部"]', button="right")
    page.wait_for_timeout(60)
    s = st(page)
    assert s["menuHidden"], "「全部」不应出现应用内菜单"
    assert s["visibleMenu"] == [], s["visibleMenu"]


def test_typing_isolation(page, inst):
    reset(page, inst)
    open_rename(page)
    for ch in ["a", "/", " ", "n"]:
        page.keyboard.type(ch)
    page.wait_for_timeout(100)
    s = st(page)
    assert s["catModalOpen"] and s["inputValue"] == "a/ n", s
    assert s["focusOnInput"], "输入过程中焦点丢失"
    assert not s["addModalOpen"], "输入内容误触添加弹层"
    page.keyboard.press("Alt+n")
    page.wait_for_timeout(100)
    s = st(page)
    assert s["catModalOpen"] and s["inputValue"] == "a/ n", "Alt+N 在输入框内误触"
    page.keyboard.press("Escape")
    page.wait_for_timeout(60)
    assert not st(page)["catModalOpen"]


def test_special_chars_name(page, inst):
    reset(page, inst)
    open_rename(page)
    page.keyboard.press("Control+A")
    page.keyboard.type("R&D 工具组-2026 _测试")
    page.keyboard.press("Enter")
    page.wait_for_timeout(150)
    assert ("c1", "R&D 工具组-2026 _测试") in cats_on_disk(inst)
    page.reload()
    page.wait_for_selector("#catList .cat")
    assert "R&D 工具组-2026 _测试" in st(page)["catNames"]


def test_add_item_regressions(page, inst):
    reset(page, inst)
    # 空路径 -> 错误提示 + 弹层保持
    page.evaluate("() => document.querySelector('#modalVeil').hidden = false")
    page.fill("#fPath", "")
    page.click("#confirmBtn")
    page.wait_for_timeout(100)
    s = page.evaluate("() => ({open: !document.querySelector('#modalVeil').hidden, err: document.querySelector('#modalError').textContent, hidden: document.querySelector('#modalError').hidden})")
    assert s["open"] and not s["hidden"] and s["err"] == "请填写路径或网址。", s
    # 识别类型（目录类路径由后端磁盘检查确认）
    txt = inst.dir / "readme.txt"
    txt.write_text("x", encoding="utf-8")
    cases = [("https://example.com", "链接"), ("C:\\Windows", "文件夹"),
             ("C:\\Windows\\System32\\notepad.exe", "程序"),
             (str(inst.probe), "脚本"), (str(txt), "文件")]
    for path, want in cases:
        page.fill("#fPath", path)
        page.wait_for_timeout(300)
        line = page.evaluate("() => document.querySelector('#detectLine').textContent")
        assert want in line, (path, line)
    # URL 末尾斜杠 + 空名称 -> 可读兜底名
    page.fill("#fName", "")
    page.fill("#fPath", "https://example.com/")
    page.click("#confirmBtn")
    page.wait_for_timeout(250)
    last = inst.data()["items"][-1]
    assert last["name"] == "example.com", last
    s = st(page)
    assert s["toast"] == "已收入 · example.com", s["toast"]
    # 指定名称
    page.evaluate("() => document.querySelector('#modalVeil').hidden = false")
    page.fill("#fName", "每日备份")
    page.fill("#fPath", str(inst.probe))
    page.click("#confirmBtn")
    page.wait_for_timeout(200)
    assert any(i["name"] == "每日备份" for i in inst.data()["items"])


def test_card_launch_and_rename(page, inst):
    reset(page, inst)
    launched = []
    page.route("**/api/launch", lambda route: (
        launched.append(route.request.post_data),
        route.fulfill(status=200, content_type="application/json", body='{"ok": true}')))
    try:
        page.click("#grid .tile")
        page.wait_for_timeout(200)
        assert launched, "点击卡片未调用启动接口"
        assert st(page)["toast"] == "已启动 · 探针脚本", st(page)["toast"]
    finally:
        page.unroute("**/api/launch")
    # 双击名称改名
    page.locator("#grid .tile .tile-name").first.dblclick()
    page.wait_for_timeout(100)
    assert page.evaluate("() => !!document.querySelector('.tile-rename')")
    page.keyboard.press("Control+A")
    page.keyboard.type("改名卡片")
    page.keyboard.press("Enter")
    page.wait_for_timeout(200)
    assert any(i["name"] == "改名卡片" for i in inst.data()["items"])


def test_card_menu_remove(page, inst):
    reset(page, inst)
    page.click("#grid .tile", button="right")
    page.wait_for_timeout(60)
    s = st(page)
    assert s["visibleMenu"] == ["启动", "打开所在位置", "重命名", "移到分类…", "移除"], s["visibleMenu"]
    page.click('#menu button[data-act="remove"]')
    page.wait_for_timeout(60)
    # Esc 取消二次确认：卡片保留
    page.keyboard.press("Escape")
    page.wait_for_timeout(80)
    assert page.evaluate("() => document.querySelector('#confirmVeil').hidden")
    assert "i1" in [i["id"] for i in inst.data()["items"]]
    # 再次确认删除
    page.click("#grid .tile", button="right")
    page.wait_for_timeout(60)
    page.click('#menu button[data-act="remove"]')
    page.wait_for_timeout(60)
    page.click("#confirmOk")
    page.wait_for_timeout(250)
    ids = [i["id"] for i in inst.data()["items"]]
    assert "i1" not in ids, ids
    assert len(ids) == 2


def test_category_delete(page, inst):
    reset(page, inst)
    page.click('#catList .cat[title="工作"]')
    page.wait_for_timeout(60)
    page.hover('#catList .cat[title="工作"]')
    page.click('#catList .cat[title="工作"] .cat-del')
    page.wait_for_timeout(60)
    s = page.evaluate("() => ({open: !document.querySelector('#confirmVeil').hidden, title: document.querySelector('#confirmTitle').textContent})")
    assert s["open"] and "删除分类「工作」？" == s["title"], s
    page.click("#confirmOk")
    page.wait_for_timeout(250)
    d = inst.data()
    assert all(c["id"] != "c1" for c in d["cats"])
    assert all(i["cat"] != "c1" for i in d["items"]), d["items"]
    assert st(page)["toast"] == "已删除分类，卡片归入「全部」"


def test_recolor(page, inst):
    reset(page, inst)
    cat_menu(page, "工作")
    page.click('#menu button:has-text("换个颜色")')
    page.wait_for_timeout(200)
    color = page.evaluate("() => document.querySelector('#catList .cat[data-cat=\"c1\"] .cat-ico').style.color")
    assert color == "rgb(210, 64, 30)", color
    assert inst.data()["cats"][1].get("color") == "#d2401e"


def test_search_and_keyboard(page, inst):
    reset(page, inst)
    # 搜索过滤
    page.click("#search")
    page.keyboard.type("探针")
    page.wait_for_timeout(100)
    assert st(page)["tileNames"] == ["探针脚本"], st(page)["tileNames"]
    page.keyboard.press("Control+A")
    page.keyboard.press("Backspace")
    page.wait_for_timeout(100)
    assert len(st(page)["tileNames"]) == 3

    # 搜索框回车启动第一项
    launched = []

    def fulfill_launch(route):
        launched.append(route.request.post_data)
        route.fulfill(status=200, content_type="application/json", body='{"ok": true}')

    page.route("**/api/launch", fulfill_launch)
    try:
        page.click("#search")
        page.keyboard.type("探针")
        page.keyboard.press("Enter")
        page.wait_for_timeout(250)
        assert launched, "搜索框回车未启动搜索结果"
        assert st(page)["toast"] == "已启动 · 探针脚本"
        page.evaluate("() => document.querySelector('#toast').hidden = true")
        # 非输入焦点回车启动第一张可见卡片
        launched.clear()
        page.evaluate("() => document.querySelector('#search').blur()")
        page.keyboard.press("Enter")
        page.wait_for_timeout(250)
        assert launched, "普通回车未启动第一张卡片"
    finally:
        page.unroute("**/api/launch")

    # '/' 聚焦搜索
    page.evaluate("() => document.activeElement.blur()")
    page.keyboard.press("/")
    page.wait_for_timeout(100)
    assert page.evaluate("() => document.activeElement.id") == "search"
    page.keyboard.press("Escape")
    page.wait_for_timeout(60)
    assert page.evaluate("() => document.activeElement.id") != "search"

    # 直接打字 = 搜索：按 a 不应再打开添加弹层，而是把 a 写进搜索框
    page.evaluate("() => document.activeElement.blur()")
    page.keyboard.press("a")
    page.wait_for_timeout(100)
    assert not st(page)["addModalOpen"], "按 a 不应打开添加弹层"
    assert page.evaluate("() => document.querySelector('#search').value") == "a", "按 a 未进入搜索框"
    assert page.evaluate("() => document.activeElement.id") == "search", "直接打字后搜索框未聚焦"
    page.keyboard.press("Escape")
    page.wait_for_timeout(60)
    assert page.evaluate("() => document.querySelector('#search').value") == "a"
    page.evaluate("() => { const s = document.querySelector('#search'); s.value = ''; s.blur(); }")

    # 呼出（热键 / 托盘）后搜索框就绪：聚焦 + 旧关键词全选，直接打字即覆盖
    page.evaluate("() => { const s = document.querySelector('#search'); s.value = '旧词'; }")
    page.evaluate("() => window.__bathubOnShow()")
    page.wait_for_timeout(80)
    sel = page.evaluate("""() => {
        const s = document.querySelector('#search');
        return {id: document.activeElement.id, start: s.selectionStart, end: s.selectionEnd,
                len: s.value.length};
    }""")
    assert sel["id"] == "search", "呼出后搜索框未聚焦：%r" % (sel,)
    assert sel["start"] == 0 and sel["end"] == sel["len"] and sel["len"] == 2, "呼出后旧关键词未全选：%r" % (sel,)
    page.keyboard.type("b")
    page.wait_for_timeout(80)
    assert page.evaluate("() => document.querySelector('#search').value") == "b", "呼出后打字未覆盖旧关键词"
    page.evaluate("() => { const s = document.querySelector('#search'); s.value = ''; s.blur(); }")
    page.wait_for_timeout(60)

    # Alt+A 打开添加弹层
    page.evaluate("() => document.activeElement.blur()")
    page.keyboard.press("Alt+a")
    page.wait_for_timeout(120)
    assert st(page)["addModalOpen"], "Alt+A 未打开添加弹层"
    page.keyboard.press("Escape")
    page.wait_for_timeout(60)
    assert not st(page)["addModalOpen"]


def test_tab_cycles_categories(page, inst):
    """Tab 从左到右切换分类，Shift+Tab 反向，两端环绕。"""
    reset(page, inst)
    page.evaluate("() => document.activeElement.blur()")

    def active():
        return page.evaluate(
            "() => (document.querySelector('#catList .cat.active') || {}).textContent || ''")

    assert "全部" in active(), active()
    page.keyboard.press("Tab")
    page.wait_for_timeout(80)
    assert "工作" in active(), active()
    page.keyboard.press("Tab")
    page.wait_for_timeout(80)
    assert "AI 工具" in active(), active()
    # 末端环绕回「全部」
    page.keyboard.press("Tab")
    page.wait_for_timeout(80)
    assert "全部" in active(), active()
    # Shift+Tab 反向
    page.keyboard.press("Shift+Tab")
    page.wait_for_timeout(80)
    assert "AI 工具" in active(), active()
    page.keyboard.press("Shift+Tab")
    page.wait_for_timeout(80)
    assert "工作" in active(), active()
    # localStorage 持久化选中态
    assert page.evaluate("() => localStorage.getItem('bathub.cat')") == "c1"
    # 弹层打开时不拦截 Tab（原生焦点切换，不切分类）
    page.keyboard.press("Alt+a")
    page.wait_for_timeout(120)
    assert st(page)["addModalOpen"]
    page.keyboard.press("Tab")
    page.wait_for_timeout(80)
    assert "工作" in active(), "弹层打开时 Tab 不应切换分类：%r" % (active(),)
    page.keyboard.press("Escape")
    page.wait_for_timeout(60)


def test_pillbar_layout(page, inst):
    """原 test_sidebar_collapse_persist：侧栏移除，分类改为顶部胶囊条。"""
    reset(page, inst)
    s = st(page)
    assert not s["hasSidebar"], "侧边栏应已移除"
    assert s["catbarAboveGrid"], "胶囊分类条应在网格上方"
    assert s["catbarRadius"] == "999px", "分类应为胶囊形：%r" % s["catbarRadius"]
    assert s["catNames"][0] == "全部", s["catNames"]
    assert "常用" not in s["catNames"], "「常用」不应出现在胶囊条：%r" % s["catNames"]
    # 激活态胶囊为深色（Apple label 色）填充，刷新后选中态保持
    page.click('#catList .cat[title="工作"]')
    page.wait_for_timeout(80)
    bg = page.evaluate("() => getComputedStyle(document.querySelector('#catList .cat.active')).backgroundColor")
    assert bg == "rgb(29, 29, 31)", bg
    page.reload()
    page.wait_for_selector("#catList .cat")
    assert st(page)["activeCat"] == "c1", "刷新后选中分类未保持"


def test_language_switch(page, inst):
    reset(page, inst)
    page.click("#tbLang")
    page.wait_for_timeout(200)
    s = page.evaluate("() => ({lang: document.documentElement.lang, add: document.querySelector('#catAddBtn').textContent.trim(), cats: [...document.querySelectorAll('#catList .cat')].map(b => b.title)})")
    assert s["lang"] == "en" and s["add"] == "New category", s
    assert s["cats"] == ["All", "工作", "AI 工具"], s["cats"]
    assert inst.data()["settings"]["lang"] == "en"
    # 英文下的分类弹窗文案
    page.click("#catAddBtn")
    page.wait_for_timeout(60)
    m = page.evaluate("() => ({title: document.querySelector('#catModalTitle').textContent, btn: document.querySelector('#catConfirmBtn').textContent, sub: document.querySelector('#catModalSub').textContent, cancel: document.querySelector('#catCancelBtn').textContent})")
    assert m["title"] == "New category" and m["btn"] == "Create" and m["cancel"] == "Cancel", m
    page.keyboard.press("Escape")
    page.wait_for_timeout(60)
    page.click("#tbLang")
    page.wait_for_timeout(200)
    s = page.evaluate("() => ({lang: document.documentElement.lang, add: document.querySelector('#catAddBtn').textContent.trim()})")
    assert s["lang"] == "zh-CN" and s["add"] == "新建分类", s


def test_english_movecat_labels(page, inst):
    """AC-139/AC-140：英文界面「移到分类…」子菜单不再列出 default（General 已隐藏），自定义名保持原样。"""
    inst.seed["settings"]["lang"] = "en"
    try:
        reset(page, inst)
        page.click("#grid .tile", button="right")
        page.wait_for_timeout(60)
        page.click('#menu button[data-act="movecat"]')
        page.wait_for_timeout(60)
        s = st(page)
        assert s["visibleMenu"] == ["→ 工作", "→ AI 工具", "‹ Back"], s["visibleMenu"]
        page.keyboard.press("Escape")
        page.wait_for_timeout(40)
        # 分类右键菜单同样是英文（不含内置中文残留）
        cat_menu(page, "工作")
        s = st(page)
        assert s["visibleMenu"] == ["Rename category", "Recolor", "Delete category"], s["visibleMenu"]
    finally:
        inst.seed["settings"]["lang"] = "zh"


def test_dblclick_rename_no_launch(page, inst):
    """O1：双击卡片名称进入改名时不得触发 /api/launch；单击名称仍应启动。"""
    reset(page, inst)
    launched = []

    def record(route):
        launched.append(route.request.post_data)
        route.fulfill(status=200, content_type="application/json", body='{"ok": true}')

    page.route("**/api/launch", record)
    try:
        page.locator("#grid .tile .tile-name").first.dblclick()
        page.wait_for_timeout(900)
        assert page.evaluate("() => !!document.querySelector('.tile-rename')"), "双击未进入改名"
        assert launched == [], "双击改名触发了启动请求: %r" % launched
        page.keyboard.press("Escape")
        page.wait_for_timeout(250)
        # 单击名称仍是启动（等满双击判定窗口后）
        page.locator("#grid .tile .tile-name").first.click()
        page.wait_for_timeout(900)
        assert len(launched) == 1, launched
        assert st(page)["toast"] == "已启动 · 探针脚本", st(page)["toast"]
    finally:
        page.unroute("**/api/launch")


def test_launch_failure_and_icon_fallback(page, inst):
    """F2 前端侧：非 200 响应仍按 body.ok 处理（红色 toast）；/api/icon 404 回退字形。"""
    reset(page, inst)
    code, body = http_status(inst.base + "api/items", "POST",
                             {"name": "坏路径", "path": "C:\\__nope__\\none.exe", "cat": "default"})
    assert code == 200, (code, body)
    item_id = json.loads(body)["id"]
    page.reload()
    page.wait_for_selector('#grid .tile[data-id="%s"]' % item_id)
    page.wait_for_selector('.tile[data-id="%s"] .glyph' % item_id, timeout=5000)
    page.locator('#grid .tile[data-id="%s"]' % item_id).click()
    page.wait_for_timeout(800)
    s = st(page)
    assert s["toast"] and s["toast"].startswith("启动失败："), s["toast"]
    assert s["toastErr"], "启动失败未使用红色 toast"


def test_api_status_codes(page, inst):
    """F2 服务端侧：JSON 错误响应必须透传真实 HTTP 状态码。"""
    code, body = http_status(inst.base + "api/icon?path=C:\\__nope__\\none.exe")
    assert code == 404, (code, body)
    assert json.loads(body) == {"ok": False}, body

    code, body = http_status(inst.base + "api/launch", "POST", {"id": "nope"})
    assert code == 404, (code, body)
    assert json.loads(body)["error"] == "not found", body

    code, body = http_status(inst.base + "api/nonexistent")
    assert code == 404, (code, body)
    code, body = http_status(inst.base + "api/nonexistent", "POST", {})
    assert code == 404, (code, body)

    code, body = http_status(inst.base + "api/items", "POST",
                             {"name": "坏路径", "path": "C:\\__nope__\\none.exe", "cat": "default"})
    assert code == 200, (code, body)
    item_id = json.loads(body)["id"]
    code, body = http_status(inst.base + "api/launch", "POST", {"id": item_id})
    assert code == 500, (code, body)
    assert json.loads(body)["ok"] is False, body


def test_settings_panel(page, inst):
    reset(page, inst)
    page.click("#tbSettings")
    page.wait_for_timeout(200)
    s = page.evaluate("() => ({open: !document.querySelector('#settingsVeil').hidden, title: document.querySelector('#settingsTitle').textContent, chip: document.querySelector('#hotkeyChip').textContent})")
    assert s["open"] and s["title"] == "设置", s
    # 切换「启动时只驻留托盘」并落盘
    page.click("#swStartHidden")
    page.wait_for_timeout(200)
    assert inst.data()["settings"]["start_hidden"] is True, inst.data()["settings"]
    page.click("#settingsDone")
    page.wait_for_timeout(100)
    assert not st(page)["catModalOpen"]


def test_tour_replay(page, inst):
    reset(page, inst)
    page.click("#tbSettings")
    page.wait_for_timeout(200)
    page.click("#replayTour")
    page.wait_for_timeout(200)
    s = page.evaluate("() => ({open: !document.querySelector('#tourOverlay').hidden, title: document.querySelector('#tourTitle').textContent})")
    assert s["open"] and s["title"] == "欢迎来到 Thunder·HUB", s
    page.click("#tourSkip")
    page.wait_for_timeout(200)
    assert page.evaluate("() => document.querySelector('#tourOverlay').hidden")
    # 再点新建分类应正常（引导结束不残留遮罩）
    page.click("#catAddBtn")
    page.wait_for_timeout(60)
    assert st(page)["catModalOpen"]


def test_category_drag_order(page, inst):
    reset(page, inst)
    src = page.locator('#catList .cat[title="AI 工具"]')
    dst = page.locator('#catList .cat[title="工作"]')
    box = dst.bounding_box()
    src.drag_to(dst, target_position={"x": 6, "y": box["height"] / 2})
    page.wait_for_timeout(600)
    assert [c["name"] for c in inst.data()["cats"]] == ["常用", "AI 工具", "工作"], \
        [c["name"] for c in inst.data()["cats"]]
    page.reload()
    page.wait_for_selector("#catList .cat")
    assert st(page)["catNames"] == ["全部", "AI 工具", "工作"], st(page)["catNames"]


def test_card_drag_to_category(page, inst):
    reset(page, inst)
    page.locator('#grid .tile[data-id="i3"]').drag_to(
        page.locator('#catList .cat[title="工作"]'))
    page.wait_for_timeout(600)
    cats = {i["id"]: i["cat"] for i in inst.data()["items"]}
    assert cats["i3"] == "c1", cats
    assert st(page)["toast"] == "「示例网址」已移到 · 工作", st(page)["toast"]
    page.reload()
    page.wait_for_selector("#catList .cat")
    page.click('#catList .cat[title="工作"]')
    page.wait_for_timeout(100)
    assert "示例网址" in st(page)["tileNames"], st(page)["tileNames"]


def test_counts_and_ghost(page, inst):
    reset(page, inst)
    counts = page.evaluate("() => [...document.querySelectorAll('#catList .cat')].map(b => [b.title, b.querySelector('.num').textContent])")
    assert counts == [["全部", "3"], ["工作", "2"], ["AI 工具", "1"]], counts
    # 新建的空分类应显示空态占位
    page.click("#catAddBtn")
    page.wait_for_timeout(40)
    page.keyboard.type("空分类")
    page.keyboard.press("Enter")
    page.wait_for_timeout(200)
    page.click('#catList .cat[title="空分类"]')
    page.wait_for_timeout(100)
    ghost = page.evaluate("() => { const g = document.querySelector('.tile-ghost'); return g ? g.textContent : null; }")
    assert ghost and "还空着" in ghost, ghost


# ---------------------------------------------------------------- 主流程
TESTS = [
    test_rename_expanded,
    test_rename_esc_cancel,
    test_rename_mask_click_saves,
    test_rename_cancel_button,
    test_rename_empty_name,
    test_rename_failure_error,
    test_rename_three_times,
    test_rename_pillbar,
    test_new_category,
    test_new_category_empty_and_repeat,
    test_new_category_shortcut,
    test_new_category_pillbar,
    test_dblclick_category,
    test_menu_pollution,
    test_reserved_category_menu,
    test_typing_isolation,
    test_special_chars_name,
    test_add_item_regressions,
    test_card_launch_and_rename,
    test_card_menu_remove,
    test_category_delete,
    test_recolor,
    test_search_and_keyboard,
    test_tab_cycles_categories,
    test_pillbar_layout,
    test_language_switch,
    test_english_movecat_labels,
    test_dblclick_rename_no_launch,
    test_launch_failure_and_icon_fallback,
    test_api_status_codes,
    test_settings_panel,
    test_tour_replay,
    test_category_drag_order,
    test_card_drag_to_category,
    test_counts_and_ghost,
]


def main():
    inst = Instance()
    inst.start()
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 1100, "height": 720})
            js_errors = []
            page.on("pageerror", lambda exc: js_errors.append(str(exc)))
            for fn in TESTS:
                name = fn.__name__
                try:
                    fn(page, inst)
                except Exception as exc:  # noqa: BLE001 - 测试汇总需要
                    FAILS.append((name, repr(exc)))
                    print("FAIL  %-32s %s" % (name, exc))
                else:
                    PASSES.append(name)
                    print("PASS  %s" % name)
            if js_errors:
                FAILS.append(("pageerror", "; ".join(js_errors)))
                print("FAIL  pageerror                  %s" % js_errors)
            else:
                PASSES.append("no_uncaught_js_errors")
                print("PASS  no_uncaught_js_errors")
            browser.close()
    finally:
        inst.cleanup()

    print("\n%d passed, %d failed" % (len(PASSES), len(FAILS)))
    if FAILS:
        for name, err in FAILS:
            print("  FAILED %s: %s" % (name, err))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
