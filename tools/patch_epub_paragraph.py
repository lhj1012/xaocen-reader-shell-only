#!/usr/bin/env python3
"""修复 EPUB 正文规范化把「第一行末尾换行」丢掉、导致章节标题与正文粘连。

根因（lib/sources/epub/epub_parser.dart 的 _normalizeWithRanges）：
    if (left < right) {
      if (hasOutput && newline >= 0) include[newline] = true;  // hasOutput 此刻还是 false
      for (...) include[index] = true;
      hasOutput = true;                                        // 之后才置 true
    }
第一行判断时 hasOutput 仍为 false，所以第一个换行永远不被纳入，
"第一章 标题\\n正文" 被拼成 "第一章 标题正文"。

修法：先标出所有非空行，再按「非空行之间的换行」纳入，
首行与末行不再特殊对待，连续空行仍折叠成一个换行。
"""
import argparse
import os
import re
import sys


def read(p):
    with open(p, encoding='utf-8') as f:
        return f.read()


def write(p, s):
    with open(p, 'w', encoding='utf-8') as f:
        f.write(s)


def report(ok, msg):
    print(('  [ok]   ' if ok else '  [skip] ') + msg)
    return ok


OLD = '''    final include = List<bool>.filled(raw.length, false);
    var lineStart = 0;
    var hasOutput = false;
    while (lineStart <= raw.length) {
      final newline = raw.indexOf('\\n', lineStart);
      final lineEnd = newline < 0 ? raw.length : newline;
      var left = lineStart;
      var right = lineEnd;
      while (left < right && raw.codeUnitAt(left) <= 0x20) {
        left++;
      }
      while (right > left && raw.codeUnitAt(right - 1) <= 0x20) {
        right--;
      }
      if (left < right) {
        if (hasOutput && newline >= 0) {
          include[newline] = true;
        }
        for (var index = left; index < right; index++) {
          include[index] = true;
        }
        hasOutput = true;
      }
      if (newline < 0) break;
      lineStart = newline + 1;
    }
'''

NEW = '''    final include = List<bool>.filled(raw.length, false);
    // 先切出每一行的裁剪区间（去掉行首尾空白），并记录哪些行非空。
    final lineRanges = <({int left, int right, int newline})>[];
    var lineStart = 0;
    while (lineStart <= raw.length) {
      final newline = raw.indexOf('\\n', lineStart);
      final lineEnd = newline < 0 ? raw.length : newline;
      var left = lineStart;
      var right = lineEnd;
      while (left < right && raw.codeUnitAt(left) <= 0x20) {
        left++;
      }
      while (right > left && raw.codeUnitAt(right - 1) <= 0x20) {
        right--;
      }
      lineRanges.add((left: left, right: right, newline: newline));
      if (newline < 0) break;
      lineStart = newline + 1;
    }
    // 再按「两个非空行之间的换行」纳入。首行末尾的换行同样是段落边界，
    // 之前因为 hasOutput 判断时机错误被整体丢弃，造成标题与正文粘连。
    var previousNonEmpty = false;
    for (var i = 0; i < lineRanges.length; i++) {
      final line = lineRanges[i];
      if (line.left >= line.right) continue; // 空行：折叠掉，不产生额外换行
      if (previousNonEmpty && i > 0) {
        // 取上一非空行自己的换行位置，语义上等价于段落分隔
        for (var j = i - 1; j >= 0; j--) {
          final prev = lineRanges[j];
          if (prev.left < prev.right) {
            if (prev.newline >= 0) include[prev.newline] = true;
            break;
          }
        }
      }
      for (var index = line.left; index < line.right; index++) {
        include[index] = true;
      }
      previousNonEmpty = true;
    }
'''


def patch(root):
    p = os.path.join(root, 'lib/sources/epub/epub_parser.dart')
    if not os.path.exists(p):
        return report(False, f'{p} 不存在')
    src = read(p)
    if 'lineRanges' in src:
        return report(True, 'epub_parser.dart: 段落换行已修，跳过')
    if OLD not in src:
        return report(False, 'epub_parser.dart: 未匹配到 _normalizeWithRanges 片段')
    src = src.replace(OLD, NEW, 1)
    write(p, src)
    return report(True, 'epub_parser.dart: 保留非空行之间的换行（修标题与正文粘连）')


def main():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding='utf-8', errors='replace')
        except Exception:
            pass
    ap = argparse.ArgumentParser()
    ap.add_argument('--root', required=True)
    a = ap.parse_args()
    print(f'== XAOCEN epub paragraph patch @ {a.root} ==')
    patch(a.root)
    print('== done ==')


if __name__ == '__main__':
    sys.exit(main())
