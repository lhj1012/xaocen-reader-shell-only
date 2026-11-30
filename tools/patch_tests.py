#!/usr/bin/env python3
"""同步修正受一级导航裁剪影响的测试用例。

patch_shell.py 裁掉「首页 / 发现 / 订阅」后，下列断言会失败，本脚本把它们改成
与新契约一致（只剩 书架 / 我的），避免 CI 因测试断言旧导航而红。

用法: python3 patch_tests.py --root <repo>
"""
import argparse
import os
import re
import sys


KEEP_ALIAS = {
    'home': '首页',
    'shelf': '书架',
    'bookshelf': '书架',
    'mine': '我的',
    'me': '我的',
    'profile': '我的',
}


def read(p):
    with open(p, encoding='utf-8') as f:
        return f.read()


def write(p, s):
    with open(p, 'w', encoding='utf-8') as f:
        f.write(s)


def patch_contract_test(root, keep):
    p = os.path.join(root, 'test/unit/app_shell_contract_test.dart')
    if not os.path.exists(p):
        return False, f'{p} 不存在'
    src = read(p)
    labels = '[' + ', '.join("'%s'" % k for k in keep) + ']'
    new = re.sub(r"\[([^\]]*'首页'[^\]]*'书架'[^\]]*'我的'[^\]]*)\]", labels, src)
    new = re.sub(r"expect\(AppShellLayout\.destinations,\s*hasLength\(\d+\)\)",
                 f'expect(AppShellLayout.destinations, hasLength({len(keep)}))', new)
    if new == src:
        return False, 'app_shell_contract_test.dart: 未匹配到导航断言'
    write(p, new)
    return True, f'app_shell_contract_test.dart: 断言改为 {labels}'


def patch_shell_widget_test(root):
    p = os.path.join(root, 'test/widget/app_shell_page_test.dart')
    if not os.path.exists(p):
        return False, f'{p} 不存在'
    src = read(p)
    # 删除对「首页」的断言行（首页 Surface 已移除）
    out = '\n'.join(l for l in src.splitlines()
                    if not re.search(r"find\.text\('首页'\)", l))
    # 书架/我的 的 taps 保留
    if out == src:
        return False, 'app_shell_page_test.dart: 未匹配到首页断言'
    write(p, out)
    return True, 'app_shell_page_test.dart: 移除首页断言'


def patch_feed_route_tests(root):
    """删掉引用 /feeds 路由的测试文件（路由已摘除）。"""
    hits = []
    tdir = os.path.join(root, 'test')
    if not os.path.isdir(tdir):
        return False, 'test 目录不存在'
    for dirpath, _, files in os.walk(tdir):
        for fn in files:
            if not fn.endswith('.dart'):
                continue
            fp = os.path.join(dirpath, fn)
            src = read(fp)
            if "'/feeds'" in src or 'feed_subscriptions_page' in src:
                os.remove(fp)
                hits.append(os.path.relpath(fp, root))
    return bool(hits), '删除引用 /feeds 的测试: ' + (', '.join(hits) if hits else '无')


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
    a = ap.parse_args()
    keep = [x.strip() for x in a.keep.split(',') if x.strip()]
    keep = [KEEP_ALIAS.get(k.lower(), k) for k in keep]
    print(f'== patch tests @ {a.root} ==')
    for fn in (lambda: patch_contract_test(a.root, keep),
               lambda: patch_shell_widget_test(a.root),
               lambda: patch_feed_route_tests(a.root)):
        ok, msg = fn()
        print(('  [ok]   ' if ok else '  [skip] ') + msg)


if __name__ == '__main__':
    sys.exit(main())
