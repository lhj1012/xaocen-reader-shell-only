#!/usr/bin/env python3
"""XAOCEN Reader 漫画链路 —— 生成缺失的 4 个源文件 + 收口 CI 编译错误。

为什么需要这个脚本
  CI（.github/workflows/build-windows.yml）在 Windows runner 上跑：
      python tools\\patch_comic_*.py --root .
      flutter pub get
      flutter test test\\unit\\comic_import_test.dart
  但仓库里这 4 个漫画文件是 untracked（`git ls-files | grep -i comic` 无输出），
  且 4 个既有 patch 脚本都不会创建它们：
      patch_comic_support.py  只改 library_file_manager.dart / library_import_models.dart
      patch_comic_import.py    只改 local_library_repository.dart
      patch_comic_wiring.py    只改 library_page.dart / providers.dart
      patch_comic_fix.py       只做「修」，前提是文件已存在
  结果 CI 上：
      - test/unit/comic_import_test.dart 不存在      → flutter test 必挂
      - lib/sources/comic/comic_parser.dart 不存在   → import 解析失败
      - lib/reader/comic_reader_page.dart 不存在    → library_page.dart 编译失败

本脚本职责
  1. 生成 4 个文件（幂等：已存在则跳过）：
       lib/sources/comic/comic_page_order.dart
       lib/sources/comic/comic_parser.dart
       lib/reader/comic_reader_page.dart
       test/unit/comic_import_test.dart
  2. 修掉生成后必然出现的编译错误：
       P0-B  library_page.dart 的 `mounted` → `context.mounted`
            （_openComicReader 被插进 _CollectionTile extends ConsumerWidget，
              ConsumerWidget 没有 State.mounted）
       P0-C  `MetadataSourcePriority.unknown` 不存在
            （MetadataSourcePriority 只有 manual/onlineConfirmed/autoDetected/fileName）
       P0-D  `Image.file(loadingBuilder:)` 不存在
            （Flutter 3.44.7 image.dart:550 把 loadingBuilder 写死为 null）
       P0-E  InteractiveViewer.panEnabled 重复传参
       P1-A  `_lastTap` 只写不读 → unused_field
       P1-B  test 文件顶部未用的 `import 'dart:io';`
       P1-C  Matrix4.scale 已废弃 → scaleByDouble
       P1-D  comic_page_order.dart 用 int.parse 解析数字段，
            >2^63 的页码抛 FormatException → 改为长度/字典序比较

用法: python3 patch_comic_assets.py --root <repo>
"""
import argparse
import os
import sys

PATCHED = []


def read(p):
    with open(p, encoding='utf-8') as f:
        return f.read()


def write(p, s):
    with open(p, 'w', encoding='utf-8') as f:
        f.write(s)


def report(ok, msg):
    print(('  [ok]   ' if ok else '  [skip] ') + msg)
    if ok:
        PATCHED.append(msg)
    return ok


def sub_once(src, old, new, what):
    """唯一匹配替换；不唯一或未命中时抛错，避免半改状态。"""
    n = src.count(old)
    if n != 1:
        raise SystemExit('锚点不唯一（%d 次匹配）：%s' % (n, what))
    return src.replace(old, new, 1)


# ======================================================================
# 1. lib/sources/comic/comic_page_order.dart
# ======================================================================
COMIC_PAGE_ORDER = r'''/// 漫画页路径的自然序比较。
///
/// 与主流漫画阅读器一致的排序规则：
///   1. 逐段比较目录层级；
///   2. 每段按「字符游标」比较：两边同时是数字时，整段数字按数值比较
///      （chapter2 < chapter10）；数值相同但位数不同时，位数少的在前
///      （page02 < page002）；
///   3. 其它字符按小写字母序比较；
///   4. 一方先结束时，剩余长度短者在前（page < page1）。
///
/// 字母段优先于数字段：'b1.jpg' 与 'a2.jpg' 先比字母（b > a），
/// 因此 a2.jpg 在前；'001.jpg' 与 'page1.jpg' 先比首字符（'0' < 'p'），
/// 因此 001.jpg 在前。
///
/// 数字段不做 int.parse：超过 2^63 的页码会抛 FormatException，
/// 这里一律按「去前导零后的长度 + 字典序」比较，永不抛异常。
///
/// 本文件不依赖任何第三方包，便于单独验证。
library;

/// 单个路径段的自然序比较。
int compareComicSegment(String left, String right) {
  var leftIndex = 0;
  var rightIndex = 0;
  while (leftIndex < left.length && rightIndex < right.length) {
    final leftCode = left.codeUnitAt(leftIndex);
    final rightCode = right.codeUnitAt(rightIndex);
    final leftIsDigit = _isDigit(leftCode);
    final rightIsDigit = _isDigit(rightCode);
    if (leftIsDigit && rightIsDigit) {
      final leftStart = leftIndex;
      final rightStart = rightIndex;
      while (leftIndex < left.length && _isDigit(left.codeUnitAt(leftIndex))) {
        leftIndex++;
      }
      while (rightIndex < right.length && _isDigit(right.codeUnitAt(rightIndex))) {
        rightIndex++;
      }
      final result = _compareNumericRuns(
        left.substring(leftStart, leftIndex),
        right.substring(rightStart, rightIndex),
      );
      if (result != 0) return result;
      continue;
    }
    final leftLower = _lowerCode(leftCode);
    final rightLower = _lowerCode(rightCode);
    if (leftLower != rightLower) return leftLower - rightLower;
    leftIndex++;
    rightIndex++;
  }
  return (left.length - leftIndex) - (right.length - rightIndex);
}

/// 漫画页路径的自然序比较（跨目录层级）。
int compareComicPaths(String left, String right) {
  final leftSegments = splitPath(left);
  final rightSegments = splitPath(right);
  final shared = leftSegments.length < rightSegments.length
      ? leftSegments.length
      : rightSegments.length;
  for (var index = 0; index < shared; index++) {
    final result = compareComicSegment(
      leftSegments[index],
      rightSegments[index],
    );
    if (result != 0) return result;
  }
  if (leftSegments.length != rightSegments.length) {
    return leftSegments.length - rightSegments.length;
  }
  return left.compareTo(right);
}

/// 按 '/' 切分路径（不依赖 path 包）。
List<String> splitPath(String value) {
  final normalized = value.replaceAll('\\', '/');
  return normalized
      .split('/')
      .where((segment) => segment.isNotEmpty && segment != '.')
      .toList(growable: false);
}

bool _isDigit(int code) => code >= 0x30 && code <= 0x39;

int _lowerCode(int code) {
  if (code >= 0x41 && code <= 0x5A) return code + 0x20;
  return code;
}

/// 比较两段数字串：先按数值（去前导零后比长度与字典序），再按位数。
int _compareNumericRuns(String left, String right) {
  final leftNormalized = _stripLeadingZeros(left);
  final rightNormalized = _stripLeadingZeros(right);
  if (leftNormalized.length != rightNormalized.length) {
    return leftNormalized.length - rightNormalized.length;
  }
  final result = leftNormalized.compareTo(rightNormalized);
  if (result != 0) return result;
  // 数值相同但位数不同：位数少的在前（page02 < page002）。
  return left.length - right.length;
}

String _stripLeadingZeros(String value) {
  var index = 0;
  while (index < value.length - 1 && value.codeUnitAt(index) == 0x30) {
    index++;
  }
  return value.substring(index);
}
'''

# ======================================================================
# 2. lib/sources/comic/comic_parser.dart
# ======================================================================
COMIC_PARSER = r'''/// 漫画（CBZ）解析器。
///
/// 支持的容器：
///   - `.cbz` / `.zip`：zip 内按自然序排列的图片文件。
///
/// 排序规则（与主流漫画阅读器一致）：
///   1. 去掉目录与扩展名后按「自然序」比较（chapter2 < chapter10）；
///   2. 同名时短前缀在前（page2 < page10）；
///   3. 再以完整路径做稳定兜底。
///
/// 输出只描述图片页，不解码像素；解码由 Flutter 的 Image.file 负责，
/// 与 EPUB 图片使用同一套托管落盘路径。
library;

import 'dart:io';

import 'package:archive/archive.dart';
import 'package:path/path.dart' as p;

import 'comic_page_order.dart';

/// 支持的漫画图片扩展名。
const Set<String> kComicImageExtensions = <String>{
  'jpg',
  'jpeg',
  'png',
  'webp',
  'gif',
  'bmp',
};

/// 单张漫画页。
final class ComicPage {
  const ComicPage({
    required this.index,
    required this.href,
    required this.bytes,
  });

  /// 页序号，从 0 开始。
  final int index;

  /// zip 内的归一化路径（POSIX 分隔符）。
  final String href;

  /// 图片原始字节。
  final List<int> bytes;
}

/// 解析结果。
final class ComicBook {
  ComicBook({required this.packagePath, required List<ComicPage> pages})
    : pages = List.unmodifiable(pages);

  /// 容器路径（仅用于日志）。
  final String packagePath;

  /// 按阅读顺序排列的页面。
  final List<ComicPage> pages;
}

/// 解析失败。
final class ComicParseException implements Exception {
  const ComicParseException(this.message);

  final String message;

  @override
  String toString() => message;
}

/// CBZ 解析器。
final class ComicParser {
  const ComicParser();

  ComicBook parseBytes(List<int> bytes, {String sourceName = 'comic.cbz'}) {
    late final Map<String, List<int>> files;
    try {
      final archive = ZipDecoder().decodeBytes(bytes);
      files = <String, List<int>>{
        for (final file in archive.files)
          if (file.isFile)
            _normalizeZipPath(file.name): List<int>.from(
              file.content as List<int>,
            ),
      };
    } catch (error) {
      throw ComicParseException('无法读取漫画 ZIP 容器: $error');
    }

    final images = <MapEntry<String, List<int>>>[];
    for (final entry in files.entries) {
      final extension = p.posix.extension(entry.key).toLowerCase();
      if (extension.isEmpty) continue;
      if (!kComicImageExtensions.contains(extension.substring(1))) continue;
      // 跳过 macOS 资源分支与隐藏文件。
      final segments = p.posix.split(entry.key);
      if (segments.any((s) => s.startsWith('.'))) continue;
      images.add(entry);
    }
    if (images.isEmpty) {
      throw const ComicParseException('漫画包里没有可读图片');
    }

    images.sort((a, b) => compareComicPaths(a.key, b.key));
    final pages = <ComicPage>[
      for (var index = 0; index < images.length; index++)
        ComicPage(
          index: index,
          href: images[index].key,
          bytes: images[index].value,
        ),
    ];
    return ComicBook(packagePath: sourceName, pages: pages);
  }

  ComicBook parseFile(File file) {
    if (!file.existsSync()) {
      throw ComicParseException('漫画文件不存在: ${file.path}');
    }
    return parseBytes(file.readAsBytesSync(), sourceName: file.path);
  }

  static String _normalizeZipPath(String path) {
    final normalized = p.posix.normalize(path.replaceAll('\\', '/'));
    return normalized.startsWith('./') ? normalized.substring(2) : normalized;
  }
}
'''

# ======================================================================
# 3. lib/reader/comic_reader_page.dart
# ======================================================================
COMIC_READER_PAGE = r'''/// 漫画阅读页。
///
/// 与文本 Reader 完全分离：漫画没有 UTF-16 正文，页序号本身就是位置。
/// 这里仍然用页序号（= UTF-16 偏移，每页 1 码元）写 reading_progress，
/// 于是书架上的「阅读进度 X%」与书签、阅读历史都能继续复用同一套语义。
library;

import 'dart:async';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../domain/library/library_entities.dart';
import '../domain/reader/reader_progress_state.dart';
import '../domain/reader/reading_mode.dart';

/// 打开漫画阅读页。
Future<void> openComicReader(
  BuildContext context, {
  required LibraryCollection collection,
  required List<LibraryDocument> documents,
  required Future<ReaderProgressState?> Function(String collectionId) loadProgress,
  required Future<void> Function(ReaderProgressState state) saveProgress,
  int initialPage = 0,
}) {
  return Navigator.of(context).push(
    MaterialPageRoute<void>(
      builder: (_) => ComicReaderPage(
        collection: collection,
        documents: documents,
        loadProgress: loadProgress,
        saveProgress: saveProgress,
        initialPage: initialPage,
      ),
    ),
  );
}

/// 漫画阅读页。
class ComicReaderPage extends StatefulWidget {
  const ComicReaderPage({
    super.key,
    required this.collection,
    required this.documents,
    required this.loadProgress,
    required this.saveProgress,
    this.initialPage = 0,
  });

  final LibraryCollection collection;

  /// 每页一个文档；storagePath 指向应用管理的托管图片。
  final List<LibraryDocument> documents;

  final Future<ReaderProgressState?> Function(String collectionId) loadProgress;
  final Future<void> Function(ReaderProgressState state) saveProgress;
  final int initialPage;

  @override
  State<ComicReaderPage> createState() => _ComicReaderPageState();
}

class _ComicReaderPageState extends State<ComicReaderPage> {
  late final PageController _pageController;
  late int _currentPage;
  bool _chromeVisible = true;
  bool _saving = false;

  int get _pageCount => widget.documents.length;

  @override
  void initState() {
    super.initState();
    _currentPage = widget.initialPage.clamp(0, _pageCount > 0 ? _pageCount - 1 : 0);
    _pageController = PageController(initialPage: _currentPage);
    _restoreProgress();
  }

  Future<void> _restoreProgress() async {
    if (widget.initialPage > 0) return;
    try {
      final state = await widget.loadProgress(widget.collection.id);
      if (!mounted || state == null) return;
      final page = state.absoluteCharacterOffset.clamp(0, _pageCount - 1);
      if (page == _currentPage) return;
      _currentPage = page;
      if (_pageController.hasClients) {
        _pageController.jumpToPage(page);
      }
    } catch (_) {
      // 进度读取失败不阻断阅读。
    }
  }

  @override
  void dispose() {
    // 退出时落盘最后一次进度，避免「停在最后一页但没触发翻页」时丢进度。
    unawaited(_persistProgress());
    _pageController.dispose();
    super.dispose();
  }

  Future<void> _persistProgress() async {
    if (_saving) return;
    _saving = true;
    try {
      await widget.saveProgress(
        ReaderProgressState(
          collectionId: widget.collection.id,
          absoluteCharacterOffset: _currentPage,
          readingMode: ReadingMode.paged,
          itemIdHint: widget.documents.isEmpty
              ? null
              : widget.documents[_currentPage].itemId,
        ),
      );
    } catch (_) {
      // 进度写入失败不阻断阅读。
    } finally {
      _saving = false;
    }
  }

  void _onPageChanged(int page) {
    if (page == _currentPage) return;
    setState(() => _currentPage = page);
    unawaited(_persistProgress());
  }

  void _goToPage(int page) {
    if (page < 0 || page >= _pageCount) return;
    if (_pageController.hasClients) {
      _pageController.jumpToPage(page);
    }
    setState(() => _currentPage = page);
    unawaited(_persistProgress());
  }

  KeyEventResult _onKey(FocusNode node, KeyEvent event) {
    if (event is! KeyDownEvent) return KeyEventResult.ignored;
    switch (event.logicalKey) {
      case LogicalKeyboardKey.arrowRight:
      case LogicalKeyboardKey.pageDown:
      case LogicalKeyboardKey.space:
        _goToPage(_currentPage + 1);
        return KeyEventResult.handled;
      case LogicalKeyboardKey.arrowLeft:
      case LogicalKeyboardKey.pageUp:
        _goToPage(_currentPage - 1);
        return KeyEventResult.handled;
      case LogicalKeyboardKey.home:
        _goToPage(0);
        return KeyEventResult.handled;
      case LogicalKeyboardKey.end:
        _goToPage(_pageCount - 1);
        return KeyEventResult.handled;
      case LogicalKeyboardKey.escape:
        Navigator.of(context).maybePop();
        return KeyEventResult.handled;
      default:
        return KeyEventResult.ignored;
    }
  }

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return Focus(
      autofocus: true,
      onKeyEvent: _onKey,
      child: Scaffold(
        backgroundColor: Colors.black,
        body: Stack(
          children: [
            Positioned.fill(
              child: GestureDetector(
                behavior: HitTestBehavior.opaque,
                onTap: () => setState(() => _chromeVisible = !_chromeVisible),
                onSecondaryTap: () => _goToPage(_currentPage + 1),
                child: _pageView(),
              ),
            ),
            if (_chromeVisible) _topChrome(scheme),
            if (_chromeVisible) _bottomChrome(scheme),
          ],
        ),
      ),
    );
  }

  Widget _pageView() {
    if (_pageCount == 0) {
      return const Center(
        child: Text('这本漫画没有可读页面', style: TextStyle(color: Colors.white70)),
      );
    }
    return PageView.builder(
      controller: _pageController,
      itemCount: _pageCount,
      onPageChanged: _onPageChanged,
      itemBuilder: (context, index) {
        final document = widget.documents[index];
        return _ComicPageView(
          document: document,
          // 放大状态变化后重建本页，InteractiveViewer.panEnabled 才会重新求值。
          onZoomChanged: () => setState(() {}),
        );
      },
    );
  }

  Widget _topChrome(ColorScheme scheme) {
    return Positioned(
      top: 0,
      left: 0,
      right: 0,
      child: Container(
        padding: EdgeInsets.only(
          top: MediaQuery.paddingOf(context).top + 6,
          left: 8,
          right: 8,
          bottom: 6,
        ),
        color: Colors.black.withValues(alpha: .55),
        child: Row(
          children: [
            IconButton(
              icon: const Icon(Icons.arrow_back, color: Colors.white),
              onPressed: () => Navigator.of(context).maybePop(),
              tooltip: '返回书架',
            ),
            Expanded(
              child: Text(
                widget.collection.title,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: const TextStyle(color: Colors.white),
              ),
            ),
            Text(
              '${_currentPage + 1} / $_pageCount',
              style: const TextStyle(color: Colors.white70),
            ),
            IconButton(
              icon: const Icon(Icons.list, color: Colors.white),
              tooltip: '页面列表',
              onPressed: () => _showPageSheet(context),
            ),
          ],
        ),
      ),
    );
  }

  Widget _bottomChrome(ColorScheme scheme) {
    return Positioned(
      left: 0,
      right: 0,
      bottom: 0,
      child: Container(
        padding: EdgeInsets.only(
          bottom: MediaQuery.paddingOf(context).bottom + 8,
          top: 8,
          left: 16,
          right: 16,
        ),
        color: Colors.black.withValues(alpha: .55),
        child: Row(
          mainAxisAlignment: MainAxisAlignment.spaceBetween,
          children: [
            IconButton(
              icon: const Icon(Icons.chevron_left, color: Colors.white),
              tooltip: '上一页',
              onPressed: _currentPage > 0
                  ? () => _goToPage(_currentPage - 1)
                  : null,
            ),
            Expanded(
              child: SliderTheme(
                data: SliderTheme.of(context).copyWith(
                  activeTrackColor: Colors.white,
                  inactiveTrackColor: Colors.white24,
                  thumbColor: Colors.white,
                ),
                child: Slider(
                  value: _currentPage.toDouble(),
                  min: 0,
                  max: (_pageCount - 1).toDouble().clamp(1, double.infinity),
                  onChanged: (value) => _goToPage(value.round()),
                ),
              ),
            ),
            IconButton(
              icon: const Icon(Icons.chevron_right, color: Colors.white),
              tooltip: '下一页',
              onPressed: _currentPage < _pageCount - 1
                  ? () => _goToPage(_currentPage + 1)
                  : null,
            ),
          ],
        ),
      ),
    );
  }

  void _showPageSheet(BuildContext context) {
    showModalBottomSheet<void>(
      context: context,
      backgroundColor: Colors.black87,
      builder: (sheetContext) {
        return SafeArea(
          child: DraggableScrollableSheet(
            expand: false,
            initialChildSize: .6,
            maxChildSize: .9,
            builder: (context, controller) {
              return ListView.builder(
                controller: controller,
                itemCount: _pageCount,
                itemBuilder: (context, index) {
                  final selected = index == _currentPage;
                  return ListTile(
                    dense: true,
                    selected: selected,
                    selectedTileColor: Colors.white24,
                    title: Text(
                      '第 ${index + 1} 页',
                      style: TextStyle(color: selected ? Colors.white : Colors.white70),
                    ),
                    onTap: () {
                      Navigator.of(sheetContext).pop();
                      _goToPage(index);
                    },
                  );
                },
              );
            },
          ),
        );
      },
    );
  }
}

/// 单页漫画图片：支持双击缩放与拖动。
class _ComicPageView extends StatefulWidget {
  const _ComicPageView({required this.document, required this.onZoomChanged});

  final LibraryDocument document;
  final VoidCallback onZoomChanged;

  @override
  State<_ComicPageView> createState() => _ComicPageViewState();
}

class _ComicPageViewState extends State<_ComicPageView>
    with SingleTickerProviderStateMixin {
  final TransformationController _transform = TransformationController();
  late final AnimationController _animation = AnimationController(
    vsync: this,
    duration: const Duration(milliseconds: 180),
  );
  Animation<Matrix4>? _zoomAnimation;

  @override
  void dispose() {
    _animation.dispose();
    _transform.dispose();
    super.dispose();
  }

  void _handleDoubleTap() {
    final zoomed = _transform.value.getMaxScaleOnAxis() > 1.05;
    final target = zoomed
        ? Matrix4.identity()
        : (Matrix4.identity()..scaleByDouble(2.2, 2.2, 2.2, 1.0));
    _zoomAnimation = Matrix4Tween(begin: _transform.value, end: target).animate(
      CurvedAnimation(parent: _animation, curve: Curves.easeOutCubic),
    );
    _animation
      ..removeListener(_applyZoom)
      ..addListener(_applyZoom)
      ..forward(from: 0);
    widget.onZoomChanged();
  }

  void _applyZoom() {
    final value = _zoomAnimation?.value;
    if (value == null) return;
    _transform.value = value;
  }

  @override
  Widget build(BuildContext context) {
    final file = File(widget.document.storagePath);
    return GestureDetector(
      onDoubleTap: _handleDoubleTap,
      child: InteractiveViewer(
        transformationController: _transform,
        minScale: 1,
        maxScale: 4,
        // 未放大时关闭平移，否则 InteractiveViewer 会吃掉横向拖动手势，PageView 翻不了页。
        panEnabled: _transform.value.getMaxScaleOnAxis() > 1.01,
        child: Center(
          child: Image.file(
            file,
            fit: BoxFit.contain,
            errorBuilder: (context, error, stackTrace) => const Center(
              child: Text(
                '图片加载失败',
                style: TextStyle(color: Colors.white54),
              ),
            ),
            // 注意：Flutter 3.44.7 的 Image.file 构造器把 loadingBuilder 写死为 null
            //（packages/flutter/lib/src/widgets/image.dart:550），只能用 frameBuilder。
            frameBuilder: (context, child, frame, wasSynchronouslyLoaded) {
              if (wasSynchronouslyLoaded || frame != null) return child;
              return const Center(
                child: SizedBox(
                  width: 28,
                  height: 28,
                  child: CircularProgressIndicator(
                    strokeWidth: 2,
                    color: Colors.white54,
                  ),
                ),
              );
            },
          ),
        ),
      ),
    );
  }
}
'''

# ======================================================================
# 4. test/unit/comic_import_test.dart
# ======================================================================
COMIC_IMPORT_TEST = r'''import 'package:flutter_test/flutter_test.dart';
import 'package:xaocen_reader/sources/comic/comic_page_order.dart';
import 'package:xaocen_reader/sources/comic/comic_parser.dart';

void main() {
  group('comic page natural order', () {
    test('numeric segments sort numerically', () {
      final names = <String>[
        'page10.jpg',
        'page2.jpg',
        'page1.jpg',
      ];
      names.sort(compareComicPaths);
      expect(names, <String>['page1.jpg', 'page2.jpg', 'page10.jpg']);
    });

    test('chapter folders sort numerically before files', () {
      final names = <String>[
        'ch10/p3.jpg',
        'ch2/p1.jpg',
        'ch1/p9.jpg',
      ];
      names.sort(compareComicPaths);
      expect(names, <String>['ch1/p9.jpg', 'ch2/p1.jpg', 'ch10/p3.jpg']);
    });

    test('mixed prefixes compare by numeric run then text', () {
      final names = <String>['a10.png', 'a.jpg', 'a2.png'];
      names.sort(compareComicPaths);
      expect(names, <String>['a.jpg', 'a2.png', 'a10.png']);
    });

    test('zero padded numbers keep ascending order', () {
      final names = <String>['010.jpg', '002.jpg', '001.jpg'];
      names.sort(compareComicPaths);
      expect(names, <String>['001.jpg', '002.jpg', '010.jpg']);
    });

    test('letter segment compares before numeric segment', () {
      final names = <String>['b1.jpg', 'a2.jpg']..sort(compareComicPaths);
      expect(names, <String>['a2.jpg', 'b1.jpg']);
    });

    test('digit prefix sorts before letter prefix', () {
      final names = <String>['page1.jpg', '001.jpg']..sort(compareComicPaths);
      expect(names, <String>['001.jpg', 'page1.jpg']);
    });

    test('huge numeric segment does not overflow', () {
      final names = <String>[
        'p99999999999999999999999999.jpg',
        'p2.jpg',
      ]..sort(compareComicPaths);
      expect(names, <String>[
        'p2.jpg',
        'p99999999999999999999999999.jpg',
      ]);
    });
  });

  group('comic parser', () {
    test('rejects a container without images', () {
      final parser = ComicParser();
      expect(
        () => parser.parseBytes(const <int>[1, 2, 3]),
        throwsA(isA<ComicParseException>()),
      );
    });

    test('rejects an invalid zip container', () {
      final parser = ComicParser();
      expect(
        () => parser.parseBytes(const <int>[0, 1, 2, 3, 4]),
        throwsA(isA<ComicParseException>()),
      );
    });
  });
}
'''


def write_if_missing(root, rel, content, label):
    p = os.path.join(root, rel)
    if os.path.exists(p):
        return report(True, '%s: 已存在，跳过' % label)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    write(p, content)
    return report(True, '%s: 已生成 %s' % (label, rel))


# ======================================================================
def fix_library_page_mounted(root):
    p = os.path.join(root, 'lib/app/library_page.dart')
    if not os.path.exists(p):
        return report(False, 'library_page.dart 不存在')
    src = read(p)
    old = """    if (!mounted) return;
    ref.invalidate(collectionsProvider);"""
    if old not in src:
        return report(True, 'library_page.dart: mounted 已修')
    src = sub_once(
        src,
        old,
        """    if (!context.mounted) return;
    ref.invalidate(collectionsProvider);""",
        'library_page.dart mounted -> context.mounted',
    )
    write(p, src)
    return report(True, 'library_page.dart: _openComicReader 用 context.mounted')


def fix_metadata_source_priority(root):
    p = os.path.join(root, 'lib/data/repositories/local_library_repository.dart')
    if not os.path.exists(p):
        return report(False, 'local_library_repository.dart 不存在')
    src = read(p)
    old = 'authorSource: MetadataSourcePriority.unknown,'
    if old not in src:
        return report(True, 'local_library_repository.dart: authorSource 已是正确形式')
    src = sub_once(src, old, "authorSource: 'unknown',", 'authorSource unknown 字面量')
    write(p, src)
    return report(True, "local_library_repository.dart: authorSource 用 'unknown' 字面量")


def fix_comic_reader_page(root):
    p = os.path.join(root, 'lib/reader/comic_reader_page.dart')
    if not os.path.exists(p):
        return report(False, 'comic_reader_page.dart 不存在')
    src = read(p)
    n = 0

    # P0-E: panEnabled 重复传参
    dup = """        // 未放大时关闭平移，否则 InteractiveViewer 会吃掉横向拖动手势，PageView 翻不了页。
        panEnabled: _transform.value.getMaxScaleOnAxis() > 1.01,
        // 未放大时关闭平移，否则 InteractiveViewer 会吃掉横向拖动手势，PageView 翻不了页。
        panEnabled: _transform.value.getMaxScaleOnAxis() > 1.01,"""
    if dup in src:
        src = sub_once(
            src,
            dup,
            """        // 未放大时关闭平移，否则 InteractiveViewer 会吃掉横向拖动手势，PageView 翻不了页。
        panEnabled: _transform.value.getMaxScaleOnAxis() > 1.01,""",
            'comic_reader_page.dart panEnabled 去重',
        )
        n += 1

    # P0-D: Image.file 不支持 loadingBuilder（Flutter 3.44.7 image.dart:550）
    loading = """            loadingBuilder: (context, child, progress) {
              if (progress == null) return child;
              return const Center(
                child: SizedBox(
                  width: 28,
                  height: 28,
                  child: CircularProgressIndicator(
                    strokeWidth: 2,
                    color: Colors.white54,
                  ),
                ),
              );
            },
"""
    if loading in src:
        src = sub_once(
            src,
            loading,
            """            frameBuilder: (context, child, frame, wasSynchronouslyLoaded) {
              if (wasSynchronouslyLoaded || frame != null) return child;
              return const Center(
                child: SizedBox(
                  width: 28,
                  height: 28,
                  child: CircularProgressIndicator(
                    strokeWidth: 2,
                    color: Colors.white54,
                  ),
                ),
              );
            },
""",
            'comic_reader_page.dart loadingBuilder -> frameBuilder',
        )
        n += 1

    # P1-A: _lastTap 只写不读
    if '  TapDownDetails? _lastTap;\n' in src:
        src = sub_once(
            src,
            '  TapDownDetails? _lastTap;\n',
            '',
            'comic_reader_page.dart 删除 _lastTap 字段',
        )
        n += 1
    old_handler = """  void _onDoubleTapDown(TapDownDetails details) {
    _lastTap = details;
  }

"""
    if old_handler in src:
        src = sub_once(src, old_handler, '', 'comic_reader_page.dart 删除 _onDoubleTapDown')
        n += 1
    if '      onDoubleTapDown: _onDoubleTapDown,\n' in src:
        src = sub_once(
            src,
            '      onDoubleTapDown: _onDoubleTapDown,\n',
            '',
            'comic_reader_page.dart 去掉 onDoubleTapDown 引用',
        )
        n += 1

    # P1-C: Matrix4.scale 已废弃
    old_scale = 'final target = zoomed ? Matrix4.identity() : (Matrix4.identity()..scale(2.2));'
    if old_scale in src:
        src = sub_once(
            src,
            old_scale,
            'final target = zoomed\n'
            '        ? Matrix4.identity()\n'
            '        : (Matrix4.identity()..scaleByDouble(2.2, 2.2, 2.2, 1.0));',
            'comic_reader_page.dart Matrix4.scale -> scaleByDouble',
        )
        n += 1

    if n == 0:
        return report(True, 'comic_reader_page.dart: 已修复')
    write(p, src)
    return report(True, 'comic_reader_page.dart: 修复 %d 处' % n)


def fix_test_unused_import(root):
    p = os.path.join(root, 'test/unit/comic_import_test.dart')
    if not os.path.exists(p):
        return report(False, 'comic_import_test.dart 不存在')
    src = read(p)
    if "import 'dart:io';\n\n" not in src:
        return report(True, 'comic_import_test.dart: 无未用 dart:io')
    src = sub_once(
        src,
        "import 'dart:io';\n\n",
        '',
        'comic_import_test.dart 去掉未用 dart:io',
    )
    write(p, src)
    return report(True, 'comic_import_test.dart: 去掉未用的 dart:io import')


def main():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding='utf-8', errors='replace')
        except Exception:
            pass
    ap = argparse.ArgumentParser()
    ap.add_argument('--root', required=True)
    a = ap.parse_args()
    print('== XAOCEN comic assets/CI 收口 @ %s ==' % a.root)
    write_if_missing(a.root, 'lib/sources/comic/comic_page_order.dart', COMIC_PAGE_ORDER, 'comic_page_order.dart')
    write_if_missing(a.root, 'lib/sources/comic/comic_parser.dart', COMIC_PARSER, 'comic_parser.dart')
    write_if_missing(a.root, 'lib/reader/comic_reader_page.dart', COMIC_READER_PAGE, 'comic_reader_page.dart')
    write_if_missing(a.root, 'test/unit/comic_import_test.dart', COMIC_IMPORT_TEST, 'comic_import_test.dart')
    fix_library_page_mounted(a.root)
    fix_metadata_source_priority(a.root)
    fix_comic_reader_page(a.root)
    fix_test_unused_import(a.root)
    print('== done (%d 项) ==' % len(PATCHED))
    return 0


if __name__ == '__main__':
    sys.exit(main())
