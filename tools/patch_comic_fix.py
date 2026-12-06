#!/usr/bin/env python3
"""修复 XAOCEN Reader 漫画（CBZ）链路的静态审计问题。

修复项（按严重度）
  P0-1  comic_parser.dart 与 comic_page_order.dart 重复定义 compareComicPaths
        -> ambiguous_import，CI 的 `flutter test test/unit/comic_import_test.dart` 直接编译失败
  P0-2  removeCollection() 不认识 comic-source:，删除漫画时抛 FileSystemException，
        托管目录 library/comic/<hash> 永久残留
  P1-1  content_documents.mediaType 生成成 'image/.jpg'（扩展名带点）
  P1-2  getDocuments() 没有 ORDER BY，页面顺序被 SQLite 索引顺序打乱（10.jpg 排到 2.jpg 前）
  P1-3  importComic() 从不写 source.cbz，但 content_sources.managed_source_path 指向它
  P1-4  importComic() commit 失败时不回滚已提交的 DB 行
  P1-5  重复导入不检查托管图片健康性，托管目录被删后永远无法重新导入
  P1-6  ComicReaderPage 写死 readingMode=vertical；InteractiveViewer 在 scale=1 时吞掉翻页手势
  P2-1  ComicReaderPage 退出（dispose）时不落盘进度
  P2-2  library_page.dart _openComicReader 里 repository 变量未使用（lint）

用法: python3 patch_comic_fix.py --root <repo>
"""
import argparse
import os
import re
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


# =============================================================== P0-1
def fix_parser_duplicate(root):
    p = os.path.join(root, 'lib/sources/comic/comic_parser.dart')
    if not os.path.exists(p):
        return report(False, 'comic_parser.dart 不存在')
    src = read(p)
    if "import 'comic_page_order.dart';" in src:
        return report(True, 'comic_parser.dart: 已修复（重复比较器）')
    # 删掉文件后半段重复实现的 compareComicPaths / compareComicSegment /
    # _NumericRun / _extractNumericRuns
    marker = '/// 漫画页路径的自然序比较。'
    idx = src.find(marker)
    if idx < 0:
        return report(False, 'comic_parser.dart: 未找到重复比较器区块')
    src = src[:idx].rstrip() + '\n'
    # 引入唯一的排序实现（相对导入必须排在 package 导入之后）
    src = sub_once(
        src,
        "import 'package:path/path.dart' as p;",
        "import 'package:path/path.dart' as p;\n\nimport 'comic_page_order.dart';",
        'comic_parser.dart import comic_page_order',
    )
    # dart:convert 未使用
    src = sub_once(src, "import 'dart:convert';\n", '', 'comic_parser.dart 去掉未用的 dart:convert')
    write(p, src)
    return report(True, 'comic_parser.dart: 去掉重复 compareComicPaths，改用 comic_page_order')


def fix_repo_unused_import(root):
    """comic_parser.dart 改为复用 comic_page_order.dart 后，
    repository 里对 comic_page_order.dart 的直接 import 变成未使用 import。"""
    p = os.path.join(root, 'lib/data/repositories/local_library_repository.dart')
    if not os.path.exists(p):
        return report(False, 'local_library_repository.dart 不存在')
    src = read(p)
    line = "import '../../sources/comic/comic_page_order.dart';\n"
    if line not in src:
        return report(True, 'local_library_repository.dart: 无未用的 comic_page_order import')
    src = src.replace(line, '', 1)
    write(p, src)
    return report(True, 'local_library_repository.dart: 去掉未用的 comic_page_order import')


# =============================================================== P1-1
def fix_media_type(root):
    p = os.path.join(root, 'lib/data/repositories/local_library_repository.dart')
    if not os.path.exists(p):
        return report(False, 'local_library_repository.dart 不存在')
    src = read(p)
    old = "mediaType: 'image/${extension == 'jpg' ? 'jpeg' : extension}',"
    if old not in src:
        return report(True, 'local_library_repository.dart: mediaType 已是正确形式')
    new = "mediaType: _comicMediaType(extension),"
    src = sub_once(src, old, new, 'mediaType 生成')
    helper = (
        "\n  /// 漫画页的 MIME 类型。\n"
        "  ///\n"
        "  /// [extension] 是带点的扩展名（如 `.jpg`），这里去掉点并把\n"
        "  /// jpg 归一到 jpeg，与 EPUB 图片资产保持同一写法。\n"
        "  String _comicMediaType(String extension) {\n"
        "    final bare = extension.startsWith('.') ? extension.substring(1) : extension;\n"
        "    return 'image/${bare == 'jpg' ? 'jpeg' : bare}';\n"
        "  }\n"
    )
    anchor = "  String _comicImageExtension(String href) {"
    src = sub_once(src, anchor, helper.lstrip('\n') + '\n' + anchor, '插入 _comicMediaType')
    write(p, src)
    return report(True, 'local_library_repository.dart: mediaType 修正为 image/jpeg 等')


# =============================================================== P1-3
def fix_source_copy(root):
    p = os.path.join(root, 'lib/data/repositories/local_library_repository.dart')
    if not os.path.exists(p):
        return report(False, 'local_library_repository.dart 不存在')
    src = read(p)
    old = """      final pagesDir = Directory(p.join(jobDir.path, 'pages'));
      await pagesDir.create(recursive: true);"""
    if old not in src:
        return report(True, 'local_library_repository.dart: source.cbz 备份已存在')
    new = """      // 原始 CBZ 的字节级副本：content_sources.managed_source_path 指向它。
      await File(p.join(jobDir.path, 'source.cbz')).writeAsBytes(
        bytes,
        flush: true,
      );
      final pagesDir = Directory(p.join(jobDir.path, 'pages'));
      await pagesDir.create(recursive: true);"""
    src = sub_once(src, old, new, '写 source.cbz')
    write(p, src)
    return report(True, 'local_library_repository.dart: 导入时写入 source.cbz 备份')


# =============================================================== P1-4
def fix_commit_rollback(root):
    p = os.path.join(root, 'lib/data/repositories/local_library_repository.dart')
    if not os.path.exists(p):
        return report(False, 'local_library_repository.dart 不存在')
    src = read(p)
    old = """      await _files.commitToComicContentDir(jobId, contentHash);
      return ImportComicResult(
        collection: collection,
        alreadyImported: false,
        pageCount: book.pages.length,
      );
    } catch (e) {
      try {
        if (await jobDir.exists()) await jobDir.delete(recursive: true);
      } catch (_) {}"""
    if old not in src:
        return report(True, 'local_library_repository.dart: commit 回滚已存在')
    new = """      await _files.commitToComicContentDir(jobId, contentHash);
      return ImportComicResult(
        collection: collection,
        alreadyImported: false,
        pageCount: book.pages.length,
      );
    } catch (e) {
      try {
        if (await jobDir.exists()) await jobDir.delete(recursive: true);
      } catch (_) {}
      // DB 行已提交但托管目录搬移失败：回滚书架记录，避免出现打不开的条目。
      try {
        final written = await findByContentHash(contentHash);
        if (written != null && written.sourceId.startsWith('comic-source:')) {
          await removeCollection(written.id, deleteManagedFiles: false);
        }
      } catch (_) {}"""
    src = sub_once(src, old, new, 'commit 失败回滚')
    write(p, src)
    return report(True, 'local_library_repository.dart: commit 失败回滚 DB 行')


# =============================================================== P1-5
def fix_comic_health(root):
    p = os.path.join(root, 'lib/data/repositories/local_library_repository.dart')
    if not os.path.exists(p):
        return report(False, 'local_library_repository.dart 不存在')
    src = read(p)
    old = """      return ImportComicResult(
        collection: existing,
        alreadyImported: true,
        pageCount: existing.itemCount,
        outcome: ImportOutcome.alreadyImported,
      );"""
    if old not in src:
        return report(True, 'local_library_repository.dart: 漫画健康检查已存在')
    new = """      if (await _comicManagedFilesHealthy(existing)) {
        return ImportComicResult(
          collection: existing,
          alreadyImported: true,
          pageCount: existing.itemCount,
          outcome: ImportOutcome.alreadyImported,
        );
      }
      return ImportComicResult(
        collection: existing,
        alreadyImported: true,
        pageCount: existing.itemCount,
        outcome: ImportOutcome.corruptedManagedCopy,
      );"""
    src = sub_once(src, old, new, '漫画重复导入健康检查')
    helper = """
  /// 托管漫画副本是否完好：source.cbz + pages/ 至少一张图。
  Future<bool> _comicManagedFilesHealthy(LibraryCollection collection) async {
    final sourcePath = collection.sourcePath;
    if (sourcePath == null || !sourcePath.endsWith('/source.cbz')) {
      return false;
    }
    final source = _files.resolveStoragePath(sourcePath);
    if (!await source.exists()) return false;
    final pagesDir = Directory(
      p.join(_files.comicContentDir(collection.id.replaceFirst('comic:', '')).path, 'pages'),
    );
    if (!await pagesDir.exists()) return false;
    await for (final entry in pagesDir.list()) {
      if (entry is File) return true;
    }
    return false;
  }
"""
    anchor = '  Future<void> removeCollection('
    src = sub_once(src, anchor, helper.lstrip('\n') + '\n' + anchor, '插入 _comicManagedFilesHealthy')
    # _comicManagedFilesHealthy 插在 removeCollection 的文档注释之前，
    # 会把那段注释孤立；把注释移到 removeCollection 正上方。
    doc = (
        '  /// 删除 collection：级联删除 items/documents/toc + 清理应用管理文件目录。\n'
        '  /// 不删除用户外部原 TXT。\n'
    )
    if doc in src:
        src = src.replace(doc, '', 1)
        src = sub_once(
            src,
            '  Future<void> removeCollection(',
            doc + '  Future<void> removeCollection(',
            'restore removeCollection 文档注释',
        )
    write(p, src)
    return report(True, 'local_library_repository.dart: 重复导入前检查托管副本健康')


# =============================================================== P0-2 + P1-2
def fix_remove_collection(root):
    p = os.path.join(root, 'lib/data/repositories/local_library_repository.dart')
    if not os.path.exists(p):
        return report(False, 'local_library_repository.dart 不存在')
    src = read(p)
    old = """    final isEpub = collection.sourceId.startsWith('epub-source:');
    final isWebBook = collection.sourceId.startsWith('web-book-source:');
    final hash = isEpub
        ? collection.id.replaceFirst('epub:', '')
        : isWebBook
        ? webBookStorageKeyFor(collection.id)
        : collection.id.replaceFirst('local-txt:', '');"""
    if old not in src:
        return report(True, 'local_library_repository.dart: removeCollection 已认识漫画')
    new = """    final isEpub = collection.sourceId.startsWith('epub-source:');
    final isWebBook = collection.sourceId.startsWith('web-book-source:');
    final isComic = collection.sourceId.startsWith('comic-source:');
    final hash = isEpub
        ? collection.id.replaceFirst('epub:', '')
        : isWebBook
        ? webBookStorageKeyFor(collection.id)
        : isComic
        ? collection.id.replaceFirst('comic:', '')
        : collection.id.replaceFirst('local-txt:', '');"""
    src = sub_once(src, old, new, 'removeCollection 识别漫画')
    old2 = """      if (isEpub) {
        await _files.deleteEpubContentDir(hash);
      } else if (isWebBook) {
        await _files.deleteWebBookContentDir(hash);
      } else {
        await _files.deleteContentDir(hash);
      }"""
    if old2 not in src:
        return report(True, 'local_library_repository.dart: 漫画目录删除分支已存在')
    new2 = """      if (isEpub) {
        await _files.deleteEpubContentDir(hash);
      } else if (isWebBook) {
        await _files.deleteWebBookContentDir(hash);
      } else if (isComic) {
        await _files.deleteComicContentDir(hash);
      } else {
        await _files.deleteContentDir(hash);
      }"""
    src = sub_once(src, old2, new2, 'removeCollection 删除漫画托管目录')
    write(p, src)
    return report(True, 'local_library_repository.dart: removeCollection 支持 comic-source:')


def fix_file_manager_delete(root):
    p = os.path.join(root, 'lib/data/repositories/library_file_manager.dart')
    if not os.path.exists(p):
        return report(False, 'library_file_manager.dart 不存在')
    src = read(p)
    if 'deleteComicContentDir' in src:
        return report(True, 'library_file_manager.dart: 已有 deleteComicContentDir')
    helper = """
  /// 删除应用管理的漫画目录，使用与 TXT 相同的安全校验。
  Future<void> deleteComicContentDir(String contentHash) async {
    if (contentHash.isEmpty) {
      throw const LibraryFileException('refusing empty directory name');
    }
    if (contentHash.contains('..')) {
      throw const LibraryFileException('path traversal rejected');
    }
    final target = comicContentDir(contentHash);
    _assertSafeDelete(target);
    if (await target.exists()) {
      await target.delete(recursive: true);
    }
  }
"""
    anchor = '  /// 删除前安全校验（任务书 §十二）：'
    src = sub_once(src, anchor, helper.lstrip('\n') + '\n' + anchor, '插入 deleteComicContentDir')
    write(p, src)
    return report(True, 'library_file_manager.dart: 新增 deleteComicContentDir')


def fix_get_documents_order(root):
    p = os.path.join(root, 'lib/data/repositories/local_library_repository.dart')
    if not os.path.exists(p):
        return report(False, 'local_library_repository.dart 不存在')
    src = read(p)
    old = """  Future<List<LibraryDocument>> getDocuments(String collectionId) async {
    final items = await (_db.select(
      _db.contentItems,
    )..where((t) => t.collectionId.equals(collectionId))).get();
    final itemIds = items.map((e) => e.id).toList();
    if (itemIds.isEmpty) return const [];
    final rows = await (_db.select(
      _db.contentDocuments,
    )..where((t) => t.itemId.isIn(itemIds))).get();
    return rows
        .map(
          (r) => LibraryDocument(
            id: r.id,
            itemId: r.itemId,
            storagePath: r.storagePath,
            mediaType: r.mediaType,
            startCharacterOffset: r.startCharacterOffset,
            endCharacterOffset: r.endCharacterOffset,
            contentHash: r.contentHash,
            normalizationVersion: r.normalizationVersion,
          ),
        )
        .toList();
  }"""
    if old not in src:
        return report(True, 'local_library_repository.dart: getDocuments 排序已修正')
    new = """  Future<List<LibraryDocument>> getDocuments(String collectionId) async {
    final items = await (_db.select(
      _db.contentItems,
    )..where((t) => t.collectionId.equals(collectionId))).get();
    final itemIds = items.map((e) => e.id).toList();
    if (itemIds.isEmpty) return const [];
    final rows = await (_db.select(
      _db.contentDocuments,
    )..where((t) => t.itemId.isIn(itemIds))).get();
    // orderIndex 是唯一的顺序真源：SQLite 会按 item_id 索引返回，
    // 字符串序会让第 10 页排在第 2 页之前。
    final orderOf = {
      for (final item in items) item.id: item.orderIndex,
    };
    final documents = rows
        .map(
          (r) => LibraryDocument(
            id: r.id,
            itemId: r.itemId,
            storagePath: r.storagePath,
            mediaType: r.mediaType,
            startCharacterOffset: r.startCharacterOffset,
            endCharacterOffset: r.endCharacterOffset,
            contentHash: r.contentHash,
            normalizationVersion: r.normalizationVersion,
          ),
        )
        .toList();
    documents.sort((a, b) {
      final left = orderOf[a.itemId] ?? 0;
      final right = orderOf[b.itemId] ?? 0;
      if (left != right) return left.compareTo(right);
      return a.startCharacterOffset.compareTo(b.startCharacterOffset);
    });
    return documents;
  }"""
    src = sub_once(src, old, new, 'getDocuments 排序')
    write(p, src)
    return report(True, 'local_library_repository.dart: getDocuments 按 orderIndex 排序')


# =============================================================== P1-6 / P2-1
def fix_comic_reader(root):
    p = os.path.join(root, 'lib/reader/comic_reader_page.dart')
    if not os.path.exists(p):
        return report(False, 'comic_reader_page.dart 不存在')
    src = read(p)
    n = 0
    old = "          readingMode: ReadingMode.vertical,"
    if old in src:
        src = src.replace(old, "          readingMode: ReadingMode.paged,", 1)
        n += 1
    old = """  @override
  void dispose() {
    _pageController.dispose();
    super.dispose();
  }"""
    if old in src:
        new = """  @override
  void dispose() {
    // 退出时落盘最后一次进度，避免"停在最后一页但没触发翻页"时丢进度。
    unawaited(_persistProgress());
    _pageController.dispose();
    super.dispose();
  }"""
        src = src.replace(old, new, 1)
        n += 1
    old = """      child: InteractiveViewer(
        transformationController: _transform,
        minScale: 1,
        maxScale: 4,"""
    pan_line = "        panEnabled: _transform.value.getMaxScaleOnAxis() > 1.01,"
    if old in src and pan_line not in src:
        new = """      child: InteractiveViewer(
        transformationController: _transform,
        minScale: 1,
        maxScale: 4,
        // 未放大时关闭平移，否则 InteractiveViewer 会吃掉横向拖动手势，PageView 翻不了页。
        panEnabled: _transform.value.getMaxScaleOnAxis() > 1.01,"""
        src = src.replace(old, new, 1)
        n += 1
    elif pan_line in src:
        # panEnabled 已由 patch_comic_assets.py 注入过，不要重复插入，
        # 否则 InteractiveViewer 会报 duplicate_named_argument。
        report(True, 'comic_reader_page.dart: panEnabled 已存在，跳过')
    # 放大状态变化后要重建，panEnabled 才会重新求值
    old = """        return _ComicPageView(
          document: document,
          onZoomChanged: () {},
        );"""
    if old in src:
        new = """        return _ComicPageView(
          document: document,
          // 放大状态变化后重建本页，InteractiveViewer.panEnabled 才会重新求值。
          onZoomChanged: () => setState(() {}),
        );"""
        src = src.replace(old, new, 1)
        n += 1
    if n == 0:
        return report(True, 'comic_reader_page.dart: 已修复')
    write(p, src)
    return report(True, 'comic_reader_page.dart: readingMode=paged / 退出落盘 / 翻页手势 %d 处' % n)


# =============================================================== P2-2
def fix_library_page(root):
    p = os.path.join(root, 'lib/app/library_page.dart')
    if not os.path.exists(p):
        return report(False, 'library_page.dart 不存在')
    src = read(p)
    n = 0
    old = """    final repository = ref.read(libraryRepositoryProvider);
    final files = ref.read(fileManagerProvider);
    final progress = ref.read(readingProgressRepositoryProvider);
    final resolved = <LibraryDocument>[];"""
    if old in src:
        new = """    final files = ref.read(fileManagerProvider);
    final progress = ref.read(readingProgressRepositoryProvider);
    final resolved = <LibraryDocument>[];"""
        src = src.replace(old, new, 1)
        n += 1
    old = """String collectionSourceLabel(LibraryCollection collection) =>
    isOnlineBookCollection(collection) ? '在线书源' : '本地书籍';"""
    if old in src:
        new = """bool isComicCollection(LibraryCollection collection) =>
    collection.sourceId.startsWith('comic-source:');

String collectionSourceLabel(LibraryCollection collection) {
    if (isOnlineBookCollection(collection)) return '在线书源';
    if (isComicCollection(collection)) return '漫画';
    return '本地书籍';
}"""
        src = src.replace(old, new, 1)
        n += 1
    # 漫画没有"章"和"编码"，卡片副标题应显示页数
    old = """        Text(
          '${collection.itemCount} 章 · ${collection.detectedEncoding.name}',"""
    if old in src:
        new = """        Text(
          isComicCollection(collection)
              ? '${collection.itemCount} 页'
              : '${collection.itemCount} 章 · ${collection.detectedEncoding.name}',"""
        src = src.replace(old, new, 1)
        n += 1
    if n == 0:
        return report(True, 'library_page.dart: 已修复')
    write(p, src)
    return report(True, 'library_page.dart: 去掉未用变量 + 漫画来源标签/页数 %d 处' % n)


def main():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding='utf-8', errors='replace')
        except Exception:
            pass
    ap = argparse.ArgumentParser()
    ap.add_argument('--root', required=True)
    a = ap.parse_args()
    print('== XAOCEN comic fix patch @ %s ==' % a.root)
    fix_parser_duplicate(a.root)
    fix_repo_unused_import(a.root)
    fix_media_type(a.root)
    fix_source_copy(a.root)
    fix_commit_rollback(a.root)
    fix_comic_health(a.root)
    fix_remove_collection(a.root)
    fix_file_manager_delete(a.root)
    fix_get_documents_order(a.root)
    fix_comic_reader(a.root)
    fix_library_page(a.root)
    print('== done (%d 项) ==' % len(PATCHED))
    return 0


if __name__ == '__main__':
    sys.exit(main())
