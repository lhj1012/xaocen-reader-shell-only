#!/usr/bin/env python3
"""修复两个阅读问题：

1) EPUB：spine 里 properties 含 nav 的目录文档、以及 linear="no" 的辅助页被当作正文
   拼进 normalized.txt，导致「目录和正文没有隔开」。
   修法：解析 spine 时跳过 nav 文档与 linear=no 项（三处偏移计算共用同一 spine，天然一致）。

2) 阅读进度：旧库（r25/5.0.1）的 schema 版本高于本构建（21），Drift 走降级路径，
   且 reading_progress 可能带我们不知道的 NOT NULL 列 → INSERT 失败 → 进度永远存不进。
   修法：schemaVersion 提到 25，并在 beforeOpen 里把 reading_progress 表结构
   归一到本构建的列集（保留 collection_id / 偏移 / 模式 / 提示 / 时间），
   多出的列丢弃、缺的列补默认值。

用法: python3 patch_reader_fixes.py --root <repo>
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


# --------------------------------------------------------------------------
# 1) EPUB spine：跳过 nav 文档与 linear=no
# --------------------------------------------------------------------------
def patch_epub_spine(root):
    p = os.path.join(root, 'lib/sources/epub/epub_parser.dart')
    if not os.path.exists(p):
        return report(False, f'{p} 不存在')
    src = read(p)
    if 'isReadingOrderItem' in src:
        return report(True, 'epub_parser.dart: 已过滤 nav/linear=no，跳过')

    old = """    for (final itemref in _childElements(spineElement, 'itemref')) {
      final idref = itemref.getAttribute('idref');
      if (idref == null) continue;
      final item = manifest[idref];
      if (item == null) {
        throw EpubParseException('spine 引用了不存在的 manifest item: $idref');
      }
"""
    new = """    for (final itemref in _childElements(spineElement, 'itemref')) {
      final idref = itemref.getAttribute('idref');
      if (idref == null) continue;
      final item = manifest[idref];
      if (item == null) {
        throw EpubParseException('spine 引用了不存在的 manifest item: $idref');
      }
      // 目录页（properties 含 nav）与 linear="no" 的辅助页不属于正文阅读顺序。
      // 把它们并进 normalized.txt 会让「目录」和「正文」糊在一起。
      if (item.properties
          .split(RegExp(r'\\s+'))
          .any((value) => value.toLowerCase() == 'nav')) {
        continue;
      }
      if (itemref.getAttribute('linear')?.toLowerCase() == 'no') {
        continue;
      }
"""
    if old not in src:
        return report(False, 'epub_parser.dart: 未匹配到 spine 循环')
    src = src.replace(old, new, 1)
    write(p, src)
    return report(True, 'epub_parser.dart: spine 跳过 nav 文档与 linear=no')


# --------------------------------------------------------------------------
# 2) DB：schemaVersion 抬高 + reading_progress 表结构归一
# --------------------------------------------------------------------------
def patch_database(root):
    p = os.path.join(root, 'lib/data/database/app_database.dart')
    if not os.path.exists(p):
        return report(False, f'{p} 不存在')
    src = read(p)
    changed = []

    # 2a) schemaVersion 21 -> 25（高于 r25 的库，避免 Drift 走降级把 user_version 写回 21）
    m = re.search(r'int\s+get\s+schemaVersion\s*=>\s*(\d+)\s*;', src)
    if m and int(m.group(1)) < 25:
        src = src[:m.start()] + 'int get schemaVersion => 25;' + src[m.end():]
        changed.append('schemaVersion %s -> 25' % m.group(1))

    # 2b) beforeOpen 里加上表结构归一
    hook_old = """    beforeOpen: (details) async {
      await customStatement('PRAGMA foreign_keys = ON');
    },"""
    hook_new = """    beforeOpen: (details) async {
      await customStatement('PRAGMA foreign_keys = ON');
      try {
        await _normalizeReadingProgressShape();
      } catch (_) {
        // 归一失败不能把整个库拖到打不开；退回到只读旧表结构。
      }
    },"""
    if hook_old in src and '_normalizeReadingProgressShape' not in src:
        src = src.replace(hook_old, hook_new, 1)
        changed.append('beforeOpen 挂表结构归一')

    # 2c) 追加归一方法
    method = '''
  /// 把既有库里的 reading_progress 统一成本构建认识的列集。
  ///
  /// 为什么需要：更旧/更新的构建（例如线上 5.0.1）可能给这张表加过别的
  /// NOT NULL 列；本构建的 INSERT 不带那些列，写入会直接失败，表现就是
  /// 书架永远显示「尚未开始阅读」。这里把表重建成同一形状，并把能识别的
  /// 进度原样搬过去，多出的列丢弃、缺失的列补默认值。
  Future<void> _normalizeReadingProgressShape() async {
    const expected = <String>[
      'collection_id',
      'absolute_character_offset',
      'reading_mode',
      'item_id_hint',
      'updated_at',
      'locator_version',
      'normalization_version',
    ];
    final exists = await customSelect(
      "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'reading_progress'",
    ).get();
    if (exists.isEmpty) return;

    final info = await customSelect('PRAGMA table_info(reading_progress)').get();
    final actual = info.map((row) => row.data['name'] as String).toList();
    if (actual.length == expected.length &&
        expected.every(actual.contains)) {
      return;
    }

    String? columnOf(String name) => actual.contains(name) ? name : null;
    final offsetCol = columnOf('absolute_character_offset');
    // 连位置列都没有 → 不是我们认识的表，保持原样。
    if (offsetCol == null) return;

    final now = DateTime.now().millisecondsSinceEpoch ~/ 1000;
    await customStatement('PRAGMA foreign_keys = OFF');
    try {
      await customStatement('ALTER TABLE reading_progress RENAME TO reading_progress_legacy');
      await customStatement("""
        CREATE TABLE reading_progress (
          collection_id TEXT NOT NULL
            REFERENCES content_collections (id) ON DELETE CASCADE,
          absolute_character_offset INTEGER NOT NULL,
          reading_mode TEXT NOT NULL DEFAULT 'vertical',
          item_id_hint TEXT NULL,
          updated_at INTEGER NOT NULL,
          locator_version INTEGER NOT NULL,
          normalization_version TEXT NOT NULL,
          PRIMARY KEY (collection_id)
        )
      """);
      final modeCol = columnOf('reading_mode');
      final hintCol = columnOf('item_id_hint');
      final locatorCol = columnOf('locator_version');
      final normCol = columnOf('normalization_version');
      await customStatement("""
        INSERT OR REPLACE INTO reading_progress
          (collection_id, absolute_character_offset, reading_mode,
           item_id_hint, updated_at, locator_version, normalization_version)
        SELECT collection_id, $offsetCol,
               ${modeCol == null ? "'vertical'" : "COALESCE($modeCol, 'vertical')"},
               ${hintCol ?? 'NULL'},
               $now,
               ${locatorCol == null ? '1' : "COALESCE($locatorCol, 1)"},
               ${normCol == null ? "'v1'" : "COALESCE($normCol, 'v1')"}
        FROM reading_progress_legacy
      """);
      await customStatement('DROP TABLE reading_progress_legacy');
    } finally {
      await customStatement('PRAGMA foreign_keys = ON');
    }
  }
'''
    if '_normalizeReadingProgressShape' in src and 'reading_progress_legacy' not in src:
        idx = src.rstrip().rfind('}')
        src = src[:idx] + method + '}\n'
        changed.append('追加 _normalizeReadingProgressShape()')

    write(p, src)
    if not changed:
        return report(True, 'app_database.dart: 已是归一后状态，跳过')
    return report(True, 'app_database.dart: ' + '; '.join(changed))


def patch_progress_error(root):
    """书架里进度查询失败时不应伪装成「尚未开始阅读」。"""
    p = os.path.join(root, 'lib/app/library_page.dart')
    if not os.path.exists(p):
        return report(False, f'{p} 不存在')
    src = read(p)
    old = """          error: (_, _) => Text(
            '尚未开始阅读',
            style: textTheme.bodySmall?.copyWith(color: muted),
          ),"""
    new = """          error: (error, _) => Text(
            '进度读取失败：$error',
            maxLines: 2,
            overflow: TextOverflow.ellipsis,
            style: textTheme.bodySmall?.copyWith(color: muted),
          ),"""
    if new in src:
        return report(True, 'library_page.dart: 进度错误已可见，跳过')
    if old not in src:
        return report(False, 'library_page.dart: 未匹配到进度 error 分支')
    src = src.replace(old, new, 1)
    write(p, src)
    return report(True, 'library_page.dart: 进度查询错误不再伪装成「尚未开始阅读」')


def main():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding='utf-8', errors='replace')
        except Exception:
            pass
    ap = argparse.ArgumentParser()
    ap.add_argument('--root', required=True)
    a = ap.parse_args()
    print(f'== XAOCEN reader fixes @ {a.root} ==')
    patch_epub_spine(a.root)
    patch_database(a.root)
    patch_progress_error(a.root)
    print('== done ==')


if __name__ == '__main__':
    sys.exit(main())
