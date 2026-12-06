/// 漫画阅读页。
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
