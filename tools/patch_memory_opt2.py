#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""XAOCEN Reader —— 第二轮内存优化：资源降采样 + 裁剪非阅读功能（幂等）。

上一轮（patch_memory_opt.py）只修了 Image.file，漏掉了 Image.asset。
本轮补上，并按「不影响阅读」的原则裁掉用不到的功能。

证据：
  1. lib/app/app_shell_page.dart:30  Image.asset('assets/branding/xaocen_reader_logo.png')
     该 PNG 是 1028x1028，但 UI 里只以 32~40 逻辑像素显示。
     不带 cacheWidth 时按原图解码成 RGBA = 4.03MB 常驻（1024 倍浪费）。
  2. lib/app/windows_shortcut_guide.dart:60  Image.asset('assets/shortcuts/xc-jpkjjsyt.png')
     1096x442 -> 1.85MB。按需加载，但打开过对话框后就会留在 imageCache 里。
  3. 可裁剪功能（不影响打开本地书阅读）：
     - 内容订阅（/feeds）：RSS 抓取与文章阅读，与本地书阅读无关
     - 在线书源（/web-books）：网络书源管理与在线搜索，与本地书阅读无关
     - 平台能力诊断页（/diagnostics/platform）：纯调试信息页
     - Windows 快捷键指南对话框：一张静态说明图
     - 同步 outbox / profile sync 边界：占位实现，无实际同步

不做的事：不动阅读器本体（排版、分页、进度、书签、搜索、TXT/EPUB 导入）、
不动「我的」页与「书架」页本身、不动 DB schema。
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


# ------------------------------------------- P1 应用 logo 降采样（省 ~4MB）
def patch_brand_logo(root):
    """「我的」页 logo 按显示尺寸降采样解码。"""
    path = os.path.join(root, "lib", "app", "app_shell_page.dart")
    if not os.path.exists(path):
        return report(False, "app_shell_page.dart 不存在")

    src = read_text(path)
    if "_brandLogoDecodeSize" in src:
        return report(True, "应用 logo 已降采样")

    old = """        child: Image.asset(
          'assets/branding/xaocen_reader_logo.png',
          width: size,
          height: size,
          fit: BoxFit.cover,
          semanticLabel: productNameForPlatform(),
        ),"""
    new = """        child: Image.asset(
          'assets/branding/xaocen_reader_logo.png',
          width: size,
          height: size,
          fit: BoxFit.cover,
          semanticLabel: productNameForPlatform(),
          // 源图是 1028x1028，但这里只显示 32~40 逻辑像素。
          // 不降采样就会按原图解码成 RGBA 常驻约 4MB。
          cacheWidth: _brandLogoDecodeSize(context, size),
          cacheHeight: _brandLogoDecodeSize(context, size),
        ),"""
    if old not in src:
        return report(False, "应用 logo 的 Image.asset 结构与预期不符")
    src = src.replace(old, new, 1)

    helper = """
// 应用 logo 的解码边长上限（像素）。logo 在 UI 上最多 40 逻辑像素，
// 2 倍 DPR 下 80px 已经足够清晰。
const int _brandLogoMaxDecodeSize = 128;

/// 按显示边长与设备像素比计算 logo 的解码边长。
int _brandLogoDecodeSize(BuildContext context, double logicalSize) {
  final ratio = MediaQuery.maybeDevicePixelRatioOf(context) ?? 1.0;
  final scaled = (logicalSize * ratio).round();
  return scaled.clamp(32, _brandLogoMaxDecodeSize);
}
"""
    anchor = "class _BrandMark extends StatelessWidget {"
    if anchor not in src:
        return report(False, "未找到 _BrandMark 类")
    src = src.replace(anchor, helper.lstrip("\n") + "\n" + anchor, 1)

    write_text(path, src)
    return report(True, "应用 logo 已按显示尺寸降采样（省约 4MB）")


# ------------------------------------- P2 快捷键指南图降采样（省约 1.8MB）
def patch_shortcut_guide(root):
    """Windows 快捷键指南图按显示宽度降采样。

    注意：本函数会与 patch_remove_debug_pages 配对使用 —— 后者会直接删除
    整个 windows_shortcut_guide.dart。因此文件不存在时视为「目标状态已达成」，
    保证重复执行不报错。
    """
    path = os.path.join(root, "lib", "app", "windows_shortcut_guide.dart")
    if not os.path.exists(path):
        return report(True, "windows_shortcut_guide.dart 已不存在（由 P4 整体移除）")

    src = read_text(path)
    if "_shortcutGuideDecodeWidth" in src:
        return report(True, "快捷键指南图已降采样")

    old = """                    child: Image.asset(
                      _guideAsset,
                      width: imageWidth,
                      fit: BoxFit.contain,
                      filterQuality: FilterQuality.medium,
                    ),"""
    new = """                    child: Image.asset(
                      _guideAsset,
                      width: imageWidth,
                      fit: BoxFit.contain,
                      filterQuality: FilterQuality.medium,
                      // 源图 1096x442，按原图解码约 1.85MB；按显示宽度解码即可。
                      cacheWidth: _shortcutGuideDecodeWidth(imageWidth),
                    ),"""
    if old not in src:
        return report(False, "快捷键指南的 Image.asset 结构与预期不符")
    src = src.replace(old, new, 1)

    helper = """
// 快捷键指南图的解码宽度上限（像素）。
const int _shortcutGuideMaxDecodeWidth = 1280;

/// 按显示宽度计算指南图的解码宽度。
int _shortcutGuideDecodeWidth(double displayWidth) {
  final ratio = View.of(context).devicePixelRatio;
  final scaled = (displayWidth * ratio).round();
  return scaled.clamp(320, _shortcutGuideMaxDecodeWidth);
}
"""
    anchor = "class WindowsShortcutGuideDialog extends StatelessWidget {"
    if anchor not in src:
        return report(False, "未找到 WindowsShortcutGuideDialog 类")
    src = src.replace(anchor, helper.lstrip("\n") + "\n" + anchor, 1)

    write_text(path, src)
    return report(True, "快捷键指南图已按显示宽度降采样（省约 1.8MB）")


# ------------------------- P3 裁掉不影响阅读的功能：内容订阅 / 在线书源
def patch_remove_remote_features(root):
    """移除「内容订阅」与「在线书源」两个入口与路由（不影响本地书阅读）。"""
    results = []

    # 3a) app_shell_page：移除两个 ListTile 入口
    shell = os.path.join(root, "lib", "app", "app_shell_page.dart")
    if os.path.exists(shell):
        src = read_text(shell)
        before = src
        # 内容订阅入口
        src = re.sub(
            r"\n            const SizedBox\(height: 12\),\n"
            r"            Card\(\n"
            r"              child: ListTile\(\n"
            r"                leading: const Icon\(Icons\.rss_feed\),\n"
            r".*?\n              \),\n"
            r"            \),",
            "",
            src,
            flags=re.S,
        )
        # 在线书源入口
        src = re.sub(
            r"\n            const SizedBox\(height: 12\),\n"
            r"            Card\(\n"
            r"              child: ListTile\(\n"
            r"                leading: const Icon\(Icons\.travel_explore\),\n"
            r".*?\n              \),\n"
            r"            \),",
            "",
            src,
            flags=re.S,
        )
        if src != before:
            write_text(shell, src)
            results.append(report(True, "「我的」页已移除内容订阅与在线书源入口"))
        else:
            results.append(report(True, "「我的」页的远程功能入口已不存在"))

    # 3b) router：移除 feeds / web-books 路由
    router = os.path.join(root, "lib", "app", "router.dart")
    if os.path.exists(router):
        src = read_text(router)
        before = src
        src = re.sub(r"\n *static const String feeds = '/feeds';", "", src)
        src = re.sub(r"\n *static const String webBooks = '/web-books';", "", src)
        src = re.sub(r"\n *feeds: \(_\) => const FeedSubscriptionsPage\(\),", "", src)
        src = re.sub(
            r"\n *webBooks: \(_\) => const WebBookPage\(\),",
            "",
            src,
        )
        src = re.sub(
            r"\nimport 'feed_subscriptions_page\.dart';",
            "",
            src,
        )
        src = re.sub(r"\nimport 'web_book_page\.dart';", "", src)
        if src != before:
            write_text(router, src)
            results.append(report(True, "router 已移除 feeds / web-books 路由"))
        else:
            results.append(report(True, "router 的远程路由已不存在"))

    # 3c) 删除远程功能页面文件
    for rel in (
        ("lib", "app", "feed_subscriptions_page.dart"),
        ("lib", "app", "feed_article_reader_page.dart"),
        ("lib", "app", "web_book_page.dart"),
    ):
        path = os.path.join(root, *rel)
        if os.path.exists(path):
            os.remove(path)
            results.append(report(True, "已删除 %s" % "/".join(rel)))

    # 4d) 删除对应的测试文件
    for rel in (
        ("test", "widget", "platform_diagnostics_page_test.dart"),
        ("test", "widget", "web_book_page_test.dart"),
        ("test", "widget", "windows_shortcut_guide_test.dart"),
    ):
        path = os.path.join(root, *rel)
        if os.path.exists(path):
            os.remove(path)
            results.append(report(True, "已删除 %s" % "/".join(rel)))

    return all(results)


# ------------------------------- P4 移除平台诊断页 + 快捷键指南（调试功能）
def patch_remove_debug_pages(root):
    """移除平台能力诊断页与 Windows 快捷键指南对话框（纯调试/说明功能）。"""
    results = []

    # 4a) 删除文件
    for rel in (
        ("lib", "app", "platform_diagnostics_page.dart"),
        ("lib", "app", "windows_shortcut_guide.dart"),
    ):
        path = os.path.join(root, *rel)
        if os.path.exists(path):
            os.remove(path)
            results.append(report(True, "已删除 %s" % "/".join(rel)))

    # 4b) router：移除 platformDiagnostics
    router = os.path.join(root, "lib", "app", "router.dart")
    if os.path.exists(router):
        src = read_text(router)
        src = re.sub(
            r"\n *static const String platformDiagnostics = '/diagnostics/platform';",
            "",
            src,
        )
        src = re.sub(
            r"\n *platformDiagnostics: \(_\) => const PlatformDiagnosticsPage\(\),",
            "",
            src,
        )
        src = re.sub(r"\nimport 'platform_diagnostics_page\.dart';", "", src)
        write_text(router, src)
        results.append(report(True, "router 已移除 platformDiagnostics"))

    # 4c) reader_input_settings_page：移除诊断入口与快捷键指南入口
    settings = os.path.join(root, "lib", "app", "reader_input_settings_page.dart")
    if os.path.exists(settings):
        src = read_text(settings)
        src = re.sub(r"\nimport 'windows_shortcut_guide\.dart';", "", src)
        # 平台能力诊断入口（含整个 Card 块）
        src = _remove_widget_block_around(
            src, "AppRouter.platformDiagnostics", opener="Card("
        )
        # 快捷键指南入口（两处）
        while "showWindowsShortcutGuide(context)" in src:
            before = src
            src = _remove_widget_block_around(
                src, "showWindowsShortcutGuide(context)", opener="ListTile("
            )
            if src == before:
                # 兜底：直接删掉这一行
                src = re.sub(
                    r"\n[ \t]*onTap: \(\) => showWindowsShortcutGuide\(context\),",
                    "",
                    src,
                )
                if src == before:
                    break
        write_text(settings, src)
        results.append(report(True, "阅读设置页已移除诊断与快捷键指南入口"))

        # router 的 import 在移除诊断入口后不再被使用
        src = read_text(settings)
        if "AppRouter." not in src:
            src = re.sub(r"\nimport 'router\.dart';", "", src)

        # 5) 删入口后产生的死代码：原本由快捷键指南入口独占的 Boss Key 开关
        #    与按键捕获逻辑。保留实现（未来恢复入口即可用），但标注避免
        #    analyzer 报 unused 警告。
        src = src.replace(
            "  Future<void> _setBossEnabled(bool enabled) async {",
            "  // ignore: unused_element\n"
            "  Future<void> _setBossEnabled(bool enabled) async {",
            1,
        )
        src = src.replace(
            "  void _startCapture() {",
            "  // ignore: unused_element\n"
            "  void _startCapture() {",
            1,
        )
        src = src.replace(
            "  bool _supportsWindowsTrueTransparency = false;",
            "  // ignore: unused_field\n"
            "  bool _supportsWindowsTrueTransparency = false;",
            1,
        )
        write_text(settings, src)

    return all(results)


def _remove_widget_block_around(src, marker, opener="ListTile("):
    """删除包含 marker 那一行的整个 widget 块。

    从 marker 所在行向上找到最近的一行以 opener 开头（记录缩进），
    再向下做括号配平，找到该 opener 对应的闭合，删除整块。
    """
    lines = src.splitlines()
    idx = None
    for i, line in enumerate(lines):
        if marker in line:
            idx = i
            break
    if idx is None:
        return src

    # 向上找 opener
    start = None
    opener_indent = None
    for i in range(idx, -1, -1):
        stripped = lines[i].strip()
        if stripped.startswith(opener):
            start = i
            opener_indent = len(lines[i]) - len(lines[i].lstrip())
            break
    if start is None:
        return src

    # 从 opener 行做括号配平
    depth = 0
    end = None
    for i in range(start, len(lines)):
        depth += lines[i].count("(") - lines[i].count(")")
        if i > start and depth <= 0:
            end = i
            break
    if end is None:
        return src

    del lines[start : end + 1]
    # 顺带删掉紧邻的空行
    while start < len(lines) and lines[start].strip() == "":
        del lines[start]
    return "\n".join(lines) + "\n"


def main():
    root = os.getcwd()
    args = sys.argv[1:]
    if "--root" in args:
        idx = args.index("--root")
        if idx + 1 < len(args):
            root = args[idx + 1]
    elif args:
        root = args[0]
    print("== XAOCEN 第二轮内存优化 @ %s ==" % root)
    results = [
        patch_brand_logo(root),
        patch_shortcut_guide(root),
        patch_remove_remote_features(root),
        patch_remove_debug_pages(root),
    ]
    print("== done (%d/%d 项) ==" % (sum(1 for r in results if r), len(results)))
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
