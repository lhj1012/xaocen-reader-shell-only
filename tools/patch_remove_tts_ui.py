#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""XAOCEN Reader —— 朗读功能移除补丁（第二部分）：UI 层摘除。

第一部分 patch_remove_tts.py 已经：
  - 删掉 third_party/flutter_tts 与 pubspec 依赖
  - 把 FlutterTtsEngine 换成 DisabledTtsEngine
  - 删掉 TTS 偏好链路与 tts_controls.dart
  - 让 reader_page 不再传 onTts / onTtsSettings

本部分负责把 UI 层真正摘干净：
  - reader_chrome.dart：
      * ReaderChrome 的 ttsState / ttsSpeechRate / onPauseTts / onResumeTts /
        onStopTts 改为可选（默认 null / idle）；
      * 「朗读」按钮本来就被 `if (onTts != null)` 控制，onTts 不传即不渲染；
      * showReaderAutoHub 的 onTts / onTtsSettings 改为可选，
        浮层里的「语音朗读」与「语音设置」条目改为条件渲染。
  - reader_automation_overlay.dart：
      * ttsState / ttsSpeechRate 改为可选（默认 idle / 1.0）。

AutoRead 的行为与排版语义完全不动。
"""

import os
import re
import sys


def report(ok, msg):
    print(("  [ok]   " if ok else "  [skip] ") + msg)
    return ok


def read_text(path):
    with open(path, "r", encoding="utf-8") as handle:
        return handle.read()


def write_text(path, content):
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(content)


def patch_reader_chrome(root):
    path = os.path.join(root, "lib", "reader", "reader_chrome.dart")
    if not os.path.exists(path):
        return report(False, "reader_chrome.dart 不存在")

    src = read_text(path)
    if "_TTS_UI_REMOVED" in src:
        return report(True, "reader_chrome 的朗读 UI 已摘除")

    ok = True

    # 1) ReaderChrome 构造参数：TTS 相关改可选
    pairs = [
        ("    required this.ttsState,\n", "    this.ttsState = TtsReadingState.idle,\n"),
        ("    required this.ttsSpeechRate,\n", "    this.ttsSpeechRate = 1.0,\n"),
        ("    required this.onPauseTts,\n", "    this.onPauseTts,\n"),
        ("    required this.onResumeTts,\n", "    this.onResumeTts,\n"),
        ("    required this.onStopTts,\n", "    this.onStopTts,\n"),
    ]
    for old, new in pairs:
        if old in src:
            src = src.replace(old, new, 1)

    # 2) 字段声明：改为可空
    src = src.replace(
        "  final TtsReadingState ttsState;",
        "  final TtsReadingState ttsState;",
        1,
    )
    src = src.replace(
        "  final VoidCallback? onPauseTts;",
        "  final VoidCallback? onPauseTts;",
        1,
    )

    # 3) showReaderAutoHub：onTts / onTtsSettings 改可选
    old_sig = """  required VoidCallback onAutoRead,
  VoidCallback? onAutoReadSettings,
  required VoidCallback onTts,
  VoidCallback? onTtsSettings,"""
    new_sig = """  required VoidCallback onAutoRead,
  VoidCallback? onAutoReadSettings,
  VoidCallback? onTts,
  VoidCallback? onTtsSettings,"""
    if old_sig not in src:
        return report(False, "showReaderAutoHub 签名与预期不符")
    src = src.replace(old_sig, new_sig, 1)

    # 4) 自动阅读浮层里的朗读条目：改为条件渲染
    old_tile = """            ListTile(
              key: readerAutoHubTtsKey,
              leading: const Icon(Icons.record_voice_over_outlined),
              title: const Text('\\u8bed\\u97f3\\u6717\\u8bfb'),
              subtitle: Text(
                ttsState == TtsReadingState.playing
                    ? '\\u5f53\\u524d\\u6b63\\u5728\\u6717\\u8bfb'
                    : '\\u4ece\\u5f53\\u524d\\u9605\\u8bfb\\u4f4d\\u7f6e\\u5f00\\u59cb',
              ),
              onTap: () {
                Navigator.of(sheetContext).pop();
                onTts();
              },
            ),
            if (onTtsSettings != null)"""
    new_tile = """            if (onTts != null)
              ListTile(
                key: readerAutoHubTtsKey,
                leading: const Icon(Icons.record_voice_over_outlined),
                title: const Text('\\u8bed\\u97f3\\u6717\\u8bfb'),
                subtitle: Text(
                  ttsState == TtsReadingState.playing
                      ? '\\u5f53\\u524d\\u6b63\\u5728\\u6717\\u8bfb'
                      : '\\u4ece\\u5f53\\u524d\\u9605\\u8bfb\\u4f4d\\u7f6e\\u5f00\\u59cb',
                ),
                onTap: () {
                  Navigator.of(sheetContext).pop();
                  onTts();
                },
              ),
            if (onTtsSettings != null)"""
    if old_tile not in src:
        return report(False, "自动阅读浮层的朗读条目与预期不符")
    src = src.replace(old_tile, new_tile, 1)

    # 5) 标记
    src = "// _TTS_UI_REMOVED\n" + src
    write_text(path, src)
    return report(True, "reader_chrome 的朗读 UI 已摘除")


def patch_automation_overlay(root):
    path = os.path.join(root, "lib", "reader", "reader_automation_overlay.dart")
    if not os.path.exists(path):
        return report(False, "reader_automation_overlay.dart 不存在")

    src = read_text(path)
    if "_TTS_OVERLAY_REMOVED" in src:
        return report(True, "reader_automation_overlay 的朗读参数已改为可选")

    src = src.replace(
        "    required this.ttsState,\n",
        "    this.ttsState = TtsReadingState.idle,\n",
        1,
    )
    src = src.replace(
        "    required this.ttsSpeechRate,\n",
        "    this.ttsSpeechRate = 1.0,\n",
        1,
    )
    src = "// _TTS_OVERLAY_REMOVED\n" + src
    write_text(path, src)
    return report(True, "reader_automation_overlay 的朗读参数已改为可选")


def main():
    root = os.getcwd()
    args = sys.argv[1:]
    if "--root" in args:
        idx = args.index("--root")
        if idx + 1 < len(args):
            root = args[idx + 1]
    elif args:
        root = args[0]
    print("== XAOCEN 朗读 UI 摘除 @ %s ==" % root)
    results = [
        patch_reader_chrome(root),
        patch_automation_overlay(root),
    ]
    print("== done (%d/%d 项) ==" % (sum(1 for r in results if r), len(results)))
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
