#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""server.py 名称/类型推导的单元测试（不启动窗口、不写数据文件）。

用法（项目根目录）：
    python tests/test_naming.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import server  # noqa: E402

CASES = [
    ("https://example.com/", "example.com"),
    ("https://example.com", "example.com"),
    ("https://example.com/docs/page?x=1", "example.com"),
    ("C:\\Windows\\System32\\notepad.exe", "notepad"),
    ("C:\\Windows", "Windows"),
    ("C:\\", "C:"),
    ("", ""),
    ("   ", ""),
]

KIND_CASES = [
    ("https://example.com/", "link"),
    ("C:\\Windows", "folder"),
    ("C:\\Windows\\System32\\notepad.exe", "app"),
]


def main():
    fails = []
    for path, want in CASES:
        got = server.default_item_name(path)
        if got != want:
            fails.append("default_item_name(%r) = %r, want %r" % (path, got, want))
    for path, want in KIND_CASES:
        got = server.detect_kind(path)
        if got != want:
            fails.append("detect_kind(%r) = %r, want %r" % (path, got, want))

    item = server.new_item("", "https://example.com/")
    if item["name"] != "example.com":
        fails.append("new_item fallback name = %r" % item["name"])
    item = server.new_item("  自定义  ", "C:\\Windows\\System32\\notepad.exe")
    if item["name"] != "自定义":
        fails.append("new_item explicit name = %r" % item["name"])
    item = server.new_item("", "C:\\Windows")
    if item["name"] != "Windows":
        fails.append("new_item folder name = %r" % item["name"])

    if fails:
        print("FAIL")
        for f in fails:
            print("  " + f)
        return 1
    print("PASS  %d name cases, %d kind cases, 3 new_item cases"
          % (len(CASES), len(KIND_CASES)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
