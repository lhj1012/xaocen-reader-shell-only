#!/usr/bin/env python3
"""XAOCEN Reader Windows (Flutter AOT) 静态审计器。

对 data/app.so 做快照对象级解析，输出：
  * 一级导航标签（首页/发现/订阅/我的/...）及其对象地址
  * 订阅校验点（会员权益 / 离线授权）相关类名、字段名、状态文案
  * 账号服务端点与 API 路径
  * 完整字符串对象清单（JSON）

用法:
  python3 audit_appso.py /path/to/XAOCEN-Reader/data/app.so [-o report.json]
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from snapshot_objects import find_objects  # noqa: E402

NAV_LABELS = ['首页', '主页', '发现', '订阅', '书架', '我的', '本地书库',
              '在线书源', '内容订阅', '继续阅读']

ACCOUNT_SYMBOLS = [
    'ReaderBenefitState', 'AccountEntitlement', 'AccountEntitlement.fromJson',
    'AccountActivation', 'AccountActivation.fromJson', 'DeviceAuthorization',
    'DeviceAuthorizationStatus.fromJson', 'ReaderEntitlementPolicy',
    'OfflineLicenseVerifier', 'get:offlineLicensePublicKey', 'get:readerEntitlement',
    'get:device', 'AccountBadge', 'AccountClient', 'accountClientProvider',
]

STATE_FIELDS = [
    'entitlements', 'entitlementId', 'tier', 'features', 'status', 'state',
    'expiresAt', 'expires_at', 'expires_in', 'expiresIn', 'validFrom',
    'revoked', 'active', 'pending', 'valid', 'unknown', 'trial', 'trialId',
    'subscription', 'subscriptions', 'licenseType', 'license', 'authorization',
    'activation', 'signature', 'nonce', 'account_id', 'accountId',
    'author_snapshot', 'authorSnapshot', 'device_id', 'deviceId', 'statusLabel',
    'xaocen-license', 'MANUAL_REVIEW', 'NEEDS_CAPABILITY',
]

STATE_LABELS = ['基础档', '体验档', '规划中', '已实现', '已预留', '体验中',
                '未激活', '未绑定', '已过期', '已撤销', '已开通', '未生效',
                '需复核', '不符合', '未使用', '永久授权', '等待授权',
                '需要重新授权', '授权状态：', 'Reader 激活：', '订阅授权',
                'Reader 会员权益', '会员权益与服务', '权益由 XAOCEN Account 服务端确认',
                '正在读取账号权益', '权益响应不是有效 JSON', '需要 Reader 会员权益',
                '会员权益未开通', '账号当前显示为有效 Reader 会员，但权益服务未开通',
                '会员权益待服务端开通', '基础权益可直接使用，会员状态将在连接账号后显示。',
                '这些能力不依赖会员身份，账号服务异常时也不会阻断本地阅读']

API_PATHS = ['account/me', 'account/entitlements', 'auth/device/start',
             'auth/device/status', 'auth/device/token', 'auth/device/login',
             'auth/device/mfa/verify', 'auth/device/refresh', 'auth/device/logout']

URLS = ['https://www.xaocen.studio/account/', 'https://www.xaocen.studio/community/',
        'https://www.xaocen.studio/products/reader/terms/',
        'https://www.xaocen.studio/products/reader/guide/',
        'https://www.xaocen.studio/releases/reader/production.json']

XAO_FILES = [o for o in ()]  # 由调用方填充


def main():
    path = sys.argv[1]
    args = sys.argv[2:]
    out = None
    expect_absent = []
    i = 0
    while i < len(args):
        if args[i] == '-o':
            out = args[i + 1]
            i += 2
        elif args[i] == '--expect-absent':
            expect_absent += [x for x in args[i + 1].split(',') if x]
            i += 2
        elif args[i] == '--expect-absent-b64':
            import base64
            for b in args[i + 1].split(','):
                if not b:
                    continue
                try:
                    expect_absent.append(base64.b64decode(b).decode('utf-8'))
                except Exception:
                    pass
            i += 2
        else:
            i += 1
    d = open(path, 'rb').read()
    objs = find_objects(d)
    by = {}
    for o, p, s, k in objs:
        by.setdefault(s, []).append((o, p, k))
    print(f'# app.so = {path}  size={len(d)}  快照对象={len(objs)}  唯一字符串={len(by)}')

    def section(title, keys, exact=True):
        print(f'\n## {title}')
        rows = []
        for t in keys:
            for o, p, k in by.get(t, []) if exact else []:
                rows.append((o, t, k))
            if not exact:
                for s, lst in by.items():
                    if t in s:
                        for o, p, k in lst:
                            rows.append((o, s, k))
        for o, t, k in sorted(set(rows)):
            print(f'  {o:#010x}  {k:3s}  {t}')

    section('一级导航 / 页面标签', NAV_LABELS)
    section('账号·订阅校验点类型', ACCOUNT_SYMBOLS)
    section('订阅校验点状态字段', STATE_FIELDS)
    section('订阅校验点状态文案', STATE_LABELS)
    section('账号服务端点', API_PATHS)
    section('官网 / 服务地址', URLS)

    print('\n## 业务 Dart 源文件（仅存在于该构建，公开仓库未收录）')
    priv = []
    for o, p, s, k in objs:
        if k == 'one' and s.startswith('package:xaocen_reader/'):
            rel = s[len('package:xaocen_reader/'):]
            if rel.split('/')[0] in ('domain', 'app', 'sources', 'data', 'reader',
                                    'platform', 'design'):
                priv.append((o, rel))
    for o, rel in sorted(priv):
        print(f'  {o:#010x}  {rel}')

    if out:
        with open(out, 'w', encoding='utf-8') as f:
            json.dump([{'obj': hex(o), 'payload': hex(p), 'kind': k, 'text': s}
                       for o, p, s, k in objs], f, ensure_ascii=False, indent=1)
        print(f'\n完整清单: {out} ({os.path.getsize(out)} bytes)')

    if expect_absent:
        print('\n## 校验（期望不存在的字符串）')
        bad = False
        for t in expect_absent:
            hit = by.get(t, [])
            print(f'  {t}: ' + ('ABSENT ✓' if not hit else f'仍存在 ✗ {[(hex(o),k) for o,p,k in hit]}'))
            bad = bad or bool(hit)
        sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
