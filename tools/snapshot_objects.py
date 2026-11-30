#!/usr/bin/env python3
"""Locate Dart AOT heap objects and their references inside Flutter Windows app.so.

Validated layout for XAOCEN-Reader 5.0.1+5020-r25 (data/app.so, ELF):
  object header: [class_id:4][hash:4][length_raw:4][payload]
  length_raw == chars * 2  (Dart Smi encoding)
  payload = 1 byte/char (Latin1) or 2 byte/char (UTF-16LE)
  object address == file offset == ELF vaddr (sections are identity mapped)
"""
import struct, sys, json, re

CLASS_LO, CLASS_HI = 0x5e000, 0x60000


def find_objects(d, lo=0x340, hi=0x5be490):
    objs = []
    for i in range(lo, hi - 12, 4):
        cid = struct.unpack_from('<I', d, i)[0]
        if not (CLASS_LO <= cid <= CLASS_HI):
            continue
        rawlen = struct.unpack_from('<I', d, i + 8)[0]
        n = rawlen >> 1
        if not (0 < n < 2048):
            continue
        p = i + 16
        if p + n > hi:
            continue
        one = d[p:p + n]
        if all(0x20 <= b <= 0x7e or b == 0x09 for b in one):
            objs.append((i, p, one.decode('ascii'), 'one'))
            continue
        two = d[p:p + 2 * n]
        if p + 2 * n > hi:
            continue
        try:
            s = two.decode('utf-16-le')
        except UnicodeDecodeError:
            continue
        if all(0x20 <= ord(c) <= 0x7e or 0x3000 <= ord(c) <= 0x9fff or
               0xff01 <= ord(c) <= 0xffef or ord(c) in (0x09, 0x0a) for c in s):
            objs.append((i, p, s, 'two'))
    return objs


def refs_to(d, addr, lo=0x340, hi=0x5be490):
    pat = struct.pack('<Q', addr)
    return [m.start() for m in re.finditer(re.escape(pat), d[lo:hi])]


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else 'data/app.so'
    d = open(path, 'rb').read()
    objs = find_objects(d)
    print('objects found:', len(objs))
    by = {}
    for o, p, s, k in objs:
        by.setdefault(s, []).append((o, p, k))
    targets = sys.argv[2:] or ['首页', '发现', '订阅', '书架', '我的']
    for t in targets:
        for o, p, k in by.get(t, []):
            print(f'{t!r} obj={o:#x} payload={p:#x} kind={k}')
            for r in refs_to(d, o)[:12]:
                print(f'    ref@{r:#x} (ptr to {o:#x})')
            for r in refs_to(d, p)[:6]:
                print(f'    ref@{r:#x} (ptr to payload {p:#x})')
            for r in refs_to(d, o | 1)[:6]:
                print(f'    ref@{r:#x} (ptr tagged {o|1:#x})')


if __name__ == '__main__':
    main()
