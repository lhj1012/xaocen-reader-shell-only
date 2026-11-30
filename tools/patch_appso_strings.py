#!/usr/bin/env python3
"""data/app.so 等长字符串改写器（Dart AOT 快照对象级，带校验与回滚信息）。

data/app.so 的 .rodata 是 Dart 快照序列化流：字符串对象自带头部
  [class_id:4][hash:4][length_raw:4][payload]
payload 为 1 字节/字符（Latin1）或 2 字节/字符（UTF-16LE），length_raw = 字符数*2。
因此**等长**改写不会破坏快照结构；改写后给出 SHA-256 供比对。

用法:
  python3 patch_appso_strings.py app.so --from 订阅授权 --to 订阅状态 [--out app.patched.so]
"""
import argparse
import hashlib
import os
import shutil
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from snapshot_objects import find_objects  # noqa: E402


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('appso')
    ap.add_argument('--from', dest='src', required=True)
    ap.add_argument('--to', dest='dst', required=True)
    ap.add_argument('--out')
    ap.add_argument('--dry-run', action='store_true')
    a = ap.parse_args()

    if len(a.src) != len(a.dst):
        print('长度不一致，改写会破坏快照长度字段，已终止。')
        sys.exit(2)

    d = bytearray(open(a.appso, 'rb').read())
    objs = find_objects(bytes(d))
    hits = []
    for o, p, s, k in objs:
        if s == a.src:
            hits.append((o, p, k))
    if not hits:
        print(f'未找到字符串 {a.src!r}')
        sys.exit(3)

    print(f'命中 {len(hits)} 处:')
    for o, p, k in hits:
        print(f'  obj={o:#x} payload={p:#x} kind={k}')
    if a.dry_run:
        print('dry-run，未写入。')
        return

    for o, p, k in hits:
        if k == 'one':
            d[p:p + len(a.dst)] = a.dst.encode('ascii')
        else:
            d[p:p + 2 * len(a.dst)] = a.dst.encode('utf-16-le')

    out = a.out or (a.appso + '.patched')
    with open(out, 'wb') as f:
        f.write(d)
    print(f'\n写入: {out}')
    print(f'  sha256(before) = {sha256(a.appso)}')
    print(f'  sha256(after)  = {sha256(out)}')
    print(f'  size {os.path.getsize(a.appso)} -> {os.path.getsize(out)}')


if __name__ == '__main__':
    main()
