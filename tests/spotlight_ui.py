#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""新版「聚焦」界面（spotlight/）的 UI 自动化测试。

用法（项目根目录）：
    python tests/spotlight_ui.py

覆盖：
  - 空闲态：只显示呼出提示，浮层不可见
  - Alt+D 呼出/收起；呼出后搜索框自动聚焦
  - 层级与克制感：单层结构、无装饰性胶囊/徽章、无 emoji 图标
  - Lucide 图标：每行一个 svg[data-lucide]，名称与条目类型对应
  - 单一强调色：选中行图标使用系统蓝，未选中行不用
  - 分类 Tab：横向切换、下划线指示器与当前 Tab 精确对齐、间距一致
  - 搜索过滤 + <mark> 高亮 + 底部状态计数
  - ↑/↓ 选择、Enter 打开（toast）、Esc 先清空再关闭
  - 空结果态、再次呼出重置、点击遮罩关闭
  - 减少动态效果（prefers-reduced-motion）与暗色模式
  - server.py 的 /spotlight 路由（含 404 与目录穿越拦截）与真实数据链路
  - file:// 直接打开
  - 无未捕获 JS 异常

截图输出：docs/qa/evidence/spotlight/
"""
import json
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
EVID = ROOT / "docs" / "qa" / "evidence" / "spotlight"

RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append({"name": name, "ok": bool(ok), "detail": detail})
    print(("PASS  " if ok else "FAIL  ") + name + ("  |  " + detail if detail else ""), flush=True)


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def start_static_server():
    port = free_port()
    proc = subprocess.Popen(
        [sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1"],
        cwd=str(ROOT), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = "http://127.0.0.1:%d" % port
    deadline = time.time() + 20
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(base + "/spotlight/index.html", timeout=0.5) as r:
                if r.status == 200:
                    return proc, base
        except Exception:
            time.sleep(0.1)
    proc.terminate()
    raise RuntimeError("static server did not become ready")


def start_handler_server():
    """临时副本 + 真实 server.Handler，用来验证 /spotlight 路由与真实数据链路。"""
    tmp = Path(tempfile.mkdtemp(prefix="thunderhub-spotlight-"))
    shutil.copytree(ROOT / "spotlight", tmp / "spotlight")
    shutil.copy2(ROOT / "server.py", tmp / "server.py")
    seed = {
        "items": [{"id": "real1", "name": "真实条目", "path": "C:\\Windows",
                   "kind": "folder", "cat": "default", "added": 1700000000}],
        "cats": [{"id": "default", "name": "常用"}],
        "settings": {"lang": "zh", "hotkey": True, "hotkey_combo": "alt+d"},
    }
    (tmp / "launcher-data.json").write_text(
        json.dumps(seed, ensure_ascii=False), encoding="utf-8")
    port = free_port()
    code = ("import server\n"
            "srv = server.ThreadingHTTPServer(('127.0.0.1', %d), server.Handler)\n"
            "print('READY', flush=True)\n"
            "srv.serve_forever()\n" % port)
    proc = subprocess.Popen([sys.executable, "-c", code], cwd=str(tmp),
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    base = "http://127.0.0.1:%d" % port
    deadline = time.time() + 30
    while time.time() < deadline:
        if proc.poll() is not None:
            out = proc.stdout.read() if proc.stdout else ""
            raise RuntimeError("handler server exited early:\n" + out)
        try:
            with urllib.request.urlopen(base + "/api/settings", timeout=0.5) as r:
                if r.status == 200:
                    return proc, tmp, base
        except Exception:
            time.sleep(0.12)
    proc.terminate()
    raise RuntimeError("handler server did not become ready")


def http_get(url):
    try:
        with urllib.request.urlopen(url, timeout=5) as r:
            return r.status, r.headers.get("Content-Type", ""), r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Content-Type", ""), e.read()


def key(page, keys):
    page.keyboard.press(keys)


def wait_overlay(page, visible, timeout=3000):
    """等浮层显隐过渡真正结束（visibility 被过渡延迟），避免断言抖动。"""
    want = "visible" if visible else "hidden"
    page.wait_for_function(
        """(want) => getComputedStyle(document.querySelector('#palette')).visibility === want""",
        arg=want, timeout=timeout)


def shot(page, name):
    EVID.mkdir(parents=True, exist_ok=True)
    path = EVID / (name + ".png")
    page.screenshot(path=str(path))
    return "docs/qa/evidence/spotlight/" + name + ".png"


def hex_to_rgb(value):
    v = value.strip().lstrip("#")
    if len(v) == 3:
        v = "".join(c * 2 for c in v)
    return tuple(int(v[i:i + 2], 16) for i in (0, 2, 4))


def same_color(css_rgb, hex_value):
    nums = [int(x) for x in css_rgb.replace("rgb(", "").replace(")", "").split(",")[:3]]
    return tuple(nums) == hex_to_rgb(hex_value)


def state_of(page):
    return page.evaluate("""() => {
        const body = document.body;
        const palette = document.querySelector('#palette');
        const scrim = document.querySelector('#scrim');
        const cs = getComputedStyle(palette);
        const tabs = [...document.querySelectorAll('#tabs .tab')];
        const active = document.querySelector('#tabs .tab[aria-selected="true"]');
        const line = document.querySelector('#tabsLine');
        const rows = [...document.querySelectorAll('#list .row')];
        const selRow = document.querySelector('#list .row.is-sel');
        return {
            open: body.classList.contains('is-open'),
            ready: body.dataset.ready || '',
            source: body.dataset.source || '',
            frames: document.querySelectorAll('.wall,.scrim').length,
            paletteVisibility: cs.visibility,
            backdrop: cs.backdropFilter || cs.webkitBackdropFilter || 'none',
            bg: cs.backgroundColor,
            radius: parseFloat(cs.borderTopLeftRadius),
            bodyBg: getComputedStyle(body).backgroundColor,
            vw: window.innerWidth,
            vh: window.innerHeight,
            shadow: cs.boxShadow,
            borderW: cs.borderTopWidth,
            box: (() => {
                const r = palette.getBoundingClientRect();
                return {x: Math.round(r.left), y: Math.round(r.top),
                        w: Math.round(r.width), h: Math.round(r.height)};
            })(),
            focus: document.activeElement ? document.activeElement.id : '',
            query: document.querySelector('#q').value,
            tabs: tabs.map(t => ({cat: t.dataset.cat, text: t.textContent.trim(),
                                  selected: t.getAttribute('aria-selected') === 'true'})),
            tabGap: getComputedStyle(document.querySelector('#tabs')).columnGap,
            tabMetrics: tabs.map(t => {
                const c = getComputedStyle(t), r = t.getBoundingClientRect();
                return {h: Math.round(r.height), pl: c.paddingLeft, pr: c.paddingRight,
                        fs: c.fontSize};
            }),
            lineLeft: parseFloat(line.style.left || '0'),
            lineWidth: parseFloat(line.style.width || '0'),
            activeLeft: active ? active.offsetLeft : -1,
            activeWidth: active ? active.offsetWidth : -1,
            accent: getComputedStyle(document.documentElement).getPropertyValue('--accent').trim(),
            selIconColor: selRow ? getComputedStyle(selRow.querySelector('.row-ico')).color : '',
            icons: [...document.querySelectorAll('#list .row .row-ico')].map(s => s.dataset.lucide),
            rows: rows.map(r => ({id: r.dataset.id,
                                  name: r.querySelector('.row-name').textContent,
                                  selected: r.classList.contains('is-sel')})),
            decorative: document.querySelectorAll('.row-chip,.tab-n,.field-tag,.deck').length,
            fieldMark: (() => {
                const m = document.querySelector('.field-mark');
                if (!m) return null;
                const r = m.getBoundingClientRect();
                return {tag: m.tagName, ok: m.complete && m.naturalWidth > 0,
                        w: Math.round(r.width), radius: parseFloat(getComputedStyle(m).borderTopLeftRadius)};
            })(),
            magnifier: document.querySelectorAll('.field-ico').length,
            closeBtn: (() => {
                const b = document.querySelector('#closeBtn');
                return b ? {label: b.getAttribute('aria-label'), title: b.title} : null;
            })(),
            manageBtn: !!document.querySelector('#manageBtn'),
            clearBtn: !!document.querySelector('#clearBtn'),
            tiles: [...document.querySelectorAll('#list .row-tile')].map(t => {
                const c = getComputedStyle(t), r = t.getBoundingClientRect();
                return {w: Math.round(r.width), h: Math.round(r.height),
                        radius: parseFloat(c.borderTopLeftRadius), bg: c.backgroundColor};
            }),
            app: body.dataset.app || '',
            emojiGlyphs: [...document.querySelectorAll('#list .row-ico')]
                            .filter(s => s.textContent.trim().length > 0).length,
            empty: !!document.querySelector('#list .list-empty'),
            status: document.querySelector('#status').textContent,
            marks: document.querySelectorAll('#list mark').length
        };
    }""")


def run():
    proc, base = start_static_server()
    js_errors = []
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)

            # ------------------------------------------------ 亮色 / 默认
            ctx = browser.new_context(viewport={"width": 1280, "height": 800})
            page = ctx.new_page()
            page.on("pageerror", lambda e: js_errors.append(str(e)))
            page.goto(base + "/spotlight/", wait_until="load")
            page.wait_for_selector("body[data-ready='1']", timeout=8000)

            s = state_of(page)
            check("空闲态只显示呼出提示，面板不可见、页面无底图/遮罩",
                  (not s["open"]) and s["paletteVisibility"] == "hidden"
                  and s["frames"] == 0 and s["source"] == "mock",
                  "palette=%s frames=%d source=%s"
                  % (s["paletteVisibility"], s["frames"], s["source"]))
            idle_shot = shot(page, "spotlight-idle")

            key(page, "Alt+d")
            wait_overlay(page, True)
            page.wait_for_timeout(260)
            s = state_of(page)
            check("Alt+D 呼出：浮层可见、搜索框聚焦",
                  s["open"] and s["paletteVisibility"] == "visible" and s["focus"] == "q",
                  "focus=%s" % s["focus"])

            check("层级克制：无嵌套卡片、无装饰胶囊/徽章",
                  s["decorative"] == 0, "decorative=%d" % s["decorative"])

            check("分类 Tab：5 个、单选、下划线对齐当前 Tab",
                  len(s["tabs"]) == 5 and s["tabs"][0]["cat"] == "all"
                  and [t["selected"] for t in s["tabs"]].count(True) == 1
                  and abs(s["lineLeft"] - s["activeLeft"]) <= 1
                  and abs(s["lineWidth"] - s["activeWidth"]) <= 1,
                  "tabs=%r line=%.0f/%.0f active=%.0f/%.0f"
                  % ([t["cat"] for t in s["tabs"]], s["lineLeft"], s["lineWidth"],
                     s["activeLeft"], s["activeWidth"]))

            heights = {m["h"] for m in s["tabMetrics"]}
            h0 = next(iter(heights))
            check("Tab 间距与尺寸一致（gap 2px、左右内边距统一、同高）",
                  s["tabGap"] == "2px" and len(heights) == 1 and 38 <= h0 <= 40
                  and {m["pl"] for m in s["tabMetrics"]} == {"10px"}
                  and {m["pr"] for m in s["tabMetrics"]} == {"10px"},
                  "gap=%s height=%d pads=%r"
                  % (s["tabGap"], h0, [(m["pl"], m["pr"]) for m in s["tabMetrics"]][:2]))

            check("Lucide 图标：每行一个线性 SVG，无 emoji 字形",
                  len(s["icons"]) == 10 and s["emojiGlyphs"] == 0
                  and set(s["icons"]) <= {"script", "app", "folder", "link", "shortcut", "file"},
                  "icons=%r emoji=%d" % (s["icons"][:5], s["emojiGlyphs"]))

            check("单一强调色：仅选中行图标使用系统蓝",
                  same_color(s["selIconColor"], s["accent"]) and s["accent"].startswith("#"),
                  "selIcon=%s accent=%s" % (s["selIconColor"], s["accent"]))

            check("每个图标都有 34px 正方形底块（圆角 9px、非透明底）",
                  len(s["tiles"]) == 10
                  and {(t["w"], t["h"]) for t in s["tiles"]} == {(34, 34)}
                  and {t["radius"] for t in s["tiles"]} == {9}
                  and all(t["bg"].startswith("rgba(") and not t["bg"].endswith(", 0)")
                          for t in s["tiles"]),
                  "tiles=%d sample=%r" % (len(s["tiles"]), s["tiles"][:2]))

            check("搜索框左侧是品牌 logo（图片已加载，26px、圆角 7px），不是放大镜",
                  s["fieldMark"] is not None and s["fieldMark"]["tag"] == "IMG"
                  and s["fieldMark"]["ok"] and s["fieldMark"]["w"] == 26
                  and s["fieldMark"]["radius"] == 7 and s["magnifier"] == 0,
                  "mark=%r magnifier=%d" % (s["fieldMark"], s["magnifier"]))

            check("右上角 × 是关闭按钮（不是清空）",
                  s["closeBtn"] is not None and s["closeBtn"]["label"] == "关闭"
                  and s["clearBtn"] is False,
                  "close=%r" % (s["closeBtn"],))

            check("底栏有「管理」入口",
                  s["manageBtn"], "manage=%s" % s["manageBtn"])

            check("没有底框：面板铺满视口，无圆角/描边/阴影/模糊，实底不透明",
                  s["frames"] == 0
                  and s["box"] == {"x": 0, "y": 0, "w": s["vw"], "h": s["vh"]}
                  and s["radius"] == 0 and s["shadow"] == "none" and s["borderW"] == "0px"
                  and s["backdrop"] == "none"
                  and s["bg"].startswith("rgb(") and s["bodyBg"].startswith("rgb("),
                  "frames=%d box=%r vw/vh=%r/%r radius=%s shadow=%r border=%s backdrop=%r bg=%s"
                  % (s["frames"], s["box"], s["vw"], s["vh"], s["radius"], s["shadow"],
                     s["borderW"], s["backdrop"], s["bg"]))

            light_shot = shot(page, "spotlight-light")

            # ←/→ 切换分类
            key(page, "ArrowRight")
            page.wait_for_timeout(220)
            s1 = state_of(page)
            key(page, "ArrowLeft")
            page.wait_for_timeout(220)
            s2 = state_of(page)
            check("←/→ 横向切换分类",
                  s1["tabs"][1]["selected"] and s1["rows"] and
                  s2["tabs"][0]["selected"] and len(s2["rows"]) == 10,
                  "right=%s left=%s"
                  % ([t["cat"] for t in s1["tabs"] if t["selected"]],
                     [t["cat"] for t in s2["tabs"] if t["selected"]]))

            # Tab / Shift+Tab 切换分类
            key(page, "Tab")
            page.wait_for_timeout(220)
            s_tab = state_of(page)
            tab_cat = [t["cat"] for t in s_tab["tabs"] if t["selected"]][0]
            key(page, "Shift+Tab")
            page.wait_for_timeout(220)
            s_tab2 = state_of(page)
            back_cat = [t["cat"] for t in s_tab2["tabs"] if t["selected"]][0]
            check("Tab / Shift+Tab 横向切换分类",
                  tab_cat == "default" and back_cat == "all"
                  and abs(s_tab["lineLeft"] - s_tab["activeLeft"]) <= 1,
                  "tab=%s back=%s" % (tab_cat, back_cat))

            page.click('#tabs .tab[data-cat="life"]')
            page.wait_for_timeout(200)
            s = state_of(page)
            names = [r["name"] for r in s["rows"]]
            check("点击 Tab 切换内容（下划线跟随）",
                  s["tabs"][4]["selected"] and sorted(names) == sorted(["Photoshop", "家庭相册"])
                  and abs(s["lineLeft"] - s["activeLeft"]) <= 1,
                  "names=%r" % (names,))

            # 搜索过滤 + 高亮
            page.click('#tabs .tab[data-cat="all"]')
            page.wait_for_timeout(160)
            page.click("#q")
            key(page, "Control+a")
            page.keyboard.type("备份")
            page.wait_for_timeout(240)
            s = state_of(page)
            check("搜索过滤 + 命中高亮 + 状态计数",
                  [r["name"] for r in s["rows"]] == ["每日备份"] and s["marks"] >= 1
                  and s["status"] == "1 项结果",
                  "rows=%r marks=%d status=%r"
                  % ([r["name"] for r in s["rows"]], s["marks"], s["status"]))

            filtered_shot = shot(page, "spotlight-filtered")

            key(page, "Enter")
            page.wait_for_timeout(220)
            toast = page.evaluate("""() => {
                const t = document.querySelector('#toast');
                return {hidden: t.hidden, text: t.textContent,
                        show: t.classList.contains('is-show')}; }""")
            check("Enter 打开选中项并提示",
                  (not toast["hidden"]) and toast["show"] and "每日备份" in toast["text"],
                  "toast=%r" % (toast["text"],))

            # Esc：先清空关键词，再关闭
            key(page, "Escape")
            page.wait_for_timeout(140)
            s = state_of(page)
            still_open, cleared = s["open"], s["query"] == ""
            key(page, "Escape")
            wait_overlay(page, False)
            s = state_of(page)
            check("Esc 先清空关键词、再关闭浮层",
                  still_open and cleared and (not s["open"])
                  and s["paletteVisibility"] == "hidden",
                  "open=%s query=%r" % (s["open"], s["query"]))

            # 空结果
            key(page, "Alt+d")
            wait_overlay(page, True)
            page.wait_for_timeout(240)
            page.click("#q")
            page.keyboard.type("zzz-no-match")
            page.wait_for_timeout(240)
            s = state_of(page)
            check("无结果：空状态可见、状态 0 项",
                  s["empty"] and s["status"] == "0 项结果" and not s["rows"],
                  "status=%r" % s["status"])
            shot(page, "spotlight-empty")

            # 重置
            key(page, "Escape")
            key(page, "Escape")
            wait_overlay(page, False)
            key(page, "Alt+d")
            wait_overlay(page, True)
            page.wait_for_timeout(240)
            s = state_of(page)
            check("再次呼出重置关键词与分类",
                  s["open"] and s["query"] == "" and s["tabs"][0]["selected"]
                  and len(s["rows"]) == 10,
                  "query=%r" % s["query"])

            # 没有遮罩：点面板空白处不会误关
            page.mouse.click(12, 12)
            page.wait_for_timeout(160)
            s = state_of(page)
            check("面板铺满窗口后没有遮罩，点空白不会误关",
                  s["open"] and s["paletteVisibility"] == "visible",
                  "open=%s" % s["open"])
            key(page, "Escape")
            wait_overlay(page, False)
            ctx.close()

            # ------------------------------------------------ 暗色模式
            ctx_dark = browser.new_context(viewport={"width": 1280, "height": 800},
                                           color_scheme="dark")
            page_dark = ctx_dark.new_page()
            page_dark.on("pageerror", lambda e: js_errors.append("dark: " + str(e)))
            page_dark.goto(base + "/spotlight/", wait_until="load")
            page_dark.wait_for_selector("body[data-ready='1']", timeout=8000)
            key(page_dark, "Alt+d")
            wait_overlay(page_dark, True)
            page_dark.wait_for_timeout(300)
            d = state_of(page_dark)
            dark_shot = shot(page_dark, "spotlight-dark")
            rgb = [int(x) for x in d["bg"].replace("rgb(", "").replace(")", "").split(",")[:3]]
            check("暗色模式：实底深色面板 + 系统蓝强调色",
                  max(rgb) < 80 and d["frames"] == 0 and d["radius"] == 0
                  and same_color(d["selIconColor"], d["accent"]),
                  "bg=%r" % (d["bg"],))
            ctx_dark.close()

            # ------------------------------------------------ 减少动态效果
            ctx_rm = browser.new_context(viewport={"width": 1280, "height": 800},
                                         reduced_motion="reduce")
            page_rm = ctx_rm.new_page()
            page_rm.on("pageerror", lambda e: js_errors.append("reduced: " + str(e)))
            page_rm.goto(base + "/spotlight/", wait_until="load")
            page_rm.wait_for_selector("body[data-ready='1']", timeout=8000)
            key(page_rm, "Alt+d")
            wait_overlay(page_rm, True)
            page_rm.wait_for_timeout(200)
            rm = page_rm.evaluate("""() => {
                const cs = getComputedStyle(document.querySelector('#palette'));
                return {open: document.body.classList.contains('is-open'),
                        trans: cs.transitionDuration}; }""")
            rm_shot = shot(page_rm, "spotlight-reduced-motion")
            check("减少动态效果：过渡近乎立即完成",
                  rm["open"] and all(float(x.replace("s", "")) <= 0.002
                                     for x in rm["trans"].split(",")),
                  "trans=%s" % rm["trans"])
            ctx_rm.close()

            # ------------------------------------------------ 应用内模式（?inapp=1）
            ctx_app = browser.new_context(viewport={"width": 1280, "height": 800})
            page_app = ctx_app.new_page()
            app_errs = []
            page_app.on("pageerror", lambda e: app_errs.append(str(e)))
            page_app.goto(base + "/spotlight/?inapp=1", wait_until="load")
            page_app.wait_for_selector("body[data-ready='1']", timeout=8000)
            wait_overlay(page_app, True)
            page_app.wait_for_timeout(300)
            sa = state_of(page_app)
            shot(page_app, "spotlight-inapp")
            page_app.keyboard.press("Alt+d")
            page_app.wait_for_timeout(280)
            after_alt = state_of(page_app)
            page_app.keyboard.press("Escape")
            wait_overlay(page_app, False)
            after_esc = state_of(page_app)
            check("应用内模式：窗口一出现就是聚焦面板，页面不抢 Alt+D，Esc 收起面板",
                  sa["app"] == "1" and sa["open"] and sa["focus"] == "q"
                  and after_alt["open"] and (not after_esc["open"]) and not app_errs,
                  "app=%s open=%s altOpen=%s escOpen=%s errs=%r"
                  % (sa["app"], sa["open"], after_alt["open"], after_esc["open"], app_errs[:2]))

            check("应用内模式同样只有面板：无壁纸/遮罩，铺满窗口",
                  sa["frames"] == 0
                  and sa["box"] == {"x": 0, "y": 0, "w": sa["vw"], "h": sa["vh"]}
                  and sa["radius"] == 0 and sa["shadow"] == "none",
                  "frames=%d box=%r vw/vh=%r/%r radius=%s shadow=%r"
                  % (sa["frames"], sa["box"], sa["vw"], sa["vh"], sa["radius"], sa["shadow"]))
            ctx_app.close()

            # ------------------------------ 假桥：× 关闭 / 长按拖拽 / 管理 / 聚焦
            ctx_b = browser.new_context(viewport={"width": 1280, "height": 800})
            ctx_b.add_init_script(
                "window.__calls = [];"
                "window.pywebview = {api: {"
                "  drag_window: function(){ window.__calls.push('drag'); return true; },"
                "  open_manager: function(){ window.__calls.push('manage'); return true; },"
                "  hide_window: function(){ window.__calls.push('hide'); }"
                "}};")
            pb = ctx_b.new_page()
            berrs = []
            pb.on("pageerror", lambda e: berrs.append(str(e)))
            pb.goto(base + "/spotlight/?inapp=1", wait_until="load")
            pb.wait_for_selector("body[data-ready='1']", timeout=8000)
            wait_overlay(pb, True)
            pb.wait_for_timeout(280)

            # 桌面桥存在 + 页面干净打开
            started = pb.evaluate("() => ({open: document.body.classList.contains('is-open'),"
                                  " focus: document.activeElement.id})")

            # ① 点 × → 调用 hide_window 并且面板关闭
            pb.click("#closeBtn")
            pb.wait_for_timeout(200)
            after_close = pb.evaluate("() => ({calls: window.__calls.slice(),"
                                      " open: document.body.classList.contains('is-open')})")

            # ② 重新呼出：直接打字（不需要先点输入框）
            pb.evaluate("() => window.__spotlight.open()")
            wait_overlay(pb, True)
            pb.wait_for_timeout(220)
            pb.keyboard.type("f")
            pb.wait_for_timeout(160)
            typed = pb.evaluate("() => ({value: document.querySelector('#q').value,"
                                " focus: document.activeElement.id})")

            # ③ 长按面板空白处 → 调用 drag_window；按下后立即移动也应触发；点按钮不触发
            pb.evaluate("() => { window.__calls = []; }")
            pb.mouse.move(8, 6)
            pb.mouse.down()
            pb.wait_for_timeout(320)
            pb.mouse.up()
            drag_calls = pb.evaluate("() => window.__calls.slice()")
            pb.evaluate("() => { window.__calls = []; }")
            pb.mouse.move(8, 6)
            pb.mouse.down()
            pb.mouse.move(22, 12, steps=2)  # 未到 220ms 先移动，也必须开始拖动
            pb.wait_for_timeout(80)
            pb.mouse.up()
            immediate_drag_calls = pb.evaluate("() => window.__calls.slice()")
            pb.click("#closeBtn")  # 让面板先关上，避免按钮被拖动遮住
            pb.wait_for_timeout(150)
            pb.evaluate("() => { window.__calls = []; }")
            pb.evaluate("() => window.__spotlight.open()")
            wait_overlay(pb, True)
            pb.wait_for_timeout(200)
            pb.click("#closeBtn")
            pb.wait_for_timeout(150)
            close_on_button = pb.evaluate("() => window.__calls.slice()")

            # ④ 管理入口：演示数据下只提示，不进管理模式、不开新窗口
            pb.evaluate("() => { window.__calls = []; }")
            pb.evaluate("() => window.__spotlight.open()")
            wait_overlay(pb, True)
            pb.wait_for_timeout(200)
            pb.click("#manageBtn")
            pb.wait_for_timeout(150)
            manage_state = pb.evaluate("""() => ({
                calls: window.__calls.slice(),
                manage: document.body.classList.contains('is-manage'),
                toast: document.querySelector('#toast').textContent})""")

            # ⑤ 窗口重新获得焦点 → 光标回到搜索框
            pb.evaluate("() => document.querySelector('#q').blur()")
            pb.evaluate("() => window.dispatchEvent(new Event('focus'))")
            pb.wait_for_timeout(120)
            refocus = pb.evaluate("() => document.activeElement.id")

            check("点右上角 × 会关闭（应用内调用 hide_window）",
                  after_close["calls"] == ["hide"] and not after_close["open"],
                  "calls=%r open=%s" % (after_close["calls"], after_close["open"]))

            check("呼出后不用点搜索框，直接打字就进输入框",
                  started["focus"] == "q" and typed["value"] == "f" and typed["focus"] == "q",
                  "started=%r typed=%r" % (started, typed))

            check("长按面板空白处会触发窗口拖拽，点按钮不会",
                  drag_calls == ["drag"] and "hide" in close_on_button and "drag" not in close_on_button,
                  "drag=%r button=%r" % (drag_calls, close_on_button))
            check("按下后立即移动同样触发窗口拖拽",
                  immediate_drag_calls == ["drag"], "calls=%r" % (immediate_drag_calls,))

            # ③b 长按条目行 → 同样触发拖拽，且松手不打开条目；快速点击 → 正常打开
            pb.evaluate("() => window.__spotlight.open()")
            wait_overlay(pb, True)
            pb.wait_for_timeout(200)
            pb.evaluate("() => { window.__calls = []; }")
            rowbox = pb.locator("#list .row").first.bounding_box()
            pb.mouse.move(rowbox["x"] + rowbox["width"] / 2,
                          rowbox["y"] + rowbox["height"] / 2)
            pb.mouse.down()
            pb.wait_for_timeout(340)
            pb.mouse.up()
            pb.wait_for_timeout(120)
            row_drag = pb.evaluate("""() => ({
                calls: window.__calls.slice(),
                toast: document.querySelector('#toast').classList.contains('is-show'),
                toastText: document.querySelector('#toast').textContent})""")
            pb.evaluate("() => { window.__calls = []; }")
            pb.mouse.move(rowbox["x"] + rowbox["width"] / 2,
                          rowbox["y"] + rowbox["height"] / 2)
            pb.mouse.down()
            pb.mouse.move(rowbox["x"] + rowbox["width"] / 2 + 14,
                          rowbox["y"] + rowbox["height"] / 2 + 8,
                          steps=2)
            pb.wait_for_timeout(80)
            pb.mouse.up()
            pb.wait_for_timeout(80)
            row_immediate = pb.evaluate("""() => ({
                calls: window.__calls.slice(),
                toast: document.querySelector('#toast').classList.contains('is-show'),
                toastText: document.querySelector('#toast').textContent})""")
            pb.evaluate("() => { window.__calls = []; }")
            pb.locator("#list .row").first.click()
            pb.wait_for_timeout(150)
            row_click = pb.evaluate("""() => ({
                calls: window.__calls.slice(),
                toast: document.querySelector('#toast').classList.contains('is-show'),
                toastText: document.querySelector('#toast').textContent})""")
            check("长按条目行也能拖动窗口，且松手不会误打开",
                  row_drag["calls"] == ["drag"]
                  and not (row_drag["toast"] and row_drag["toastText"].startswith("已打开 ·")),
                  "calls=%r toast=%s text=%r" % (row_drag["calls"], row_drag["toast"], row_drag["toastText"]))
            check("按住条目行立即移动也能拖动，松手不误打开",
                  row_immediate["calls"] == ["drag"]
                  and not (row_immediate["toast"] and row_immediate["toastText"].startswith("已打开 ·")),
                  "calls=%r toast=%s text=%r" % (row_immediate["calls"], row_immediate["toast"], row_immediate["toastText"]))
            check("快速点击条目仍然正常打开",
                  row_click["calls"] == [] and row_click["toast"]
                  and row_click["toastText"].startswith("已打开 ·"),
                  "calls=%r toast=%s text=%r" % (row_click["calls"], row_click["toast"], row_click["toastText"]))

            check("演示数据下点「管理」只提示、不进管理模式、不开新窗口",
                  manage_state["calls"] == [] and not manage_state["manage"]
                  and "本机应用" in manage_state["toast"],
                  "state=%r" % (manage_state,))

            check("窗口重新获得焦点后光标回到搜索框", refocus == "q", "focus=%s" % refocus)

            shot(pb, "spotlight-bridge")
            ctx_b.close()

            # ------------------------------------------------ 服务端路由
            route_proc, tmp, hbase = start_handler_server()
            try:
                st, ctype, body = http_get(hbase + "/spotlight")
                check("服务端 /spotlight 返回聚焦页",
                      st == 200 and "text/html" in ctype
                      and b"spotlight.css" in body and "聚焦".encode("utf-8") in body,
                      "status=%d ctype=%s" % (st, ctype))
                st2, _, _ = http_get(hbase + "/spotlight/")
                check("/spotlight/ 与 /spotlight 等价", st2 == 200, "status=%d" % st2)

                st2b, _, body2b = http_get(hbase + "/spotlight?inapp=1")
                check("主窗口地址 /spotlight?inapp=1 正常返回（含品牌 logo 与图标位）",
                      st2b == 200 and "field-mark".encode("utf-8") in body2b
                      and b"brand-mark.png" in body2b,
                      "status=%d" % st2b)
                # 302 补斜杠不能把查询串丢掉（主窗口靠 ?inapp=1 进入应用内模式）
                class _NoRedirect(urllib.request.HTTPRedirectHandler):
                    def redirect_request(self, *a, **k):
                        return None
                try:
                    urllib.request.build_opener(_NoRedirect).open(hbase + "/spotlight?inapp=1",
                                                                  timeout=5)
                    redir = (0, "")
                except urllib.error.HTTPError as e:
                    redir = (e.code, e.headers.get("Location", ""))
                check("302 补斜杠保留查询串（?inapp=1 不丢失）",
                      redir[0] == 302 and redir[1] == "/spotlight/?inapp=1",
                      "code=%s location=%r" % redir)
                st3, ctype3, css = http_get(hbase + "/spotlight/spotlight.css")
                check("静态资源 MIME 正确（css + charset）",
                      st3 == 200 and "text/css" in ctype3 and b"--accent" in css,
                      "status=%d ctype=%s" % (st3, ctype3))
                st4, _, _ = http_get(hbase + "/spotlight/missing.js")
                check("不存在的新界面资源返回 404", st4 == 404, "status=%d" % st4)
                st5, _, body5 = http_get(hbase + "/spotlight/../server.py")
                check("目录穿越被拦截（不泄露 server.py）",
                      st5 == 404 and b"ThreadingHTTPServer" not in body5, "status=%d" % st5)

                ctx2 = browser.new_context(viewport={"width": 1280, "height": 800})
                page2 = ctx2.new_page()
                page2.goto(hbase + "/spotlight", wait_until="load")
                page2.wait_for_selector("body[data-ready='1']", timeout=8000)
                key(page2, "Alt+d")
                wait_overlay(page2, True)
                page2.wait_for_timeout(260)
                s2 = page2.evaluate("""() => ({
                    source: document.body.dataset.source,
                    status: document.querySelector('#status').textContent,
                    names: [...document.querySelectorAll('#list .row .row-name')].map(e => e.textContent),
                    tabs: [...document.querySelectorAll('#tabs .tab')].map(t => t.dataset.cat)})""")
                shot(page2, "spotlight-server-data")
                check("接真实后端：读 /api/items 与 /api/cats，状态显示「本机」",
                      s2["source"] == "server" and "本机" in s2["status"]
                      and s2["names"] == ["真实条目"] and s2["tabs"] == ["all", "default"],
                      "source=%s status=%r names=%r" % (s2["source"], s2["status"], s2["names"]))

                # ------------------------------------------ 浮层内管理模式
                merrs = []
                page2.on("pageerror", lambda e: merrs.append(str(e)))

                def api_get(pth):
                    st_, _, body_ = http_get(hbase + pth)
                    return json.loads(body_.decode("utf-8")) if st_ == 200 else None

                # 进入管理模式：行尾 ⋯、添加行、Tab ＋ 都出现
                page2.click("#manageBtn")
                page2.wait_for_timeout(260)
                m0 = page2.evaluate("""() => ({
                    manage: document.body.classList.contains('is-manage'),
                    acts: document.querySelectorAll('#list .row-act').length,
                    addRow: !!document.querySelector('#addRow'),
                    tabAdd: document.querySelectorAll('#tabs .tab-add').length,
                    btnLabel: document.querySelector('#manageBtn span').textContent,
                    enterHint: document.querySelector('#enterHint').textContent,
                    escHint: document.querySelector('#escHint').textContent})""")
                check("管理模式：行尾 ⋯、添加收藏行、Tab ＋ 就位，按钮变「完成」",
                      m0["manage"] and m0["acts"] == 1 and m0["addRow"]
                      and m0["tabAdd"] == 1 and m0["btnLabel"] == "完成"
                      and m0["enterHint"] == "操作" and m0["escHint"] == "完成",
                      "state=%r" % (m0,))

                # 行菜单：4 项操作
                page2.click("#list .row-act")
                page2.wait_for_timeout(150)
                menu_labels = page2.eval_on_selector_all(
                    ".menu .menu-item", "els => els.map(e => e.textContent)")
                check("行操作菜单：打开所在位置/重命名/移到分类/删除",
                      menu_labels == ["打开所在位置", "重命名", "移到分类 ›", "删除"],
                      "items=%r" % (menu_labels,))

                # 重命名（键盘：菜单首项已聚焦，↓ 到「重命名」，Enter 打开行内输入框）
                page2.keyboard.press("ArrowDown")
                page2.keyboard.press("Enter")
                page2.wait_for_selector(".rename-in", timeout=3000)
                page2.fill(".rename-in", "重命名条目")
                page2.keyboard.press("Enter")
                page2.wait_for_timeout(500)
                names_after = [i["name"] for i in api_get("/api/items")]
                check("行内重命名落盘", names_after == ["重命名条目"],
                      "names=%r" % (names_after,))

                # Tab ＋ 新建分类
                page2.click("#tabs .tab-add")
                page2.wait_for_selector("#tabs .tab-input", timeout=3000)
                page2.keyboard.type("工作")
                page2.keyboard.press("Enter")
                page2.wait_for_timeout(500)
                cats_now = api_get("/api/cats")
                work = [c for c in cats_now if c["name"] == "工作"]
                check("Tab ＋ 新建分类落盘并切到该分类",
                      len(work) == 1 and page2.evaluate(
                          "() => document.querySelector('#tabs .tab[aria-selected=\"true\"]').dataset.cat")
                      == work[0]["id"],
                      "cats=%r" % ([(c["id"], c["name"]) for c in cats_now],))

                # 移到分类（菜单二级）：先回默认分类找到条目，移动后再进入目标分类
                page2.click('#tabs .tab[data-cat="default"]')
                page2.click("#list .row-act")
                page2.wait_for_timeout(150)
                page2.click('.menu .menu-item:has-text("移到分类")')
                page2.wait_for_timeout(150)
                sub_labels = page2.eval_on_selector_all(
                    ".menu .menu-item", "els => els.map(e => e.textContent)")
                page2.click('.menu .menu-item:has-text("工作")')
                page2.wait_for_timeout(500)
                item_now = api_get("/api/items")[0]
                check("移到分类：菜单列出分类并落盘",
                      sub_labels == ["工作"] and item_now["cat"] == work[0]["id"],
                      "sub=%r cat=%s" % (sub_labels, item_now["cat"]))
                page2.click('#tabs .tab[data-cat="%s"]' % work[0]["id"])

                # 右键分类 Tab：重命名分类
                page2.click('#tabs .tab[data-cat="%s"]' % work[0]["id"], button="right")
                page2.wait_for_timeout(150)
                cat_menu = page2.eval_on_selector_all(
                    ".menu .menu-item", "els => els.map(e => e.textContent)")
                page2.click('.menu .menu-item:has-text("重命名分类")')
                page2.wait_for_selector("#tabs .tab-input", timeout=3000)
                page2.keyboard.press("Control+a")
                page2.keyboard.type("工作区")
                page2.keyboard.press("Enter")
                page2.wait_for_timeout(500)
                cats_now = api_get("/api/cats")
                check("右键分类 Tab 重命名落盘",
                      cat_menu == ["重命名分类", "删除分类"]
                      and [c["name"] for c in cats_now if c["id"] == work[0]["id"]] == ["工作区"],
                      "menu=%r cats=%r" % (cat_menu, cats_now))
                leftover_inputs = page2.locator("#tabs .tab-input, #list .rename-in").count()
                check("分类与条目内联编辑后，旧输入框全部回收",
                      leftover_inputs == 0, "leftover=%d" % leftover_inputs)

                shot(page2, "spotlight-manage")

                # 删除（两段确认）
                page2.click("#list .row-act")
                page2.wait_for_timeout(150)
                page2.click('.menu .menu-item:has-text("删除")')
                page2.wait_for_timeout(120)
                armed = page2.eval_on_selector_all(
                    ".menu .menu-item", "els => els.map(e => e.textContent)")
                page2.click('.menu .menu-item:has-text("确认删除")')
                page2.wait_for_timeout(500)
                items_now = api_get("/api/items")
                check("删除需两段确认，确认后落盘",
                      "确认删除？" in armed and items_now == [],
                      "armed=%r items=%r" % (armed, items_now))

                # 添加收藏（内联表单）
                page2.click("#addRow")
                page2.wait_for_selector("#addForm", timeout=3000)
                page2.fill("#afName", "新增程序")
                page2.fill("#afPath", r"C:\Windows\System32\cmd.exe")
                page2.click("#afOk")
                page2.wait_for_timeout(500)
                items_now = api_get("/api/items")
                added = [i for i in items_now if i["name"] == "新增程序"]
                check("添加收藏：内联表单提交落盘（自动识别类型/归属当前分类）",
                      len(added) == 1 and added[0]["kind"] == "app"
                      and added[0]["cat"] == work[0]["id"],
                      "items=%r" % (items_now,))

                # 右键分类 → 删除分类（两段确认；分类下条目回落默认分类）
                page2.click('#tabs .tab[data-cat="%s"]' % work[0]["id"], button="right")
                page2.wait_for_timeout(150)
                page2.click('.menu .menu-item:has-text("删除分类")')
                page2.wait_for_timeout(120)
                page2.click('.menu .menu-item:has-text("确认删除分类")')
                page2.wait_for_timeout(500)
                cats_now = api_get("/api/cats")
                items_now = api_get("/api/items")
                check("删除分类：两段确认，分类移除、条目回落默认分类",
                      [c["id"] for c in cats_now] == ["default"]
                      and items_now[0]["cat"] == "default",
                      "cats=%r items=%r" % (cats_now, items_now))

                # Esc 退出管理模式
                page2.keyboard.press("Escape")
                page2.wait_for_timeout(260)
                m9 = page2.evaluate("""() => ({
                    manage: document.body.classList.contains('is-manage'),
                    acts: document.querySelectorAll('#list .row-act').length,
                    addRow: !!document.querySelector('#addRow'),
                    btnLabel: document.querySelector('#manageBtn span').textContent,
                    enterHint: document.querySelector('#enterHint').textContent,
                    escHint: document.querySelector('#escHint').textContent})""")
                check("Esc 退出管理模式，界面恢复纯浏览",
                      (not m9["manage"]) and m9["acts"] == 0 and not m9["addRow"]
                      and m9["btnLabel"] == "管理"
                      and m9["enterHint"] == "打开" and m9["escHint"] == "关闭",
                      "state=%r" % (m9,))

                check("管理模式全程无未捕获 JS 异常", not merrs, "errors=%r" % (merrs[:3],))
                ctx2.close()
            finally:
                route_proc.terminate()
                try:
                    route_proc.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    route_proc.kill()
                shutil.rmtree(tmp, ignore_errors=True)

            # ------------------------------------------------ file:// 直开
            ctxf = browser.new_context(viewport={"width": 1280, "height": 800})
            pagef = ctxf.new_page()
            errs = []
            pagef.on("pageerror", lambda e: errs.append(str(e)))
            pagef.goto((ROOT / "spotlight" / "index.html").as_uri(), wait_until="load")
            pagef.wait_for_selector("body[data-ready='1']", timeout=8000)
            key(pagef, "Alt+d")
            wait_overlay(pagef, True)
            pagef.wait_for_timeout(240)
            f = state_of(pagef)
            shot(pagef, "spotlight-file-mode")
            check("file:// 双击直开：演示数据可用、呼出即聚焦",
                  f["source"] == "mock" and len(f["rows"]) == 10 and len(f["tabs"]) == 5
                  and f["focus"] == "q" and not errs,
                  "source=%s rows=%d tabs=%d" % (f["source"], len(f["rows"]), len(f["tabs"])))
            ctxf.close()

            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            proc.kill()

    check("无未捕获 JS 异常", not js_errors, "errors=%r" % (js_errors[:3],))

    passed = sum(1 for r in RESULTS if r["ok"])
    print()
    print("截图：%s" % ", ".join([idle_shot, light_shot, dark_shot, filtered_shot, rm_shot]))
    print("%d/%d passed" % (passed, len(RESULTS)))
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(run())
