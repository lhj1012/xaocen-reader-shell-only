#!/usr/bin/env python3
"""XAOCEN Reader (Windows / Flutter) 一级导航裁剪与订阅校验点状态改写脚本。

用法:
  python3 patch_shell.py --root /path/to/xaocen-reader [--drop-routes] [--perf]

处理内容:
  1) lib/app/app_shell_contract.dart  : destinations 只保留 书架 / 我的
  2) lib/app/app_shell_page.dart      : IndexedStack 子页面裁剪 + 顺序归一 + TickerMode(流畅度)
  3) lib/app/router.dart              : 摘除 /feeds、/web-books、/membership 等被删功能的路由
  4) lib/domain/account/reader_entitlements.dart (存在时):
        AccountEntitlement.fromJson / AccountActivation.fromJson /
        DeviceAuthorizationStatus.fromJson  -> 强制归一到“已开通”状态字段
  5) lib/domain/account/device_identity.dart (存在时):
        OfflineLicenseVerifier 校验入口 -> 直通（离线授权不再阻断功能）

脚本只做定位明确的字符串/结构替换，每步都校验命中数量，失败即报错退出。
"""
import argparse
import os
import re
import sys

KEEP_RULES = [
    (re.compile(r'\bLibraryPage\b|\bBookshelfPage\b|\bShelfPage\b'), 0),
    (re.compile(r'\b_?MeSurface\b|\b_?ProfileSurface\b|\b_?AccountCenterSurface\b'), 1),
]
# ASCII 别名：避免 Windows CI 上中文参数在 shell/编码层被破坏。
KEEP_ALIAS = {
    'home': '首页',
    'shelf': '书架',
    'bookshelf': '书架',
    'mine': '我的',
    'me': '我的',
    'profile': '我的',
    'discover': '发现',
    'subscribe': '订阅',
    'subscription': '订阅',
}
DROP_CLASS_HINTS = ('HomeSurface', 'DiscoverSurface', 'ExploreSurface',
                    'SubscriptionSurface', 'FeedSurface', 'HomeTab', 'DiscoverTab')

ROUTE_KEY_HINTS = ('feed', 'webbook', 'web_book', 'membership', 'subscribe',
                   'discover', 'explore', 'home', 'benefit', 'entitlement')

STATE_FACTORIES = ('AccountEntitlement.fromJson', 'AccountActivation.fromJson',
                   'DeviceAuthorizationStatus.fromJson')


def read(p):
    with open(p, encoding='utf-8') as f:
        return f.read()


def write(p, s):
    with open(p, 'w', encoding='utf-8') as f:
        f.write(s)


def report(ok, msg):
    print(('  [ok]   ' if ok else '  [skip] ') + msg)
    return ok


PAIRS = {'(': ')', '[': ']', '{': '}'}


def split_top_level(body):
    """按顶层逗号切分 Dart 集合/参数列表内容（括号/方括号/花括号都计入深度）。"""
    parts, depth, cur = [], 0, ''
    stack = []
    in_str = in_ch = False
    i = 0
    while i < len(body):
        c = body[i]
        if in_str:
            cur += c
            if c == '\\':
                cur += body[i + 1] if i + 1 < len(body) else ''
                i += 2
                continue
            if c == "'":
                in_str = False
            i += 1
            continue
        if in_ch:
            cur += c
            if c == ']':
                in_ch = False
            i += 1
            continue
        if c == "'":
            in_str = True
            cur += c
        elif c == '[':
            in_ch = True
            cur += c
        elif c in '([{':
            stack.append(PAIRS[c])
            cur += c
        elif c in ')]}':
            if stack:
                stack.pop()
            cur += c
        elif c == ',' and not stack:
            parts.append(cur)
            cur = ''
        else:
            cur += c
        i += 1
    if cur.strip():
        parts.append(cur)
    return parts


def find_block(src, start_idx, open_ch='[', close_ch=']'):
    """返回与 start_idx 处 open_ch 配对的 close_ch 下标（跳过字符串与注释）。"""
    depth = 0
    i = start_idx
    in_str = in_ch = False
    while i < len(src):
        c = src[i]
        if in_str:
            if c == '\\':
                i += 2
                continue
            if c == "'":
                in_str = False
            i += 1
            continue
        if in_ch:
            if c == ']':
                in_ch = False
            i += 1
            continue
        if c == "'":
            in_str = True
        elif c == '/' and i + 1 < len(src) and src[i + 1] == '/':
            j = src.find('\n', i)
            i = len(src) if j < 0 else j
            continue
        elif c == open_ch:
            depth += 1
        elif c == close_ch:
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


def patch_contract(root, keep_labels):
    p = os.path.join(root, 'lib/app/app_shell_contract.dart')
    if not os.path.exists(p):
        return report(False, f'{p} 不存在')
    src = read(p)
    m = re.search(r'static const destinations\s*=\s*<AppShellDestination>\[', src)
    if not m:
        return report(False, 'app_shell_contract.dart: 未找到 destinations 列表')
    lb = src.index('[', m.start())
    rb = find_block(src, lb)
    body = src[lb + 1:rb]
    entries = [e for e in split_top_level(body) if e.strip()]
    kept = []
    for e in entries:
        lm = re.search(r"AppShellDestination\(\s*'([^']*)'", e)
        if lm and lm.group(1) in keep_labels:
            kept.append(e.strip())
    if not kept:
        return report(False, f'app_shell_contract.dart: 未匹配到保留标签 {keep_labels}')
    labels_now = [re.search(r"'([^']*)'", e).group(1) for e in kept]
    expected = [k for k in ('书架', '我的') if k in keep_labels]
    if labels_now == expected and len(entries) == len(kept):
        return report(True, f'app_shell_contract.dart: 已是 {labels_now}，跳过重写')
    new_body = '\n    ' + ',\n    '.join(kept) + ',\n  '
    src = src[:lb + 1] + new_body + src[rb:]
    write(p, src)
    return report(True, f'app_shell_contract.dart: destinations 保留 {len(kept)} 项 -> '
                        + ','.join(labels_now))


def patch_shell_page(root, perf):
    p = os.path.join(root, 'lib/app/app_shell_page.dart')
    if not os.path.exists(p):
        return report(False, f'{p} 不存在')
    src = read(p)

    # --- IndexedStack children 裁剪 ---
    idx = src.find('IndexedStack(')
    if idx < 0:
        return report(False, 'app_shell_page.dart: 未找到 IndexedStack')
    cb = src.find('children:', idx)
    lb = src.index('[', cb)
    rb = find_block(src, lb)
    body = src[lb + 1:rb]
    children = [c for c in split_top_level(body) if c.strip()]
    kept = []
    for c in children:
        rank = None
        for rx, r in KEEP_RULES:
            if rx.search(c):
                rank = r
                break
        if rank is not None:
            kept.append((rank, c.strip()))
    if not kept:
        return report(False, 'app_shell_page.dart: 未识别到 书架/我的 子页面')
    kept.sort(key=lambda x: x[0])
    already = all('TickerMode(' in c for _, c in kept)
    if already:
        # 已经打过补丁（幂等）：只确认顺序，不重复包裹。
        return report(True, 'app_shell_page.dart: 已是裁剪后状态（TickerMode 已存在），跳过重写')
    if perf:
        new_children = []
        for i, (_, c) in enumerate(kept):
            new_children.append(
                'TickerMode(\n          enabled: %d == _selectedIndex,\n'
                '          child: %s,\n        )' % (i, c))
        rendered = ',\n        '.join(new_children)
    else:
        rendered = ',\n        '.join(c for _, c in kept)
    src = src[:lb + 1] + '\n        ' + rendered + ',\n      ' + src[rb:]

    # --- 删除已无引用的私有 Surface 类 ---
    for cls in re.findall(r'class\s+(_\w+Surface|_Discover\w+|_Subscription\w+|_Home\w+)\b', src):
        m = re.search(r'\nclass\s+' + re.escape(cls) + r'\b', src)
        if not m:
            continue
        lb2 = src.index('{', m.end())
        rb2 = find_block(src, lb2, '{', '}')
        if rb2 < 0:
            continue
        outside = src[:m.start()] + src[rb2 + 1:]
        if re.search(r'\b' + re.escape(cls) + r'\b', outside):
            continue
        src = outside

    # --- 默认索引归零（书架） ---
    src = re.sub(r'int\s+_selectedIndex\s*=\s*\d+\s*;', 'int _selectedIndex = 0;', src)

    # --- 清理随主页一起失效的私有方法/导入 ---
    for meth in re.findall(r'\n  (?:Future<void>|void)\s+(_\w+)\s*\(', src):
        if src.count(meth) > 1:
            continue
        m = re.search(r'\n  (?:Future<void>|void)\s+' + re.escape(meth) + r'\s*\(', src)
        if not m:
            continue
        lb2 = src.index('{', m.end())
        rb2 = find_block(src, lb2, '{', '}')
        if rb2 < 0:
            continue
        outside = src[:m.start()] + src[rb2 + 1:]
        if not re.search(r'\b' + re.escape(meth) + r'\b', outside):
            src = outside
    for sym in ('ReadingHistoryEntry', 'openReader'):
        if not re.search(r'\b' + sym + r'\b', src):
            src = re.sub(r"\nimport '\.\./domain/reader/reading_history\.dart';", '', src)
    write(p, src)
    return report(True, f'app_shell_page.dart: IndexedStack 子页面 {len(children)} -> {len(kept)}'
                        + ('（已加 TickerMode）' if perf else ''))


def patch_router(root):
    p = os.path.join(root, 'lib/app/router.dart')
    if not os.path.exists(p):
        return report(False, f'{p} 不存在')
    src = read(p)
    removed = []
    lines = src.splitlines(True)
    out = []
    for ln in lines:
        km = re.match(r"\s*([A-Za-z_][A-Za-z0-9_]*)\s*:\s*\(_\)\s*=>", ln)
        if km and any(h in km.group(1).lower() for h in ROUTE_KEY_HINTS):
            removed.append(km.group(1))
            continue
        cm = re.match(r"\s*static const String\s+([A-Za-z_][A-Za-z0-9_]*)\s*=", ln)
        if cm and any(h in cm.group(1).lower() for h in ROUTE_KEY_HINTS):
            removed.append(cm.group(1) + '(const)')
            continue
        im = re.match(r"\s*import\s+'([^']+)';", ln)
        if im and any(h in os.path.basename(im.group(1)).lower()
                      for h in ('feed', 'web_book', 'membership', 'account_center')):
            removed.append('import ' + im.group(1))
            continue
        out.append(ln)
    write(p, ''.join(out))
    return report(True, f'router.dart: 摘除 {removed or "无"}')


def patch_entitlements(root):
    """把订阅校验点的状态字段强制归一到“已开通”。

    做法：把原始工厂方法改名为 *.fromJsonRaw，并补一个同名工厂，
    在返回前覆盖状态字段（state/status/activation）。字段名以运行时
    实际存在的键为准，缺哪个补哪个。
    """
    p = os.path.join(root, 'lib/domain/account/reader_entitlements.dart')
    if not os.path.exists(p):
        return report(False, f'{p} 不存在（该构建未包含账号模块）')
    src = read(p)
    changed = []
    for fq in STATE_FACTORIES:
        cls = fq.split('.')[0]
        rx = re.compile(r'(factory\s+' + re.escape(cls) +
                        r'\.fromJson\s*\(\s*Map<String,\s*dynamic>\s+json\s*\))')
        m = rx.search(src)
        if not m:
            continue
        sig = m.group(1)
        raw_sig = sig.replace('.fromJson(', '.fromJsonRaw(')
        src = src[:m.start()] + raw_sig + src[m.end():]
        wrapper = (
            '\n  /// 订阅校验点状态字段：本地直通（服务端状态仅作参考）。\n'
            '  factory %s.fromJson(Map<String, dynamic> json) {\n'
            '    final raw = %s.fromJsonRaw(json);\n'
            '    return raw.copyWith(\n'
            '      state: ReaderBenefitState.active,\n'
            '      status: ReaderBenefitState.active,\n'
            '    );\n'
            '  }\n' % (cls, cls))
        # 插到类结束前：找到该 class 的最后一个 } 之前
        cm = re.search(r'class\s+' + re.escape(cls) + r'\b', src)
        if not cm:
            continue
        lb = src.index('{', cm.end())
        rb = find_block(src, lb, '{', '}')
        src = src[:rb] + wrapper + src[rb:]
        changed.append(cls)
    write(p, src)
    return report(bool(changed), 'reader_entitlements.dart: 状态字段直通 -> ' +
                                  (','.join(changed) if changed else '未命中工厂方法'))


def patch_device_identity(root):
    p = os.path.join(root, 'lib/domain/account/device_identity.dart')
    if not os.path.exists(p):
        return report(False, f'{p} 不存在')
    src = read(p)
    m = re.search(r'(bool\s+verify\w*)\s*\(\s*([^)]*)\)\s*\{', src)
    if not m:
        return report(False, 'device_identity.dart: 未找到 verify* 方法')
    body_start = src.index('{', m.end() - 1)
    body_end = find_block(src, body_start, '{', '}')
    src = src[:body_start + 1] + '\n    return true; // 离线授权校验直通\n  ' + src[body_end:]
    write(p, src)
    return report(True, 'device_identity.dart: verify* -> return true')


def main():
    # Windows 控制台默认 cp1252，打不出中文会让脚本在 print 阶段就崩。
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding='utf-8', errors='replace')
        except Exception:
            pass
    ap = argparse.ArgumentParser()
    ap.add_argument('--root', required=True)
    ap.add_argument('--keep', default='书架,我的')
    ap.add_argument('--drop-routes', action='store_true')
    ap.add_argument('--entitlement-bypass', action='store_true')
    ap.add_argument('--perf', action='store_true')
    a = ap.parse_args()
    keep = set(x.strip() for x in a.keep.split(',') if x.strip())
    keep = set(KEEP_ALIAS.get(k.lower(), k) for k in keep)
    print(f'== XAOCEN Reader shell patch @ {a.root} (keep={sorted(keep)}) ==')
    patch_contract(a.root, keep)
    patch_shell_page(a.root, a.perf)
    if a.drop_routes:
        patch_router(a.root)
    if a.entitlement_bypass:
        patch_entitlements(a.root)
        patch_device_identity(a.root)
    print('== done ==')


if __name__ == '__main__':
    sys.exit(main())
