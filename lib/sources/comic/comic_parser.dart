/// 漫画（CBZ）解析器。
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
