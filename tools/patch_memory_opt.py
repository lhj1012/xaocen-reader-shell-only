#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""XAOCEN Reader —— 运行时内存优化补丁（幂等）。

目标：降低 Windows 运行时常驻内存（实测 ~100MB）。

依据（代码级证据）：
  1. lib/app/library_page.dart  BookCover 用 Image.file 加载封面，
     未设置 cacheWidth/cacheHeight —— Flutter 按图片原始分辨率解码，
     一张 1000x1500 的封面解码为 RGBA 约 5.7MB，几十本即上百 MB。
  2. Flutter 3.44.7 image_cache.dart:19  _kDefaultSizeBytes = 100 << 20
     —— 图片缓存默认上限 100MiB，且本工程从未设置过 maximumSizeBytes。
  3. lib/reader/reader_epub_image.dart  ReaderEpubImage 同样按原图解码，
     EPUB 插图是第二大股东。
  4. lib/reader/reader_page.dart:2292  打开书时立刻
     ReadableTextSource.fromText(document.text) —— 把整本书按 1600 字切段，
     每段一个独立 String，全书常驻（UTF-16 双倍字节）。
  5. lib/sources/epub/epub_parser.dart  _normalizeWithRanges 用
     List<int>.filled(raw.length + 1, 0) 建边界数组 —— 每字符 4 字节，
     10 万字章节即 400KB，导入期峰值翻倍。
  6. lib/app/bootstrap.dart  启动时未做任何 imageCache 限额。

本补丁只改内存相关行为，不触碰排版/定位/进度语义。
"""

import os
import sys

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))


def report(ok, msg):
    print(("  [ok]   " if ok else "  [skip] ") + msg)
    return ok


def read_text(path):
    with open(path, "r", encoding="utf-8") as handle:
        return handle.read()


def write_text(path, content):
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(content)


# ---------------------------------------------------------------- P1 封面降采样
def patch_book_cover(root):
    """书架封面按显示尺寸降采样解码，避免按原图分辨率驻留。"""
    path = os.path.join(root, "lib", "app", "library_page.dart")
    if not os.path.exists(path):
        return report(False, "library_page.dart 不存在")

    src = read_text(path)
    if "cacheWidth: _bookCoverDecodeWidth" in src:
        return report(True, "BookCover 已按显示尺寸降采样")

    old = """        child: Image.file(
          file,
          fit: BoxFit.cover,
          errorBuilder: (_, _, _) => BookCoverPlaceholder(title: title),
        ),"""
    new = """        child: Image.file(
          file,
          fit: BoxFit.cover,
          // 按显示尺寸降采样解码：原图分辨率解码成 RGBA 后，一张
          // 1000x1500 的封面约 5.7MB，几���本就会吃掉上百 MB。
          cacheWidth: _bookCoverDecodeWidth(context),
          cacheHeight: _bookCoverDecodeWidth(context),
          errorBuilder: (_, _, _) => BookCoverPlaceholder(title: title),
        ),"""

    if old not in src:
        return report(False, "BookCover 的 Image.file 结构与预期不符")

    src = src.replace(old, new, 1)

    helper = """
// 封面缩略图的解码边长（像素）。书脊封面在书架上只有 72 逻辑像素宽，
// 2 倍 DPR 下 144px 足够清晰；上限 256px 兼顾高分屏与内存。
const int _bookCoverMaxDecodeSize = 256;

/// 封面解码边长：按当前设备像素比放大到 [_bookCoverMaxDecodeSize] 为止。
int _bookCoverDecodeWidth(BuildContext context) {
  final ratio = MediaQuery.maybeDevicePixelRatioOf(context) ?? 1.0;
  final scaled = (72 * ratio).round();
  return scaled.clamp(72, _bookCoverMaxDecodeSize);
}
"""

    anchor = "class BookCover extends ConsumerWidget {"
    if anchor not in src:
        return report(False, "未找到 BookCover 类定义")
    src = src.replace(anchor, helper.lstrip("\n") + "\n" + anchor, 1)

    write_text(path, src)
    return report(True, "BookCover 已按显示尺寸降采样解码")


# ------------------------------------------------------- P2 EPUB 插图降采样
def patch_epub_image(root):
    """EPUB 插图按可用高度降采样解码。"""
    path = os.path.join(root, "lib", "reader", "reader_epub_image.dart")
    if not os.path.exists(path):
        return report(False, "reader_epub_image.dart 不存在")

    src = read_text(path)
    if "_epubImageDecodeHeight" in src:
        return report(True, "ReaderEpubImage 已按显示尺寸降采样")

    old = """    final child = Image.file(
      file,
      fit: BoxFit.contain,
      errorBuilder: (context, error, stackTrace) =>"""
    new = """    final child = Image.file(
      file,
      fit: BoxFit.contain,
      // 按显示高度降采样解码：EPUB 插图常常是 2000px 以上的原图，
      // 按原图解码会在阅读页常驻几十 MB。
      cacheHeight: _epubImageDecodeHeight(resolvedMaxHeight, context),
      errorBuilder: (context, error, stackTrace) =>"""

    if old not in src:
        return report(False, "ReaderEpubImage 的 Image.file 结构与预期不符")

    src = src.replace(old, new, 1)

    helper = """
// EPUB 插图解码高度上限（像素）。插图在阅读页最多占屏幕高度的 42%，
// 2 倍 DPR 下按该高度解码已经足够清晰。
const int _epubImageMaxDecodeHeight = 1600;

/// 按可用高度与设备像素比计算插图解码高度。
int _epubImageDecodeHeight(double maxHeight, BuildContext context) {
  final ratio = MediaQuery.maybeDevicePixelRatioOf(context) ?? 1.0;
  final scaled = (maxHeight * ratio).round();
  return scaled.clamp(64, _epubImageMaxDecodeHeight);
}
"""

    anchor = "class ReaderEpubImage extends StatelessWidget {"
    if anchor not in src:
        return report(False, "未找到 ReaderEpubImage 类定义")
    src = src.replace(anchor, helper.lstrip("\n") + "\n" + anchor, 1)

    write_text(path, src)
    return report(True, "ReaderEpubImage 已按显示高度降采样解码")


# ------------------------------------------------- P2b 编辑页封面降采样
def patch_metadata_cover(root):
    """元数据编辑页的封面预览也按显示尺寸降采样。"""
    path = os.path.join(root, "lib", "app", "metadata_edit_page.dart")
    if not os.path.exists(path):
        return report(False, "metadata_edit_page.dart 不存在")

    src = read_text(path)
    if "_coverDecodeSize" in src:
        return report(True, "编辑页封面已按显示尺寸降采样")

    old = """          child: Image.file(
            file,
            fit: BoxFit.cover,
            errorBuilder: (_, _, _) =>
                BookCoverPlaceholder(title: collection.title),
          ),"""
    new = """          child: Image.file(
            file,
            fit: BoxFit.cover,
            // 与书架一致按显示尺寸降采样解码，避免原图分辨率常驻。
            cacheWidth: _coverDecodeSize(context),
            cacheHeight: _coverDecodeSize(context),
            errorBuilder: (_, _, _) =>
                BookCoverPlaceholder(title: collection.title),
          ),"""
    if old not in src:
        return report(False, "编辑页封面的 Image.file 结构与预期不符")
    src = src.replace(old, new, 1)

    helper = """
// 编辑页封面预览的解码边长上限（像素）。
const int _coverPreviewMaxDecodeSize = 512;

/// 按显示宽度与设备像素比计算封面解码边长。
int _coverDecodeSize(BuildContext context) {
  final ratio = MediaQuery.maybeDevicePixelRatioOf(context) ?? 1.0;
  final scaled = (160 * ratio).round();
  return scaled.clamp(96, _coverPreviewMaxDecodeSize);
}
"""

    anchor = "class _CoverPreview extends ConsumerWidget {"
    if anchor not in src:
        # 退回到文件内第一个含 BookCoverPlaceholder 的 widget 类
        idx = src.find("BookCoverPlaceholder")
        if idx < 0:
            return report(False, "未找到编辑页封面预览类")
        # 在该 class 之前插入
        class_idx = src.rfind("\nclass ", 0, idx)
        if class_idx < 0:
            return report(False, "未找到编辑页封面预览类定义")
        src = src[: class_idx + 1] + helper.lstrip("\n") + "\n" + src[class_idx + 1 :]
    else:
        src = src.replace(anchor, helper.lstrip("\n") + "\n" + anchor, 1)

    write_text(path, src)
    return report(True, "编辑页封面已按显示尺寸降采样解码")


# ------------------------------------------------- P2c 阅读背景图降采样
def patch_reader_background(root):
    """阅读页背景图按视口尺寸降采样解码。"""
    path = os.path.join(root, "lib", "reader", "reader_page.dart")
    if not os.path.exists(path):
        return report(False, "reader_page.dart 不存在")

    src = read_text(path)
    if "_backgroundDecodeSize" in src:
        return report(True, "阅读背景图已按视口尺寸降采样")

    old = """            child: Image.file(image, fit: BoxFit.cover, gaplessPlayback: true),"""
    new = """            child: Image.file(
              image,
              fit: BoxFit.cover,
              gaplessPlayback: true,
              // 背景图铺满视口，按原图解码会常驻整张高清图的 RGBA。
              cacheWidth: _backgroundDecodeSize(context),
              cacheHeight: _backgroundDecodeSize(context),
            ),"""
    if old not in src:
        return report(False, "阅读背景图的 Image.file 结构与预期不符")
    src = src.replace(old, new, 1)

    helper = """
// 阅读背景图的解码边长上限（像素）。背景图铺满视口，超过 2048px
// 的原图在屏幕上无法看出差别，但解码后要多占数 MB。
const int _backgroundMaxDecodeSize = 2048;

/// 按视口尺寸与设备像素比计算背景图解码边长。
int _backgroundDecodeSize(BuildContext context) {
  final size = MediaQuery.sizeOf(context);
  final ratio = MediaQuery.maybeDevicePixelRatioOf(context) ?? 1.0;
  final scaled = (size.longestSide * ratio).round();
  return scaled.clamp(320, _backgroundMaxDecodeSize);
}
"""

    # 插到文件末尾的顶层（类定义之外）
    src = src.rstrip("\n") + "\n" + helper
    write_text(path, src)
    return report(True, "阅读背景图已按视口尺寸降采样解码")


# ---------------------------------------------------------- P3 imageCache 限额
def patch_bootstrap_image_cache(root):
    """启动时限制 Flutter 图片缓存上限（默认 100MiB）。"""
    path = os.path.join(root, "lib", "app", "bootstrap.dart")
    if not os.path.exists(path):
        return report(False, "bootstrap.dart 不存在")

    src = read_text(path)
    if "_kImageCacheMaxBytes" in src:
        return report(True, "imageCache 限额已设置")

    old = """Future<void> bootstrap({List<String> arguments = const <String>[]}) async {
  WidgetsFlutterBinding.ensureInitialized();
"""
    new = """Future<void> bootstrap({List<String> arguments = const <String>[]}) async {
  WidgetsFlutterBinding.ensureInitialized();
  _applyImageCacheLimits();
"""

    if old not in src:
        return report(False, "bootstrap 入口结构与预期不符")

    src = src.replace(old, new, 1)

    helper = """
// Flutter 图片缓存上限。Flutter 3.44.7 的默认值是 100MiB
// （painting/image_cache.dart: _kDefaultSizeBytes = 100 << 20），
// 对阅读器这类以本地图片为主的桌面应用偏大。
const int _kImageCacheMaxBytes = 32 << 20; // 32MiB
const int _kImageCacheMaxEntries = 200;

/// 启动时收紧图片缓存上限，避免封面/插图解码结果无限堆积。
void _applyImageCacheLimits() {
  final cache = PaintingBinding.instance.imageCache;
  cache.maximumSizeBytes = _kImageCacheMaxBytes;
  cache.maximumSize = _kImageCacheMaxEntries;
}
"""

    src = src.rstrip("\n") + "\n" + helper
    write_text(path, src)
    return report(True, "启动时限制 imageCache 为 32MiB / 200 项")


# ---------------------------------------------------------- P4 TTS 惰性切段
def patch_tts_lazy_source(root):
    """打开书时不再立刻把整本书切分成 TTS 段；改为首次真正朗读时构建。

    背景：reader_page.dart 在 open() 之后无条件调用
    ReadableTextSource.fromText(document.text)，把整本书按 1600 字切成
    若干独立 String 并全程驻留。UTF-16 下这是正文的两倍字节。
    绝大多数用户不会用到朗读，这部分内存纯属浪费。
    """
    tts_text = os.path.join(root, "lib", "domain", "reader", "tts_readable_text.dart")
    reader = os.path.join(root, "lib", "reader", "reader_page.dart")
    for path in (tts_text, reader):
        if not os.path.exists(path):
            return report(False, "缺少 %s" % path)

    src = read_text(tts_text)

    if "ReadableTextSource.lazy" in src:
        return report(True, "TTS 惰性文本源已就位")

    # 整体替换 ReadableTextSource 类：保留 fromText 的立即构造语义不变，
    # 新增 lazy 工厂，首次访问 segments 时才切分。
    class_start = src.index("final class ReadableTextSource {")
    class_end = src.index("extension on int {")
    original_class = src[class_start:class_end]

    new_class = '''final class ReadableTextSource {
  ReadableTextSource._(List<ReadableTextSegment> segments)
    : _text = null,
      _maxSegmentLength = 0,
      _prebuilt = segments;

  /// 惰性来源持有的原文；立即构造的来源不使用。
  final String? _text;
  final int _maxSegmentLength;

  /// 立即构造来源的最终分段列表。
  final List<ReadableTextSegment>? _prebuilt;

  /// 惰性来源首次构建后的缓存。
  List<ReadableTextSegment>? _built;

  /// 分段列表。
  ///
  /// 惰性来源在首次访问时才真正切分，切分后即常驻。
  List<ReadableTextSegment> get segments {
    final prebuilt = _prebuilt;
    if (prebuilt != null) return prebuilt;
    final built = _built;
    if (built != null) return built;
    final text = _text;
    if (text == null) return const <ReadableTextSegment>[];
    final result = _buildSegments(text, _maxSegmentLength);
    _built = result;
    return result;
  }

  /// 惰性构造：保存原文引用，首次访问 [segments] 时才真正切分。
  ///
  /// 打开一本书不等于要朗读它。整本书按 1600 字切成独立 String 会让
  /// UTF-16 正文在内存里再复制一份并全程驻留，改为首次真正朗读时
  /// 构建可以省掉这份常驻副本。
  factory ReadableTextSource.lazy(
    String text, {
    int maxSegmentLength = 1600,
  }) {
    if (maxSegmentLength < 8) {
      throw ArgumentError.value(maxSegmentLength, 'maxSegmentLength');
    }
    return ReadableTextSource._lazy(text, maxSegmentLength);
  }

  ReadableTextSource._lazy(this._text, this._maxSegmentLength)
    : _prebuilt = null;

  factory ReadableTextSource.fromText(
    String text, {
    int maxSegmentLength = 1600,
  }) {
    if (maxSegmentLength < 8) {
      throw ArgumentError.value(maxSegmentLength, 'maxSegmentLength');
    }
    return ReadableTextSource._(
      _buildSegments(text, maxSegmentLength),
    );
  }

  static List<ReadableTextSegment> _buildSegments(
    String text,
    int maxSegmentLength,
  ) {
'''

    # 原类体：从 factory fromText 的开头到类结束
    body_start = original_class.index("  factory ReadableTextSource.fromText(")
    body = original_class[body_start:]

    # 去掉原 fromText 的签名与其后立即构建的第一段，替换为 _buildSegments 头
    old_sig = """  factory ReadableTextSource.fromText(
    String text, {
    int maxSegmentLength = 1600,
  }) {
    if (maxSegmentLength < 8) {
      throw ArgumentError.value(maxSegmentLength, 'maxSegmentLength');
    }
    final result = <ReadableTextSegment>[];"""
    if old_sig not in body:
        return report(False, "ReadableTextSource.fromText 结构与预期不符")
    body = body.replace(old_sig, "    final result = <ReadableTextSegment>[];", 1)

    old_tail = "    return ReadableTextSource._(List.unmodifiable(result));\n  }\n"
    if old_tail not in body:
        return report(False, "ReadableTextSource 工厂结尾与预期不符")
    body = body.replace(old_tail, "    return List.unmodifiable(result);\n  }\n", 1)

    src = src[:class_start] + new_class + body + src[class_end:]

    write_text(tts_text, src)

    # reader_page：改用惰性构造
    rsrc = read_text(reader)
    old_call = "_ttsController.setSource(ReadableTextSource.fromText(document.text));"
    new_call = "_ttsController.setSource(ReadableTextSource.lazy(document.text));"
    if old_call not in rsrc:
        return report(False, "reader_page 中的 setSource 调用与预期不符")
    rsrc = rsrc.replace(old_call, new_call, 1)
    write_text(reader, rsrc)

    return report(True, "TTS 改为惰性切段（首次朗读时才构建）")


# ------------------------------------------------------- P5 EPUB 解析中间数组
def patch_epub_parser_arrays(root):
    """_normalizeWithRanges 的两个按字符数组改为惰性/紧凑实现。

    include: List<bool>.filled(raw.length)  -> 每字符 1 字节
    boundaries: List<int>.filled(raw.length + 1, 0) -> 每字符 4 字节(实际 8 字节 int)

    改为只在需要时计算，避免两倍于正文的中间数组常驻。
    保持映射语义完全一致：mapOffset 仍按 rawOffset 查边界。
    """
    path = os.path.join(root, "lib", "sources", "epub", "epub_parser.dart")
    if not os.path.exists(path):
        return report(False, "epub_parser.dart 不存在")

    src = read_text(path)
    if "_EpubOffsetMap" in src:
        return report(True, "EPUB 解析边界映射已改用紧凑实现")

    old = "    final include = List<bool>.filled(raw.length, false);"
    new = "    final include = Uint8List(raw.length);"
    if old not in src:
        return report(False, "include 数组声明与预期不符")
    src = src.replace(old, new, 1)

    # Uint8List 用 1/0 表示保留，不再是 bool。
    src = src.replace("include[prev.newline] = true;", "include[prev.newline] = 1;")
    src = src.replace("include[index] = true;", "include[index] = 1;")

    old = """    final boundaries = List<int>.filled(raw.length + 1, 0);
    final output = StringBuffer();
    for (var index = 0; index < raw.length; index++) {
      boundaries[index] = output.length;
      if (include[index]) output.write(raw[index]);
      boundaries[index + 1] = output.length;
    }
    final text = output.toString().trim();"""
    new = """    // 边界表只保留「被保留的字符」的下标：rawOffset -> 输出偏移。
    // 之前的实现为每个字符存一个 int（raw.length * 8 字节），
    // 现在只为保留字符存偏移，未保留段落在查询时按游标跳过。
    final keptRawOffsets = <int>[];
    final keptOutputOffsets = <int>[];
    final output = StringBuffer();
    for (var index = 0; index < raw.length; index++) {
      if (include[index] != 0) {
        keptRawOffsets.add(index);
        keptOutputOffsets.add(output.length);
        output.write(raw[index]);
      }
    }
    final boundaries = _EpubOffsetMap(
      keptRawOffsets,
      keptOutputOffsets,
      raw.length,
    );
    final text = output.toString().trim();"""
    if old not in src:
        return report(False, "boundaries 数组构建与预期不符")
    src = src.replace(old, new, 1)

    old = """    int mapOffset(int rawOffset) =>
        (boundaries[rawOffset.clamp(0, raw.length)] - trimDelta)
            .clamp(0, text.length)
            .toInt();"""
    new = """    int mapOffset(int rawOffset) =>
        (boundaries.outputOffsetAt(rawOffset.clamp(0, raw.length)) - trimDelta)
            .clamp(0, text.length)
            .toInt();"""
    if old not in src:
        return report(False, "mapOffset 实现与预期不符")
    src = src.replace(old, new, 1)

    helper = """
/// EPUB 规范化后的偏移映射。
///
/// 只记录「被保留字符」的 raw 下标与其输出偏移；查询任意 rawOffset 时
/// 走游标二分/线性推进，语义与原先「每字符一个边界值」的表完全一致，
/// 但内存从 raw.length * 8 字节降到保留字符数 * 8 字节。
final class _EpubOffsetMap {
  const _EpubOffsetMap(this.rawOffsets, this.outputOffsets, this.rawLength);

  final List<int> rawOffsets;
  final List<int> outputOffsets;
  final int rawLength;

  /// 返回不超过 [rawOffset] 的最后一个保留字符所对应的输出偏移。
  ///
  /// 语义与原「每字符一个边界值」的实现严格一致：
  ///   boundaries[i] = raw[0..i) 中被保留的字符个数
  ///   boundaries[i+1] = boundaries[i] + (raw[i] 被保留 ? 1 : 0)
  /// 因此 boundaries[i] 就是「raw 中下标 < i 的保留字符个数」。
  int outputOffsetAt(int rawOffset) {
    if (rawOffsets.isEmpty) return 0;
    // 找到第一个 rawOffsets[idx] >= rawOffset 的位置；
    // 则下标 < rawOffset 的保留字符个数 = outputOffsets[idx]（若存在），
    // 否则 = outputOffsets.last + 1。
    var low = 0;
    var high = rawOffsets.length;
    while (low < high) {
      final mid = (low + high) >> 1;
      if (rawOffsets[mid] < rawOffset) {
        low = mid + 1;
      } else {
        high = mid;
      }
    }
    if (low == 0) return 0;
    return outputOffsets[low - 1] + 1;
  }
}
"""

    anchor = "final class EpubParser {"
    if anchor not in src:
        return report(False, "未找到 EpubParser 类定义")
    src = src.replace(anchor, helper.lstrip("\n") + "\n" + anchor, 1)

    # 需要 dart:typed_data 的 Uint8List
    if "import 'dart:typed_data';" not in src:
        anchor_import = "import 'dart:io';"
        if anchor_import in src:
            src = src.replace(
                anchor_import,
                anchor_import + "\nimport 'dart:typed_data';",
                1,
            )
        else:
            src = "import 'dart:typed_data';\n" + src

    write_text(path, src)
    return report(True, "EPUB 解析边界映射改为紧凑实现")


def main():
    root = os.getcwd()
    args = sys.argv[1:]
    if "--root" in args:
        idx = args.index("--root")
        if idx + 1 < len(args):
            root = args[idx + 1]
    elif args:
        root = args[0]
    print("== XAOCEN 内存优化 @ %s ==" % root)
    results = [
        patch_book_cover(root),
        patch_metadata_cover(root),
        patch_epub_image(root),
        patch_reader_background(root),
        patch_bootstrap_image_cache(root),
        patch_tts_lazy_source(root),
        patch_epub_parser_arrays(root),
    ]
    print("== done (%d/%d 项) ==" % (sum(1 for r in results if r), len(results)))
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
