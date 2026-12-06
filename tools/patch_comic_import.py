#!/usr/bin/env python3
"""为 XAOCEN Reader 增加漫画导入链路（repository 层）。

设计
  落盘：library/comic/<contentHash>/pages/0001.<ext>  + manifest.json
  DB  ：content_collections(source_id = 'comic-source:<hash>')
        content_items       每页一项（kind='page'）
        content_documents   每页一项（storage_path = 托管图片相对路径）
        toc_entries        每页一项（用于页码导航）
  位置：页序号即 UTF-16 偏移（每页占 1 码元），
        这样进度、书签、定位全部复用现有 ReaderLocator 体系。

用法: python3 patch_comic_import.py --root <repo>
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


IMPORT_METHOD = r'''
  /// 导入漫画（CBZ）到现有 library/content 数据模型。
  ///
  /// 漫画页被托管到应用管理目录，原始 CBZ 不被修改。
  /// 页序号即 UTF-16 位置（每页占 1 码元），因此进度、书签与定位
  /// 继续使用同一套 ReaderLocator 语义，无需新增 schema。
  Future<ImportComicResult> importComic(ImportComicRequest request) async {
    final file = request.externalFile;
    if (!await file.exists()) {
      throw const LibraryException('file_not_found', '文件不存在');
    }
    final stat = await file.stat();
    if (stat.type == FileSystemEntityType.directory || stat.size == 0) {
      throw const LibraryException('invalid_comic', '漫画文件无效');
    }

    final bytes = await file.readAsBytes();
    final contentHash = sha256.convert(bytes).toString();
    final existing = await findByContentHash(contentHash);
    if (existing != null) {
      if (!existing.sourceId.startsWith('comic-source:')) {
        throw const LibraryException(
          'duplicate_content_identity',
          '内容身份与已有书籍冲突',
        );
      }
      return ImportComicResult(
        collection: existing,
        alreadyImported: true,
        pageCount: existing.itemCount,
        outcome: ImportOutcome.alreadyImported,
      );
    }

    final ComicBook book;
    try {
      book = const ComicParser().parseBytes(bytes, sourceName: file.path);
    } on ComicParseException catch (e) {
      throw LibraryException('invalid_comic', e.message);
    }

    final sourceId = comicSourceIdFor(contentHash);
    final collectionId = comicCollectionIdFor(contentHash);
    final sourceName = file.uri.pathSegments.isEmpty
        ? '未命名.cbz'
        : file.uri.pathSegments.last;
    final now = DateTime.now();
    final jobId =
        'comic-${contentHash.substring(0, 12)}-${now.microsecondsSinceEpoch}';
    final jobDir = await _files.createImportingJob(jobId);
    try {
      final pagesDir = Directory(p.join(jobDir.path, 'pages'));
      await pagesDir.create(recursive: true);
      final pageEntries = <MapEntry<int, Map<String, dynamic>>>[];
      for (var index = 0; index < book.pages.length; index++) {
        final page = book.pages[index];
        final extension = _comicImageExtension(page.href);
        final relative = p.posix.join('pages', '${index + 1}$extension');
        await File(p.join(jobDir.path, relative)).writeAsBytes(
          page.bytes,
          flush: true,
        );
        pageEntries.add(
          MapEntry(
            index,
            <String, dynamic>{
              'index': index + 1,
              'storagePath': relative,
              'sourceHref': page.href,
              'byteLength': page.bytes.length,
            },
          ),
        );
      }
      final manifest = <String, dynamic>{
        'manifestVersion': 1,
        'contentHash': contentHash,
        'sourceHash': contentHash,
        'pageCount': book.pages.length,
        'normalizationVersion': 'comic-pages-v1',
        'parserVersion': 'comic-parser-v1',
        'originalFileName': sourceName,
        'sourceSize': stat.size,
        'mediaType': 'application/vnd.comicbook+zip',
        'importedAt': now.toUtc().toIso8601String(),
        'pages': pageEntries.map((e) => e.value).toList(growable: false),
      };
      await File(p.join(jobDir.path, 'manifest.json')).writeAsString(
        const JsonEncoder.withIndent('  ').convert(manifest),
        flush: true,
      );

      final sourcePath = 'library/comic/$contentHash/source.cbz';
      final collection = LibraryCollection(
        id: collectionId,
        sourceId: sourceId,
        title: sourceName,
        subtitle: null,
        itemCount: book.pages.length,
        normalizedCharacterLength: book.pages.length,
        detectedEncoding: TextEncoding.utf8,
        sourceSize: stat.size,
        importedAt: now,
        author: null,
        description: null,
        metadataSource: MetadataSourcePriority.fileName,
        titleSource: MetadataSourcePriority.fileName,
        authorSource: MetadataSourcePriority.unknown,
        fileName: sourceName,
        sourcePath: sourcePath,
      );

      await _db.transaction(() async {
        await _db
            .into(_db.contentSources)
            .insert(
              ContentSourcesCompanion.insert(
                id: sourceId,
                type: 'comic',
                displayName: sourceName,
                contentHash: contentHash,
                managedSourcePath: sourcePath,
                sourceSize: stat.size,
                detectedEncoding: TextEncoding.utf8.name,
                createdAt: now,
                updatedAt: now,
              ),
            );
        await _db
            .into(_db.contentCollections)
            .insert(
              ContentCollectionsCompanion.insert(
                id: collectionId,
                sourceId: sourceId,
                title: collection.title,
                author: Value(collection.author),
                description: Value(collection.description),
                metadataSource: Value(collection.metadataSource),
                titleSource: Value(collection.titleSource),
                authorSource: Value(collection.authorSource),
                itemCount: collection.itemCount,
                normalizedCharacterLength: collection.normalizedCharacterLength,
                importedAt: now,
                updatedAt: now,
              ),
            );
        for (var index = 0; index < book.pages.length; index++) {
          final page = book.pages[index];
          final extension = _comicImageExtension(page.href);
          final relative = p.posix.join('pages', '${index + 1}$extension');
          final itemId = '$collectionId:item:$index';
          final documentId = '$collectionId:document:$index';
          final offset = index;
          await _db
              .into(_db.contentItems)
              .insert(
                ContentItemsCompanion.insert(
                  id: itemId,
                  collectionId: collectionId,
                  kind: 'page',
                  title: '第 ${index + 1} 页',
                  orderIndex: index + 1,
                  startCharacterOffset: offset,
                  endCharacterOffset: offset + 1,
                  createdAt: now,
                ),
              );
          await _db
              .into(_db.contentDocuments)
              .insert(
                ContentDocumentsCompanion.insert(
                  id: documentId,
                  itemId: itemId,
                  storagePath: 'library/comic/$contentHash/$relative',
                  mediaType: 'image/${extension == 'jpg' ? 'jpeg' : extension}',
                  startCharacterOffset: offset,
                  endCharacterOffset: offset + 1,
                  contentHash: sha256.convert(page.bytes).toString(),
                  normalizationVersion: 'comic-pages-v1',
                ),
              );
          await _db
              .into(_db.tocEntries)
              .insert(
                TocEntriesCompanion.insert(
                  id: '$collectionId:toc:$index',
                  collectionId: collectionId,
                  itemId: Value(itemId),
                  parentId: const Value(null),
                  kind: 'page',
                  level: 0,
                  title: '第 ${index + 1} 页',
                  orderIndex: index,
                  startCharacterOffset: offset,
                  endCharacterOffset: offset + 1,
                ),
              );
        }
        await _db
            .into(_db.importRecords)
            .insert(
              ImportRecordsCompanion.insert(
                id: 'import:$contentHash:${now.microsecondsSinceEpoch}',
                sourceHash: contentHash,
                state: 'completed',
                startedAt: now,
                completedAt: Value(now),
              ),
            );
      });

      await _files.commitToComicContentDir(jobId, contentHash);
      return ImportComicResult(
        collection: collection,
        alreadyImported: false,
        pageCount: book.pages.length,
      );
    } catch (e) {
      try {
        if (await jobDir.exists()) await jobDir.delete(recursive: true);
      } catch (_) {}
      if (e is ImportCancelledException) rethrow;
      if (e is LibraryException) rethrow;
      throw LibraryException('import_failed', '导入失败: $e');
    }
  }

  /// 漫画来源 ID。
  static String comicSourceIdFor(String hash) => 'comic-source:$hash';

  /// 漫画集合 ID。
  static String comicCollectionIdFor(String hash) => 'comic:$hash';

  String _comicImageExtension(String href) {
    final extension = p.posix.extension(href).toLowerCase();
    if (extension.isEmpty) return '.jpg';
    return extension;
  }
'''


def patch_repo(root):
    p = os.path.join(root, 'lib/data/repositories/local_library_repository.dart')
    if not os.path.exists(p):
        return report(False, f'{p} 不存在')
    src = read(p)
    if 'importComic' in src:
        return report(True, 'local_library_repository.dart: 已有 importComic，跳过')

    anchor = '  static String collectionIdFor(String hash) =>'
    if anchor not in src:
        return report(False, 'local_library_repository.dart: 未找到插入锚点')
    src = src.replace(anchor, IMPORT_METHOD.strip('\n') + '\n\n' + anchor, 1)

    needed = [
        "import '../../sources/comic/comic_parser.dart';",
        "import '../../sources/comic/comic_page_order.dart';",
    ]
    for imp in needed:
        if imp not in src:
            imports = list(re.finditer(r"^import .+;$", src, re.M))
            last = imports[-1]
            src = src[:last.end()] + '\n' + imp + src[last.end():]
    write(p, src)
    return report(True, 'local_library_repository.dart: 加入 importComic()')


def main():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding='utf-8', errors='replace')
        except Exception:
            pass
    ap = argparse.ArgumentParser()
    ap.add_argument('--root', required=True)
    a = ap.parse_args()
    print(f'== XAOCEN comic import patch @ {a.root} ==')
    patch_repo(a.root)
    print('== done ==')


if __name__ == '__main__':
    sys.exit(main())
