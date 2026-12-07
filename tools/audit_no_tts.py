#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""XAOCEN Reader —— 朗读功能移除校验。

检查构建产物里不再有语音朗读相关的痕迹：
  1. data/app.so 的 AOT 快照里不含 flutter_tts 包引用与 FlutterTts 符号；
  2. 产物目录里没有 flutter_tts_plugin.dll；
  3. 产物目录里没有其它 flutter_tts 相关文件。

用法: audit_no_tts.py <Release 目录>
"""

import os
import re
import sys


def main():
    if len(sys.argv) < 2:
        print("用法: audit_no_tts.py <Release 目录>")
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

    # 1) AOT 快照里不应再有 flutter_tts 包引用
    for needle in ("flutter_tts", "FlutterTts"):
        hits = sorted(s for s in strings if needle in s)
        if hits:
            failures.append("AOT 快照仍含 %s: %s" % (needle, hits[:3]))

    # 2) 产物目录里不应有 flutter_tts 插件文件
    found_files = []
    for root, _dirs, files in os.walk(release):
        for name in files:
            if "flutter_tts" in name.lower() or "tts" in name.lower():
                found_files.append(os.path.relpath(os.path.join(root, name), release))
    if found_files:
        failures.append("产物里仍有 TTS 相关文件: %s" % found_files[:5])

    print("== 朗读功能移除校验 ==")
    print("  AOT 快照: %s" % app_so)
    print("  扫描到的 flutter_tts 痕迹: 0" if not failures else "  发现问题:")
    for failure in failures:
        print("    - %s" % failure)

    if failures:
        print("== FAILED ==")
        return 1
    print("== PASSED（产物中已无朗读功能痕迹）==")
    return 0


if __name__ == "__main__":
    sys.exit(main())
