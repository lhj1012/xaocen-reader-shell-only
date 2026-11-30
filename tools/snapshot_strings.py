#!/usr/bin/env python3
"""Dart AOT (Flutter Windows data/app.so) snapshot string-table extractor.

Layout (validated on XAOCEN-Reader 5.0.1+5020-r25):
  string object = [tag:4][hash:4][length_raw:4][payload]
  length_raw == chars * 2  (Dart Smi tagging)
  OneByteString  -> payload is 1 byte/char (tag 0x0005e572)
  TwoByteString  -> payload is 2 byte/char UTF-16LE (tag 0x0005f272)
Object address used by pointers = payload_offset - 12 (file offset == vaddr).
"""
import struct, sys, json

ONE_BYTE_TAGS = {0x0005e572, 0x0005e572}
TWO_BYTE_TAGS = {0x0005f272}


def load(path):
    return open(path, 'rb').read()


def extract_strings(d, lo=0x340, hi=0x5be490):
    out = []
    i = lo
    while i + 12 <= hi:
        tag, hsh, rawlen = struct.unpack_from('<III', d, i)
        if tag in ONE_BYTE_TAGS:
            n = rawlen >> 1
            if 0 < n < 4096 and i + 12 + n <= hi:
                payload = d[i + 12:i + 12 + n]
                if all(0x20 <= b <= 0x7e or b == 0x09 for b in payload):
                    out.append((i, i + 12, payload.decode('ascii'), 'one'))
                    i += 12 + n
                    continue
        elif tag in TWO_BYTE_TAGS:
            n = rawlen >> 1
            if 0 < n < 4096 and i + 12 + 2 * n <= hi:
                payload = d[i + 12:i + 12 + 2 * n]
                try:
                    s = payload.decode('utf-16-le')
                except UnicodeDecodeError:
                    s = None
                if s is not None and all(0x20 <= ord(c) <= 0x7e or 0x4e00 <= ord(c) <= 0x9fff
                                         or ord(c) in (0x09, 0x0a, 0x3000, 0xff01) for c in s):
                    out.append((i, i + 12, s, 'two'))
                    i += 12 + 2 * n
                    continue
        i += 4
    return out


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else 'data/app.so'
    d = load(path)
    strs = extract_strings(d)
    by_text = {}
    for obj, payload, s, kind in strs:
        by_text.setdefault(s, []).append((obj, payload, kind))
    with open('snapshot_strings.json', 'w', encoding='utf-8') as f:
        json.dump([{'obj': hex(o), 'payload': hex(p), 'kind': k, 'text': s}
                   for o, p, s, k in strs], f, ensure_ascii=False, indent=1)
    print('strings:', len(strs), 'unique:', len(by_text))
    targets = ['首页', '发现', '订阅', '书架', '我的', '订阅授权', 'Reader 会员权益',
               '权益由 XAOCEN Account 服务端确认', '正在读取账号权益', '权益响应不是有效 JSON']
    for t in targets:
        for obj, payload, kind in by_text.get(t, []):
            print(f'{t!r:28s} obj={obj:#x} payload={payload:#x} kind={kind}')


if __name__ == '__main__':
    main()
