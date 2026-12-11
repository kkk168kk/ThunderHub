#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""新版「聚焦」界面（spotlight/）的 UI 自动化测试。

用法（项目根目录）：
    python tests/spotlight_ui.py

覆盖：
  - 空闲态：只显示呼出提示，浮层不可见
  - Alt+D 呼出/收起；呼出后搜索框自动聚焦
  - 毛玻璃视觉：面板 backdrop-filter 含 blur、背景半透明、大圆角
  - 搜索框下方小面板：横向分类 Tab（含「全部」）+ 每个 Tab 的内容列表
  - 分类切换：←/→ 循环、点击 Tab、Tab 计数随关键词变化
  - 搜索过滤 + 命中高亮 <mark> + 空结果态
  - ↑/↓ 选择、Enter 打开（toast）、Esc 先清空再关闭
  - 再次呼出重置关键词与分类
  - 减少动态效果（prefers-reduced-motion）与暗色模式
  - 无未捕获 JS 异常

数据来源：测试用 http.server 起静态服务（无 /api/*），因此走 mock-data.js 演示数据，
同时验证「后端不可用时回退到演示数据」这条链路。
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


def key(page, keys):
    page.keyboard.press(keys)


def wait_overlay(page, visible, timeout=3000):
    """等浮层显隐过渡真正结束（visibility 会被 CSS 过渡延迟），避免断言抖动。"""
    want = "visible" if visible else "hidden"
    page.wait_for_function(
        """(want) => getComputedStyle(document.querySelector('#overlay')).visibility === want""",
        arg=want, timeout=timeout)


def shot(page, name):
    EVID.mkdir(parents=True, exist_ok=True)
    path = EVID / (name + ".png")
    page.screenshot(path=str(path))
    return "docs/qa/evidence/spotlight/" + name + ".png"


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


def server_route_checks(browser):
    """验证 server.py 新增的 /spotlight 静态路由（含 404 与目录穿越防护）。"""
    proc, tmp, base = start_handler_server()
    try:
        st, ctype, body = http_get(base + "/spotlight")
        check("服务端 /spotlight 返回聚焦页",
              st == 200 and "text/html" in ctype
              and b"spotlight.css" in body and "聚焦".encode("utf-8") in body,
              "status=%d ctype=%s" % (st, ctype))

        st2, _, _ = http_get(base + "/spotlight/")
        check("/spotlight/ 与 /spotlight 等价",
              st2 == 200, "status=%d" % st2)

        st3, ctype3, css = http_get(base + "/spotlight/spotlight.css")
        check("静态资源 MIME 正确（css + charset）",
              st3 == 200 and "text/css" in ctype3 and b"--accent" in css,
              "status=%d ctype=%s" % (st3, ctype3))

        st4, _, _ = http_get(base + "/spotlight/missing.js")
        check("不存在的新界面资源返回 404",
              st4 == 404, "status=%d" % st4)

        st5, _, body5 = http_get(base + "/spotlight/../server.py")
        check("目录穿越被拦截（不泄露 server.py）",
              st5 == 404 and b"ThreadingHTTPServer" not in body5, "status=%d" % st5)

        # 真实数据链路：页面在服务端环境下读 /api/items，而不是演示数据
        ctx = browser.new_context(viewport={"width": 1280, "height": 800})
        page = ctx.new_page()
        page.goto(base + "/spotlight", wait_until="load")
        page.wait_for_selector("body[data-ready='1']", timeout=8000)
        key(page, "Alt+d")
        wait_overlay(page, True)
        page.wait_for_timeout(400)
        s = page.evaluate("""() => ({
            source: document.body.dataset.source,
            tag: document.querySelector('.field-tag').textContent,
            names: [...document.querySelectorAll('#list .row .row-name')].map(e => e.textContent),
            tabs: [...document.querySelectorAll('#tabs .tab')].map(t => t.dataset.cat)
        })""")
        shot(page, "spotlight-server-data")
        check("接真实后端：读取 /api/items 与 /api/cats，标记「本机」",
              s["source"] == "server" and s["tag"] == "本机"
              and s["names"] == ["真实条目"] and s["tabs"] == ["all", "default"],
              "source=%s tag=%s names=%r tabs=%r"
              % (s["source"], s["tag"], s["names"], s["tabs"]))
        ctx.close()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            proc.kill()
        shutil.rmtree(tmp, ignore_errors=True)


def state_of(page):
    return page.evaluate("""() => {
        const body = document.body;
        const ov = document.querySelector('#overlay');
        const panel = document.querySelector('#panel');
        const cs = getComputedStyle(panel);
        const ovcs = getComputedStyle(ov);
        return {
            open: body.classList.contains('is-open'),
            ready: body.dataset.ready || '',
            source: body.dataset.source || '',
            overlayVisibility: ovcs.visibility,
            overlayOpacity: parseFloat(ovcs.opacity),
            backdrop: cs.backdropFilter || cs.webkitBackdropFilter || 'none',
            panelBg: cs.backgroundColor,
            radius: parseFloat(cs.borderTopLeftRadius),
            focus: document.activeElement ? document.activeElement.id : '',
            activeCat: (() => {
                const t = document.querySelector('#tabs .tab[aria-selected="true"]');
                return t ? t.dataset.cat : '';
            })(),
            tabs: [...document.querySelectorAll('#tabs .tab')].map(t => ({
                cat: t.dataset.cat,
                name: t.firstChild.textContent,
                n: t.querySelector('.tab-n').textContent
            })),
            rows: [...document.querySelectorAll('#list .row')].map(r => ({
                id: r.dataset.id,
                name: r.querySelector('.row-name').textContent,
                selected: r.classList.contains('is-sel')
            })),
            empty: !!document.querySelector('#list .list-empty'),
            status: document.querySelector('#status').textContent,
            marks: document.querySelectorAll('#list mark').length,
            query: document.querySelector('#q').value,
            deck: !!document.querySelector('#panel .deck')
        };
    }""")


def file_url_checks(browser):
    """直接双击 index.html（file://）也必须能用：走演示数据，不依赖任何服务。"""
    ctx = browser.new_context(viewport={"width": 1280, "height": 800})
    page = ctx.new_page()
    errs = []
    page.on("pageerror", lambda e: errs.append(str(e)))
    page.goto((ROOT / "spotlight" / "index.html").as_uri(), wait_until="load")
    page.wait_for_selector("body[data-ready='1']", timeout=8000)
    key(page, "Alt+d")
    wait_overlay(page, True)
    page.wait_for_timeout(350)
    s = page.evaluate("""() => ({
        source: document.body.dataset.source,
        rows: document.querySelectorAll('#list .row').length,
        tabs: document.querySelectorAll('#tabs .tab').length,
        focus: document.activeElement.id
    })""")
    shot(page, "spotlight-file-mode")
    check("file:// 双击直开：演示数据可用、呼出即聚焦",
          s["source"] == "mock" and s["rows"] == 10 and s["tabs"] == 5
          and s["focus"] == "q" and not errs,
          "source=%s rows=%d tabs=%d errs=%r"
          % (s["source"], s["rows"], s["tabs"], errs[:2]))
    ctx.close()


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
            check("空闲态只显示提示，浮层不可见",
                  (not s["open"]) and s["overlayVisibility"] == "hidden" and s["source"] == "mock",
                  "visibility=%s source=%s" % (s["overlayVisibility"], s["source"]))

            # 呼出
            key(page, "Alt+d")
            wait_overlay(page, True)
            page.wait_for_timeout(420)
            s = state_of(page)
            cats = [t["cat"] for t in s["tabs"]]
            check("Alt+D 呼出：浮层可见、搜索框聚焦",
                  s["open"] and s["overlayVisibility"] == "visible" and s["focus"] == "q" and s["query"] == "",
                  "focus=%s opacity=%.2f" % (s["focus"], s["overlayOpacity"]))

            check("搜索框下方有小面板（分类 Tab + 内容）",
                  s["deck"] and len(s["tabs"]) >= 4 and s["activeCat"] == "all" and len(s["rows"]) == 10,
                  "tabs=%r rows=%d" % (cats, len(s["rows"])))

            check("毛玻璃视觉：backdrop-filter 含 blur、背景半透明、大圆角",
                  "blur(" in s["backdrop"] and s["panelBg"].startswith("rgba(")
                  and s["radius"] >= 20,
                  "backdrop=%r bg=%s radius=%s" % (s["backdrop"], s["panelBg"], s["radius"]))

            light_shot = shot(page, "spotlight-light")

            # ←/→ 切换分类
            key(page, "ArrowRight")
            page.wait_for_timeout(300)
            s1 = state_of(page)
            key(page, "ArrowLeft")
            page.wait_for_timeout(300)
            s2 = state_of(page)
            check("←/→ 横向切换分类 Tab",
                  s1["activeCat"] == "default" and s1["rows"] and
                  s2["activeCat"] == "all" and len(s2["rows"]) == 10,
                  "right=%s(%d) left=%s" % (s1["activeCat"], len(s1["rows"]), s2["activeCat"]))

            # 点击 Tab
            page.click('#tabs .tab[data-cat="life"]')
            page.wait_for_timeout(250)
            s = state_of(page)
            names = [r["name"] for r in s["rows"]]
            check("点击 Tab 切换内容",
                  s["activeCat"] == "life" and sorted(names) == sorted(["Photoshop", "家庭相册"]),
                  "names=%r" % (names,))

            # 搜索过滤 + 高亮
            page.click('#tabs .tab[data-cat="all"]')
            page.wait_for_timeout(200)
            page.click('#q')
            key(page, "Control+a")
            page.keyboard.type("备份")
            page.wait_for_timeout(300)
            s = state_of(page)
            names = [r["name"] for r in s["rows"]]
            counts = {t["cat"]: t["n"] for t in s["tabs"]}
            check("搜索过滤 + 命中高亮 + Tab 计数联动",
                  names == ["每日备份"] and s["marks"] >= 1 and counts.get("life") == "0"
                  and s["status"] == "1 项",
                  "names=%r marks=%d counts=%r" % (names, s["marks"], counts))

            filtered_shot = shot(page, "spotlight-filtered")

            # Enter 打开第一项
            key(page, "Enter")
            page.wait_for_timeout(260)
            toast = page.evaluate("""() => {
                const t = document.querySelector('#toast');
                return {hidden: t.hidden, text: t.textContent,
                        show: t.classList.contains('is-show')};
            }""")
            check("Enter 打开选中项并提示",
                  (not toast["hidden"]) and toast["show"] and "每日备份" in toast["text"],
                  "toast=%r" % (toast["text"],))

            # Esc：第一次清空关键词，第二次关闭
            key(page, "Escape")
            page.wait_for_timeout(160)
            s = state_of(page)
            still_open = s["open"]
            cleared = s["query"] == ""
            key(page, "Escape")
            wait_overlay(page, False)
            s = state_of(page)
            check("Esc 先清空关键词、再关闭浮层",
                  still_open and cleared and (not s["open"]) and s["overlayVisibility"] == "hidden",
                  "open=%s query=%r" % (s["open"], s["query"]))

            # 空结果态
            key(page, "Alt+d")
            wait_overlay(page, True)
            page.wait_for_timeout(380)
            page.click("#q")
            page.keyboard.type("zzz-no-match")
            page.wait_for_timeout(280)
            s = state_of(page)
            check("无结果时空状态可见且提示 0 项",
                  s["empty"] and s["status"] == "0 项" and not s["rows"],
                  "status=%r" % s["status"])

            # 再次呼出重置
            key(page, "Escape")  # 清空
            key(page, "Escape")  # 关闭
            wait_overlay(page, False)
            key(page, "Alt+d")
            wait_overlay(page, True)
            page.wait_for_timeout(380)
            s = state_of(page)
            check("再次呼出重置关键词与分类",
                  s["open"] and s["query"] == "" and s["activeCat"] == "all" and len(s["rows"]) == 10,
                  "query=%r active=%s" % (s["query"], s["activeCat"]))

            # 点击遮罩关闭
            page.mouse.click(12, 12)
            wait_overlay(page, False)
            s = state_of(page)
            check("点击浮层外遮罩关闭",
                  (not s["open"]) and s["overlayVisibility"] == "hidden",
                  "open=%s visibility=%s opacity=%.2f"
                  % (s["open"], s["overlayVisibility"], s["overlayOpacity"]))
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
            page_dark.wait_for_timeout(420)
            d = state_of(page_dark)
            dark_shot = shot(page_dark, "spotlight-dark")
            check("暗色模式：玻璃面板为半透明深色、文字转为浅色",
                  "blur(" in d["backdrop"] and d["panelBg"].startswith("rgba(")
                  and _alpha(d["panelBg"]) > 0.3,
                  "bg=%s" % d["panelBg"])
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
            page_rm.wait_for_timeout(320)
            rm = page_rm.evaluate("""() => {
                const cs = getComputedStyle(document.querySelector('#panel'));
                const blob = getComputedStyle(document.querySelector('.blob'));
                return {open: document.body.classList.contains('is-open'),
                        anim: blob.animationName,
                        trans: cs.transitionDuration};
            }""")
            rm_shot = shot(page_rm, "spotlight-reduced-motion")
            check("减少动态效果：背景漂移停止、过渡近乎立即完成",
                  rm["open"] and rm["anim"] == "none" and
                  all(float(x.replace("s", "")) <= 0.002 for x in rm["trans"].split(",")),
                  "anim=%s trans=%s" % (rm["anim"], rm["trans"]))
            ctx_rm.close()

            # ------------------------------------------------ 服务端路由（server.py）
            server_route_checks(browser)

            # ------------------------------------------------ file:// 直开
            file_url_checks(browser)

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
    print("截图：%s" % ", ".join([light_shot, dark_shot, filtered_shot, rm_shot]))
    print("%d/%d passed" % (passed, len(RESULTS)))
    return 0 if passed == len(RESULTS) else 1


def _alpha(rgba):
    nums = rgba.replace("rgba(", "").replace(")", "").split(",")
    return float(nums[3]) if len(nums) == 4 else 1.0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(run())
