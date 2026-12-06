#!/usr/bin/env python3
"""把漫画接入书架：文件选择放行 cbz、导入分流、打开走漫画阅读页。

用法: python3 patch_comic_wiring.py --root <repo>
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


# ---------------------------------------------------------- library_page.dart
PICK_OLD = """    final result = await FilePicker.pickFiles(
      type: FileType.custom,
      allowedExtensions: ['txt', 'epub'],
      dialogTitle: '选择 TXT 或 EPUB 文件',
    );"""
PICK_NEW = """    final result = await FilePicker.pickFiles(
      type: FileType.custom,
      allowedExtensions: ['txt', 'epub', 'cbz'],
      dialogTitle: '选择 TXT、EPUB 或漫画（CBZ）文件',
    );"""

BRANCH_OLD = """    final extension = file.uri.pathSegments.last.toLowerCase();
    if (extension.endsWith('.epub')) {
      ref.read(importProgressProvider.notifier).startEpub(file);
    } else {"""
BRANCH_NEW = """    final extension = file.uri.pathSegments.last.toLowerCase();
    if (extension.endsWith('.epub')) {
      ref.read(importProgressProvider.notifier).startEpub(file);
    } else if (extension.endsWith('.cbz')) {
      ref.read(importProgressProvider.notifier).startComic(file);
    } else {"""

OPEN_OLD = """      if (!context.mounted) return;
      await openReader(
        context,
        _readerLaunch(ref, collection: collection, documents: docs, toc: toc),
      );"""
OPEN_NEW = """      if (!context.mounted) return;
      if (collection.sourceId.startsWith('comic-source:')) {
        await _openComicReader(context, ref, collection: collection, documents: docs);
        return;
      }
      await openReader(
        context,
        _readerLaunch(ref, collection: collection, documents: docs, toc: toc),
      );"""

COMIC_OPEN = """
  Future<void> _openComicReader(
    BuildContext context,
    WidgetRef ref, {
    required LibraryCollection collection,
    required List<LibraryDocument> documents,
  }) async {
    final repository = ref.read(libraryRepositoryProvider);
    final files = ref.read(fileManagerProvider);
    final progress = ref.read(readingProgressRepositoryProvider);
    final resolved = <LibraryDocument>[];
    for (final document in documents) {
      try {
        final file = files.resolveStoragePath(document.storagePath);
        if (await file.exists()) {
          resolved.add(
            LibraryDocument(
              id: document.id,
              itemId: document.itemId,
              storagePath: file.path,
              mediaType: document.mediaType,
              startCharacterOffset: document.startCharacterOffset,
              endCharacterOffset: document.endCharacterOffset,
              contentHash: document.contentHash,
              normalizationVersion: document.normalizationVersion,
            ),
          );
        }
      } catch (_) {
        // 单页缺失时跳过，不阻断整本阅读。
      }
    }
    if (resolved.isEmpty) {
      if (!context.mounted) return;
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(const SnackBar(content: Text('这本漫画没有可读图片')));
      return;
    }
    if (!context.mounted) return;
    await openComicReader(
      context,
      collection: collection,
      documents: resolved,
      loadProgress: (collectionId) => progress.getProgress(collectionId),
      saveProgress: progress.saveProgress,
    );
    if (!mounted) return;
    ref.invalidate(collectionsProvider);
  }
"""


def patch_library_page(root):
    p = os.path.join(root, 'lib/app/library_page.dart')
    if not os.path.exists(p):
        return report(False, f'{p} 不存在')
    src = read(p)
    n = 0
    for old, new in ((PICK_OLD, PICK_NEW), (BRANCH_OLD, BRANCH_NEW), (OPEN_OLD, OPEN_NEW)):
        if old in src:
            src = src.replace(old, new, 1)
            n += 1
    if '_openComicReader' in src and COMIC_OPEN.strip() not in src:
        # 把漫画打开方法插到 _openReader 之前
        anchor = '  Future<void> _openReader(BuildContext context, WidgetRef ref) async {'
        if anchor in src:
            src = src.replace(anchor, COMIC_OPEN.strip('\n') + '\n\n' + anchor, 1)
            n += 1
    # import
    if "import '../reader/comic_reader_page.dart';" not in src:
        imports = list(re.finditer(r"^import .+;$", src, re.M))
        last = imports[-1]
        src = src[:last.end()] + "\nimport '../reader/comic_reader_page.dart';" + src[last.end():]
        n += 1
    write(p, src)
    return report(n > 0, f'library_page.dart: 漫画入口 {n} 处')


# -------------------------------------------------------------- providers.dart
START_COMIC = """
  /// 导入漫画（CBZ）。
  Future<void> startComic(File file) async {
    final repo = _ref.read(libraryRepositoryProvider);
    _pendingFile = file;
    state = const ImportProgressState(running: true);
    try {
      final result = await repo.importComic(
        ImportComicRequest(externalFile: file),
      );
      state = ImportProgressState(
        done: true,
        alreadyImported: result.alreadyImported,
      );
      _pendingFile = null;
      _ref.invalidate(collectionsProvider);
    } on LibraryException catch (e) {
      state = ImportProgressState(error: e.message);
      _pendingFile = null;
    } catch (e) {
      state = ImportProgressState(error: '漫画导入失败: $e');
      _pendingFile = null;
    }
  }
"""


def patch_providers(root):
    p = os.path.join(root, 'lib/app/providers.dart')
    if not os.path.exists(p):
        return report(False, f'{p} 不存在')
    src = read(p)
    if 'startComic' in src:
        return report(True, 'providers.dart: 已有 startComic，跳过')
    anchor = """      state = ImportProgressState(error: 'EPUB 导入失败: $e');
      _pendingFile = null;
    }
  }
}"""
    if anchor not in src:
        return report(False, 'providers.dart: 未找到 startEpub 结束锚点')
    replacement = """      state = ImportProgressState(error: 'EPUB 导入失败: $e');
      _pendingFile = null;
    }
  }
""" + START_COMIC + "}"
    src = src.replace(anchor, replacement, 1)
    write(p, src)
    return report(True, 'providers.dart: 加入 startComic()')


def main():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding='utf-8', errors='replace')
        except Exception:
            pass
    ap = argparse.ArgumentParser()
    ap.add_argument('--root', required=True)
    a = ap.parse_args()
    print(f'== XAOCEN comic wiring patch @ {a.root} ==')
    patch_library_page(a.root)
    patch_providers(a.root)
    print('== done ==')


if __name__ == '__main__':
    sys.exit(main())
