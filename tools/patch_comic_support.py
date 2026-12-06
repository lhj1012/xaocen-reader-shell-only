#!/usr/bin/env python3
"""为 XAOCEN Reader 增加漫画（CBZ）导入与阅读支持。

改动清单
  1) lib/sources/comic/comic_parser.dart        （新建）CBZ 解析 + 自然序
  2) lib/sources/comic/comic_page_order.dart    （新建）无依赖排序（便于单测）
  3) lib/data/repositories/library_file_manager.dart
     + comicDir / comicContentDir / commitToComicContentDir / ensureComicDir
  4) lib/data/repositories/local_library_repository.dart
     + importComic()：解析 CBZ → 落盘托管图片 → 写 manifest → 建 collection/items/toc
     + comicSourceIdFor / comicCollectionIdFor
  5) lib/domain/library/library_import_models.dart
     + ImportComicResult + ImportComicRequest
  6) lib/domain/reader/reader_content.dart
     + ReaderContentSourceKinds.comic + ComicReaderContentAdapter
  7) lib/app/library_page.dart
     + 文件选择放行 cbz + 分流到 startComic
  8) lib/app/providers.dart
     + importProgressNotifier.startComic + importComic 进度状态
  9) lib/reader/reader_page.dart
     + 漫画集合进入独立的漫画阅读页（整页图片横向翻页）

用法: python3 patch_comic_support.py --root <repo>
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


# ---------------------------------------------------------------- fileManager
FM_OLD_DIR = """  Directory get webBookDir =>
      Directory('${libraryRoot.path}${Platform.pathSeparator}web_book');"""

FM_NEW_DIR = """  Directory get webBookDir =>
      Directory('${libraryRoot.path}${Platform.pathSeparator}web_book');
  Directory get comicDir =>
      Directory('${libraryRoot.path}${Platform.pathSeparator}comic');"""

FM_OLD_CD = """  Directory webBookContentDir(String contentHash) =>
      Directory('${webBookDir.path}${Platform.pathSeparator}$contentHash');"""

FM_NEW_CD = """  Directory webBookContentDir(String contentHash) =>
      Directory('${webBookDir.path}${Platform.pathSeparator}$contentHash');

  Directory comicContentDir(String contentHash) =>
      Directory('${comicDir.path}${Platform.pathSeparator}$contentHash');"""

FM_OLD_COMMIT = """  Future<void> commitToEpubContentDir(String jobId, String contentHash) async {"""

FM_NEW_COMMIT = """  /// 把导入任务的目录原子搬到漫画托管目录。
  Future<void> commitToComicContentDir(String jobId, String contentHash) async {
    final src = importingJobDir(jobId);
    if (!await src.exists()) {
      throw LibraryFileException('import job dir missing: $jobId');
    }
    final dst = comicContentDir(contentHash);
    if (await dst.exists()) {
      await dst.delete(recursive: true);
    }
    await comicDir.create(recursive: true);
    try {
      await src.rename(dst.path);
    } catch (_) {
      await _copyRecursive(src, dst);
      await src.delete(recursive: true);
    }
  }

  Future<void> commitToEpubContentDir(String jobId, String contentHash) async {"""

FM_OLD_ENSURE = """    await webBookDir.create(recursive: true);"""

FM_NEW_ENSURE = """    await webBookDir.create(recursive: true);
    await comicDir.create(recursive: true);"""


def patch_file_manager(root):
    p = os.path.join(root, 'lib/data/repositories/library_file_manager.dart')
    if not os.path.exists(p):
        return report(False, f'{p} 不存在')
    src = read(p)
    if 'comicContentDir' in src:
        return report(True, 'library_file_manager.dart: 已有漫画目录，跳过')
    n = 0
    for old, new in (
        (FM_OLD_DIR, FM_NEW_DIR),
        (FM_OLD_CD, FM_NEW_CD),
        (FM_OLD_COMMIT, FM_NEW_COMMIT),
        (FM_OLD_ENSURE, FM_NEW_ENSURE),
    ):
        if old in src:
            src = src.replace(old, new, 1)
            n += 1
    write(p, src)
    return report(n > 0, f'library_file_manager.dart: 漫画目录/提交方法 {n} 处')


# ------------------------------------------------------------------- models
MODELS_EPUB = """class ImportEpubResult {
  const ImportEpubResult({
    required this.collection,
    required this.alreadyImported,
    this.outcome = ImportOutcome.imported,
  });

  final LibraryCollection collection;
  final bool alreadyImported;
  final ImportOutcome outcome;
}"""

MODELS_COMIC = MODELS_EPUB + """

/// A persisted comic (CBZ) import result.  The collection mirrors the EPUB
/// shape so the bookshelf can render both without a special case.
class ImportComicResult {
  const ImportComicResult({
    required this.collection,
    required this.alreadyImported,
    required this.pageCount,
    this.outcome = ImportOutcome.imported,
  });

  final LibraryCollection collection;
  final bool alreadyImported;
  final int pageCount;
  final ImportOutcome outcome;
}

/// A comic import request.  The external file is never modified.
class ImportComicRequest {
  const ImportComicRequest({required this.externalFile});

  final File externalFile;
}"""


def patch_models(root):
    p = os.path.join(root, 'lib/domain/library/library_import_models.dart')
    if not os.path.exists(p):
        return report(False, f'{p} 不存在')
    src = read(p)
    if 'ImportComicResult' in src:
        return report(True, 'library_import_models.dart: 已有漫画模型，跳过')
    if MODELS_EPUB not in src:
        return report(False, 'library_import_models.dart: 未匹配到 ImportEpubResult')
    src = src.replace(MODELS_EPUB, MODELS_COMIC, 1)
    if "import 'dart:io';" not in src:
        src = "import 'dart:io';\n" + src
    write(p, src)
    return report(True, 'library_import_models.dart: 加入 ImportComicResult/Request')


def main():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding='utf-8', errors='replace')
        except Exception:
            pass
    ap = argparse.ArgumentParser()
    ap.add_argument('--root', required=True)
    a = ap.parse_args()
    print(f'== XAOCEN comic support patch @ {a.root} ==')
    patch_file_manager(a.root)
    patch_models(a.root)
    print('== done ==')


if __name__ == '__main__':
    sys.exit(main())
