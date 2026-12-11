#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""XAOCEN Reader —— 裁剪功能校验。

检查构建产物里不再有已裁掉功能的痕迹：
  1. 朗读（TTS）：flutter_tts 包引用、FlutterTts 符号、插件 DLL
  2. 内容订阅（feed）：FeedSubscriptionsPage 等
  3. 在线书源（web book）：WebBookPage 等
  4. 平台诊断页 / 快捷键指南：PlatformDiagnosticsPage、WindowsShortcutGuideDialog 等

用法: audit_no_removed.py <Release 目录>
"""

import os
import re
import sys


# 每项：(标签, 需要在 AOT 快照里消失的字符串片段)
AOT_FORBIDDEN = [
    ("朗读 flutter_tts", "flutter_tts"),
    ("朗读 FlutterTts", "FlutterTts"),
    ("朗读 TtsPreferences", "TtsPreferences"),
    ("内容订阅 FeedSubscriptionsPage", "FeedSubscriptionsPage"),
    ("内容订阅 feed_subscriptions_page", "feed_subscriptions_page"),
    ("在线书源 WebBookPage", "WebBookPage"),
    ("在线书源 web_book_page", "web_book_page"),
    ("平台诊断 PlatformDiagnosticsPage", "PlatformDiagnosticsPage"),
    ("平台诊断 platform_diagnostics_page", "platform_diagnostics_page"),
    ("快捷键指南 WindowsShortcutGuide", "WindowsShortcutGuide"),
    ("快捷键指南 windows_shortcut_guide", "windows_shortcut_guide"),
]

# 产物里不允许出现的文件名片段
FILE_FORBIDDEN = ["flutter_tts", "tts"]


def main():
    if len(sys.argv) < 2:
        print("用法: audit_no_removed.py <Release 目录>")
        return 2
    release = sys.argv[1]

    app_so = os.path.join(release, "data", "app.so")
    if not os.path.exists(app_so):
        print("找不到 %s" % app_so)
        return 2

    with open(app_so, "rb") as handle:
        data = handle.read()

    strings = set()
    for match in re.finditer(rb"[\x20-\x7e]{4,}", data):
        strings.add(match.group().decode("ascii"))

    failures = []

    for label, needle in AOT_FORBIDDEN:
        hits = sorted(s for s in strings if needle in s)
        if hits:
            failures.append("AOT 快照仍含 %s: %s" % (label, hits[:3]))

    found_files = []
    for root, _dirs, files in os.walk(release):
        for name in files:
            lowered = name.lower()
            if any(fragment in lowered for fragment in FILE_FORBIDDEN):
                found_files.append(os.path.relpath(os.path.join(root, name), release))
    if found_files:
        failures.append("产物里仍有 TTS 相关文件: %s" % found_files[:5])

    print("== 已裁剪功能校验 ==")
    print("  AOT 快照: %s" % app_so)
    if failures:
        for failure in failures:
            print("    - %s" % failure)
        print("== FAILED ==")
        return 1
    print("  检查项 %d 项全部通过" % len(AOT_FORBIDDEN))
    print("== PASSED（产物中已无朗读/远程/调试功能痕迹）==")
    return 0


if __name__ == "__main__":
    sys.exit(main())
