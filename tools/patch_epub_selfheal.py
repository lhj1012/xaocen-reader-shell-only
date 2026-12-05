#!/usr/bin/env python3
"""EPUB 派生数据自愈：用保留的 source.epub 重跑解析，修复旧书的正文与样式偏移。

背景
  旧版 _normalizeWithRanges 丢弃每个文档「第一行末尾的换行」，连带两个症状：
    1) 章节标题与正文粘连；
    2) output 末尾多留一个 '\\n'，trim() 产生 trimDelta=1，
       所有 styleRun 偏移整体回退 1 → 标题加粗范围少最后一个字
       （实测：'第一章' 的加粗只覆盖 '第一'，末字 '章' 掉了）。

  代码修好后新导入的书正常，但**已导入的旧书**派生数据是坏的：
    - library/epub/<hash>/normalized.txt   正文粘连
    - library/epub/<hash>/manifest.json     rendering.styleRuns 偏移回退 1
    - content_documents / toc_entries / content_items 偏移随之偏 1

  导入时保留了原始 source.epub，所以可以在启动时用新解析器重算派生数据，
  不必让用户删书重新导入。

改动
  lib/data/repositories/local_library_repository.dart
    + Future<int> healEpubDerivedData()
  lib/app/providers.dart
    + libraryRepositoryProvider 首次创建时触发一次自愈（失败静默）

用法: python3 patch_epub_selfheal.py --root <repo>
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


REPO_METHOD = r'''
  /// EPUB 派生数据自愈。
  ///
  /// 旧版正文规范化丢弃了每篇文档第一行末尾的换行，于是正文粘连，
  /// 并且标题的加粗范围少掉最后一个字。导入时保留了原始 source.epub，
  /// 这里用新解析器重算派生数据与偏移，避免用户删书重导。
  Future<int> healEpubDerivedData() async {
    try {
      final all = await listCollections();
      final collections = all
          .where((c) => c.sourceId.startsWith('epub-source:'))
          .toList(growable: false);
      var healed = 0;
      for (final collection in collections) {
        try {
          if (await _healEpubCollection(collection)) healed++;
        } catch (_) {
          // 单本失败不影响其它书。
        }
      }
      return healed;
    } catch (_) {
      return 0;
    }
  }

  /// 当前 EPUB 解析器版本。manifest 里版本不同的派生数据都会被重算。
  static const String epubParserVersion = 'epub-parser-v2';

  /// 当前 EPUB 正文规范化版本。
  static const String epubNormalizationVersion = 'epub-text-v2';

  Future<bool> _healEpubCollection(LibraryCollection collection) async {
    final sourcePath = collection.sourcePath;
    if (sourcePath == null || !sourcePath.endsWith('/source.epub')) return false;
    final contentDir = sourcePath.replaceFirst(RegExp(r'source\.epub$'), '');
    final manifestPath = '${contentDir}manifest.json';
    final normalizedPath = '${contentDir}normalized.txt';
    final manifestFile = _files.resolveStoragePath(manifestPath);
    if (!await manifestFile.exists()) return false;

    Map<String, dynamic>? manifest;
    try {
      final decoded = jsonDecode(await manifestFile.readAsString());
      if (decoded is Map<String, dynamic>) manifest = decoded;
    } catch (_) {
      return false;
    }
    if (manifest == null) return false;
    if (manifest['parserVersion'] == epubParserVersion &&
        manifest['normalizationVersion'] == epubNormalizationVersion) {
      return false; // 已经是新版本
    }

    final sourceFile = _files.resolveStoragePath(sourcePath);
    if (!await sourceFile.exists()) return false;
    final bytes = await sourceFile.readAsBytes();

    final EpubBook book;
    try {
      book = const EpubParser().parseBytes(bytes);
    } catch (_) {
      return false;
    }

    final content = const EpubReaderContentAdapter().adaptBook(
      book: book,
      contentId: collection.id,
      sourceId: collection.sourceId,
    );
    if (content.documents.isEmpty) return false;

    final normalizedText = _joinEpubSpine(book);
    final normalizedBytes = utf8.encode(normalizedText);
    final normalizedHash = sha256.convert(normalizedBytes).toString();
    final rendering = const EpubReaderContentAdapter().renderingForBook(book);

    // 1) 原子替换 normalized.txt
    final normalizedFile = _files.resolveStoragePath(normalizedPath);
    final temporary = File('${normalizedFile.path}.selfheal');
    await temporary.writeAsBytes(normalizedBytes, flush: true);
    await temporary.rename(normalizedFile.path);

    // 2) 重写 manifest（推进 parserVersion / normalizationVersion）
    final updated = Map<String, dynamic>.from(manifest);
    updated['normalizedHash'] = normalizedHash;
    updated['normalizedCharacterLength'] = normalizedText.length;
    updated['normalizedUtf8ByteLength'] = normalizedBytes.length;
    updated['normalizationVersion'] = epubNormalizationVersion;
    updated['parserVersion'] = epubParserVersion;
    updated['rendering'] = rendering.toJson();
    final manifestTemporary = File('${manifestFile.path}.selfheal');
    await manifestTemporary.writeAsString(
      const JsonEncoder.withIndent('  ').convert(updated),
      flush: true,
    );
    await manifestTemporary.rename(manifestFile.path);

    // 3) 同步 DB 里的字符偏移
    await _syncEpubOffsets(collection.id, content, normalizedHash);

    // 4) 阅读位置整体平移（旧正文比新正文少 1 个字符/换行）
    await _shiftEpubPositions(collection.id, content);
    return true;
  }

  Future<void> _syncEpubOffsets(
    String collectionId,
    ReaderContent content,
    String normalizedHash,
  ) async {
    await _db.transaction(() async {
      for (final document in content.documents) {
        await (_db.update(
          _db.contentDocuments,
        )..where((t) => t.id.equals(document.id))).write(
          ContentDocumentsCompanion(
            startCharacterOffset: Value(document.startCharacterOffset),
            endCharacterOffset: Value(document.endCharacterOffset),
            contentHash: Value(normalizedHash),
            normalizationVersion: Value(epubNormalizationVersion),
          ),
        );
      }
      for (final entry in content.navigation) {
        await (_db.update(
          _db.tocEntries,
        )..where((t) => t.id.equals(entry.id))).write(
          TocEntriesCompanion(
            startCharacterOffset: Value(entry.startCharacterOffset),
            endCharacterOffset: Value(entry.endCharacterOffset),
          ),
        );
      }
      await (_db.update(
        _db.contentCollections,
      )..where((t) => t.id.equals(collectionId))).write(
        ContentCollectionsCompanion(
          normalizedCharacterLength: Value(content.normalizedCharacterLength),
        ),
      );
    });
  }

  /// 旧版正文在每篇文档开头少一个换行，因此旧偏移整体偏小。
  /// 这里按差值把阅读位置平移到新正文的对应位置。
  Future<void> _shiftEpubPositions(
    String collectionId,
    ReaderContent content,
  ) async {
    if (content.documents.isEmpty) return;
    final delta = content.documents.first.startCharacterOffset;
    if (delta == 0) return;
    final limit = content.normalizedCharacterLength;
    final rows = await (_db.select(
      _db.readingProgress,
    )..where((t) => t.collectionId.equals(collectionId))).get();
    for (final row in rows) {
      final shifted = (row.absoluteCharacterOffset + delta).clamp(0, limit);
      await (_db.update(
        _db.readingProgress,
      )..where((t) => t.collectionId.equals(collectionId))).write(
        ReadingProgressCompanion(
          absoluteCharacterOffset: Value(shifted),
        ),
      );
    }
  }
'''


def patch_repo(root):
    p = os.path.join(root, 'lib/data/repositories/local_library_repository.dart')
    if not os.path.exists(p):
        return report(False, f'{p} 不存在')
    src = read(p)
    if 'healEpubDerivedData' in src:
        return report(True, 'local_library_repository.dart: 自愈方法已在位，跳过')

    anchor = '  static String collectionIdFor(String hash) =>'
    if anchor not in src:
        idx = src.rstrip().rfind('}')
        src = src[:idx] + REPO_METHOD + '}\n'
    else:
        src = src.replace(anchor, REPO_METHOD.strip('\n') + '\n\n' + anchor, 1)

    needed_import = "import '../../sources/epub/epub_parser.dart';"
    if needed_import not in src:
        imports = list(re.finditer(r"^import .+;$", src, re.M))
        if imports:
            last = imports[-1]
            src = (src[:last.end()] + '\n' + needed_import + src[last.end():])
        else:
            src = needed_import + '\n' + src
    # ReaderContent 定义在 domain/reader/reader_content.dart
    content_import = "import '../../domain/reader/reader_content.dart';"
    if content_import not in src:
        imports = list(re.finditer(r"^import .+;$", src, re.M))
        if imports:
            last = imports[-1]
            src = (src[:last.end()] + '\n' + content_import + src[last.end():])
        else:
            src = content_import + '\n' + src
    write(p, src)
    return report(True, 'local_library_repository.dart: 加入 healEpubDerivedData()')


PROVIDER_OLD = """final libraryRepositoryProvider = Provider<LocalLibraryRepository>((ref) {
  final db = ref.watch(databaseProvider);
  final files = ref.watch(fileManagerProvider);
  final enc = ref.watch(encodingIndexProvider);
  return LocalLibraryRepository(
    database: db,
    fileManager: files,
    encodingIndexProvider: enc,
  );"""

PROVIDER_NEW = """final libraryRepositoryProvider = Provider<LocalLibraryRepository>((ref) {
  final db = ref.watch(databaseProvider);
  final files = ref.watch(fileManagerProvider);
  final enc = ref.watch(encodingIndexProvider);
  final repository = LocalLibraryRepository(
    database: db,
    fileManager: files,
    encodingIndexProvider: enc,
  );
  // 旧版 EPUB 派生数据（章节粘连 / 标题末字不加粗）自愈一次。
  // 失败静默：自愈只是兜底，不影响正常阅读。
  unawaited(repository.healEpubDerivedData());
  return repository;"""


def patch_provider(root):
    p = os.path.join(root, 'lib/app/providers.dart')
    if not os.path.exists(p):
        return report(False, f'{p} 不存在')
    src = read(p)
    if 'healEpubDerivedData' in src:
        return report(True, 'providers.dart: 自愈触发已在位，跳过')
    if PROVIDER_OLD not in src:
        return report(False, 'providers.dart: 未匹配到 libraryRepositoryProvider')
    src = src.replace(PROVIDER_OLD, PROVIDER_NEW, 1)
    if "import 'dart:async';" not in src:
        imports = list(re.finditer(r"^import .+;$", src, re.M))
        if imports:
            last = imports[0]
            src = src[:last.start()] + "import 'dart:async';\n" + src[last.start():]
        else:
            src = "import 'dart:async';\n" + src
    write(p, src)
    return report(True, 'providers.dart: 触发 EPUB 自愈')


def main():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding='utf-8', errors='replace')
        except Exception:
            pass
    ap = argparse.ArgumentParser()
    ap.add_argument('--root', required=True)
    a = ap.parse_args()
    print(f'== XAOCEN epub self-heal patch @ {a.root} ==')
    patch_repo(a.root)
    patch_provider(a.root)
    print('== done ==')


if __name__ == '__main__':
    sys.exit(main())
