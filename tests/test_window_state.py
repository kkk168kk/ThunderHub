#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""窗口位置记忆校验的单元测试（纯函数，不启动窗口、不改数据文件）。

用法（项目根目录）：
    python tests/test_window_state.py

覆盖 t8：最小化哨兵坐标、屏幕外坐标、多屏负坐标、正常值、过小宽高、
居中回退，以及保存 / 恢复共用的 sanitize_win_rect / resolve_win_rect。
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import server  # noqa: E402

# 假的多屏布局：主屏 1920x1040，左侧副屏位于负坐标，右侧副屏位于正坐标
AREAS = [
    {"x": 0, "y": 0, "w": 1920, "h": 1040},
    {"x": -1920, "y": 0, "w": 1920, "h": 1040},
    {"x": 1920, "y": 0, "w": 1920, "h": 1040},
]


def check(cond, msg):
    if not cond:
        raise AssertionError(msg)


def test_sentinel():
    for sentinel in (-21333, -32000):
        cleaned = server.sanitize_win_rect(
            {"x": sentinel, "y": sentinel, "w": 1025, "h": 643}, AREAS)
        check("x" not in cleaned and "y" not in cleaned,
              "哨兵 %r 未从保存值中清除: %r" % (sentinel, cleaned))
        check(cleaned["w"] == 1025 and cleaned["h"] == 643,
              "尺寸不应被哨兵影响: %r" % (cleaned,))
    # 只污染一个轴也要整体丢弃
    cleaned = server.sanitize_win_rect(
        {"x": -21333, "y": 400, "w": 1025, "h": 643}, AREAS)
    check("x" not in cleaned and "y" not in cleaned, "单轴哨兵未清除: %r" % (cleaned,))


def test_offscreen_positive():
    for pos in ((50000, 50000), (100, 50000), (5000, 100)):
        cleaned = server.sanitize_win_rect(
            {"x": pos[0], "y": pos[1], "w": 1024, "h": 700}, AREAS)
        check("x" not in cleaned and "y" not in cleaned,
              "屏幕外坐标未丢弃 %r -> %r" % (pos, cleaned))
        check(not server.valid_win_rect(
            {"x": pos[0], "y": pos[1], "w": 1024, "h": 700}, AREAS),
            "valid_win_rect 应判定 %r 不可见" % (pos,))


def test_negative_on_secondary_kept():
    # 副屏在左侧时负坐标完全合法，必须保留（不能只判 >= 0）
    cleaned = server.sanitize_win_rect(
        {"x": -1800, "y": 120, "w": 1024, "h": 700}, AREAS)
    check(cleaned.get("x") == -1800 and cleaned.get("y") == 120,
          "副屏负坐标被误删: %r" % (cleaned,))
    check(server.valid_win_rect(
        {"x": -1800, "y": 120, "w": 1024, "h": 700}, AREAS), "副屏矩形应可见")
    # 超出所有屏幕的负坐标要丢弃
    cleaned = server.sanitize_win_rect(
        {"x": -4000, "y": 120, "w": 1024, "h": 700}, AREAS)
    check("x" not in cleaned, "远超出左屏的负坐标未丢弃: %r" % (cleaned,))


def test_removed_monitor_falls_back():
    """原先在副屏上的坐标，副屏被拔掉后必须回退到主屏内。"""
    primary_only = [AREAS[0]]
    state = {"x": 2500, "y": 200, "w": 1024, "h": 700}  # 原本在右侧副屏
    check(server.valid_win_rect(state, AREAS), "前提：该坐标在原多屏布局中应可见")
    cleaned = server.sanitize_win_rect(state, primary_only)
    check("x" not in cleaned and "y" not in cleaned,
          "拔掉副屏后仍保留了不可见坐标: %r" % (cleaned,))
    resolved = server.resolve_win_rect(state, primary_only)
    check(server.valid_win_rect(resolved, primary_only),
          "拔掉副屏后未回退到主屏可见位置: %r" % (resolved,))


def test_normal_kept_exactly():
    state = {"x": 304, "y": 304, "w": 1025, "h": 643}
    cleaned = server.sanitize_win_rect(state, AREAS)
    check(cleaned["x"] == 304 and cleaned["y"] == 304
          and cleaned["w"] == 1025 and cleaned["h"] == 643,
          "正常坐标应原样保留: %r" % (cleaned,))


def test_small_size_defaults():
    for state, want in (
        ({"x": 300, "y": 300, "w": 400, "h": 300}, (1040, 680)),
        ({"x": 300, "y": 300}, (1040, 680)),
        ({"x": 300, "y": 300, "w": 0, "h": 0}, (1040, 680)),
        ({"x": 300, "y": 300, "w": 760, "h": 480}, (760, 480)),
    ):
        cleaned = server.sanitize_win_rect(state, AREAS)
        check((cleaned["w"], cleaned["h"]) == want,
              "宽高兜底错误 %r -> %r (want %r)" % (state, cleaned, want))
    # 位置合法但宽高不足时，宽高应回默认而位置仍保留
    cleaned = server.sanitize_win_rect(
        {"x": 300, "y": 300, "w": 10, "h": 10}, AREAS)
    check((cleaned["w"], cleaned["h"]) == (1040, 680)
          and cleaned.get("x") == 300 and cleaned.get("y") == 300,
          "宽高兜底不应影响合法位置: %r" % (cleaned,))


def test_partial_visibility():
    # 约 90% 在主屏内：允许保留
    rect = {"x": -100, "y": 100, "w": 1024, "h": 700}
    check(server.valid_win_rect(rect, AREAS), "大部分可见的窗口应保留")
    check(server.sanitize_win_rect(dict(rect), AREAS).get("x") == -100,
          "部分越界但可见的坐标应保留")
    # 只露出一条缝（右屏末端之外）：判定不可见
    sliver = {"x": 3800, "y": 100, "w": 1024, "h": 700}
    check(not server.valid_win_rect(sliver, AREAS), "窄缝不应算可见")
    check("x" not in server.sanitize_win_rect(dict(sliver), AREAS),
          "窄缝坐标应被丢弃")


def test_center_and_resolve():
    # 主屏 1920x1040 居中 1024x700 -> (448, 170)
    centered = server.center_win_rect({"w": 1024, "h": 700}, AREAS)
    check(centered["x"] == 448 and centered["y"] == 170,
          "居中计算错误: %r" % (centered,))
    # 污染值恢复 -> 居中且屏内可见
    resolved = server.resolve_win_rect(
        {"x": -21333, "y": -21333, "w": 1025, "h": 643}, AREAS)
    check(server.valid_win_rect(resolved, AREAS), "恢复结果应可见: %r" % (resolved,))
    check((resolved["x"], resolved["y"]) == (447, 198),
          "污染值应居中到主屏: %r" % (resolved,))
    # 合法值原样恢复
    resolved = server.resolve_win_rect(
        {"x": -1800, "y": 120, "w": 1024, "h": 700}, AREAS)
    check((resolved["x"], resolved["y"]) == (-1800, 120),
          "合法副屏坐标不应被重置: %r" % (resolved,))
    # 宽高非法时既居中又不使用脏尺寸
    resolved = server.resolve_win_rect({"x": 50000, "y": 50000, "w": 10, "h": 10}, AREAS)
    check(server.valid_win_rect(resolved, AREAS), "兜底矩形应可见")
    check((resolved["w"], resolved["h"]) == (1040, 680),
          "兜底尺寸错误: %r" % (resolved,))


def test_saving_never_writes_sentinel():
    """模拟 _schedule_save：最小化事件不得覆盖上一次合法坐标，更不得写回哨兵。"""
    existing = {"x": 304, "y": 304, "w": 1025, "h": 643}
    for sentinel in (-21333, -32000):
        saved = server.merge_win_event(
            existing, {"x": sentinel, "y": sentinel}, AREAS)
        check(saved.get("x") == 304 and saved.get("y") == 304,
              "最小化哨兵覆盖了合法位置: %r" % (saved,))
        check(saved.get("x", 0) > server.WIN_MINIMIZED_SENTINEL
              and saved.get("y", 0) > server.WIN_MINIMIZED_SENTINEL,
              "保存值仍含哨兵: %r" % (saved,))
    # 屏幕外移动事件也忽略，保留旧位置
    saved = server.merge_win_event(existing, {"x": 50000, "y": 50000}, AREAS)
    check(saved.get("x") == 304 and saved.get("y") == 304,
          "屏幕外移动覆盖了合法位置: %r" % (saved,))
    # 正常移动事件照常更新
    saved = server.merge_win_event(existing, {"x": 600, "y": 500}, AREAS)
    check(saved.get("x") == 600 and saved.get("y") == 500, "正常移动未保存: %r" % (saved,))
    # 没有历史位置时，最小化事件也不能造出坐标
    saved = server.merge_win_event({}, {"x": -21333, "y": -21333}, AREAS)
    check("x" not in saved and "y" not in saved,
          "无历史位置时仍写入了哨兵: %r" % (saved,))
    # 旧数据里已有哨兵、本次只收到尺寸事件时也要清掉
    saved = server.merge_win_event(
        {"x": -32000, "y": -32000, "w": 1025, "h": 643},
        {"w": 1000, "h": 640}, AREAS)
    check("x" not in saved and "y" not in saved,
          "旧哨兵坐标未被清理: %r" % (saved,))
    check((saved["w"], saved["h"]) == (1000, 640),
          "尺寸事件未保存: %r" % (saved,))


def test_logical_area_conversion():
    """显示器工作区必须换算成与 pywebview 窗口坐标一致的逻辑像素。"""
    orig = server._dpi_scale
    try:
        server._dpi_scale = lambda: 1.5
        got = server._to_logical_area({"x": 3840, "y": 229, "w": 1620, "h": 2880})
        check(got == {"x": 2560, "y": 153, "w": 1080, "h": 1920},
              "150%% DPI 换算错误: %r" % (got,))
        server._dpi_scale = lambda: 2.0
        got = server._to_logical_area({"x": 0, "y": 0, "w": 3840, "h": 2160})
        check(got == {"x": 0, "y": 0, "w": 1920, "h": 1080},
              "200%% DPI 换算错误: %r" % (got,))
        server._dpi_scale = lambda: 1.0
        got = server._to_logical_area({"x": 0, "y": 0, "w": 2560, "h": 1400})
        check(got == {"x": 0, "y": 0, "w": 2560, "h": 1400},
              "100%% DPI 不应改变坐标: %r" % (got,))
    finally:
        server._dpi_scale = orig


def test_screen_areas_shape():
    areas = server.screen_work_areas()
    check(isinstance(areas, list) and areas, "工作区列表为空")
    for a in areas:
        check(set(("x", "y", "w", "h")).issubset(a), "工作区字段缺失: %r" % (a,))
        check(a["w"] > 0 and a["h"] > 0, "工作区尺寸非法: %r" % (a,))


TESTS = [
    test_sentinel,
    test_offscreen_positive,
    test_negative_on_secondary_kept,
    test_removed_monitor_falls_back,
    test_normal_kept_exactly,
    test_small_size_defaults,
    test_partial_visibility,
    test_center_and_resolve,
    test_saving_never_writes_sentinel,
    test_logical_area_conversion,
    test_screen_areas_shape,
]


def main():
    failed = 0
    for fn in TESTS:
        try:
            fn()
        except AssertionError as exc:
            failed += 1
            print("FAIL  %-36s %s" % (fn.__name__, exc))
        else:
            print("PASS  %s" % fn.__name__)
    print("\n%d/%d passed" % (len(TESTS) - failed, len(TESTS)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
