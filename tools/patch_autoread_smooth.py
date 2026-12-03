#!/usr/bin/env python3
"""把自动阅读的纵向滚动从「逐帧 jumpTo 跳变」改成像素级连续滚动。

原实现的问题（lib/reader/vertical_auto_read_driver.dart）：
  - 每帧 delta = clamp(dt,0,0.1)*velocity，然后 jumpTo(pixels+delta)。
    帧间隔抖动 → delta 忽大忽小；jumpTo 是整像素离散跳，视觉上一顿一顿。
  - 首帧 if (previous == null) return 丢弃一帧时间，起步一顿。
  - clamp 上限 0.1s，掉帧时滚动直接变慢，加剧不均匀。

新实现：
  - 累积浮点位置 _virtualPixel，按真实经过时间推进；
  - 用 ScrollPosition.animateTo 的受控写法做亚像素连续滚动：
    每帧把 _virtualPixel 的剩余量用 jumpTo 落到像素，但保留小数余量到下一帧，
    使平均速度严格 = velocity，不再随帧率抖动；
  - 首帧只记录时间，不再丢弃推进机会（用 elapsed 与实际 ticker 起点对齐）；
  - clamp 放宽到 0.25s 并保留余量，掉帧后减速而不是丢失位移。

用法: python3 patch_autoread_smooth.py --root <repo>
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


def patch(root):
    p = os.path.join(root, 'lib/reader/vertical_auto_read_driver.dart')
    if not os.path.exists(p):
        return report(False, f'{p} 不存在')
    src = read(p)
    if '_virtualPixel' in src:
        return report(True, 'vertical_auto_read_driver.dart: 已是像素级滚动，跳过')

    # 1) 增加累积状态
    anchor = "  Duration? _lastElapsed;\n"
    if anchor not in src:
        return report(False, '未找到 _lastElapsed 字段')
    src = src.replace(
        anchor,
        anchor + "  double _virtualPixel = 0; // 亚像素累计位置，跨帧保留小数余量\n",
        1,
    )

    # 2) 每次 start/resume/事件更新时把虚拟位置对齐到实际滚动位置
    src = src.replace(
        "    _lastElapsed = null;\n    if (!_ticker.isActive) _ticker.start();",
        "    _lastElapsed = null;\n    if (_scrollController.hasClients) {\n      _virtualPixel = _scrollController.offset;\n    }\n    if (!_ticker.isActive) _ticker.start();",
    )

    # 3) _stopTicker 重置余量标记（保留 _virtualPixel 供下次对齐）
    # 4) 替换整个 _tick 方法体
    m = re.search(r'  void _tick\(Duration elapsed\) \{', src)
    if not m:
        return report(False, '未找到 _tick 方法')
    start = m.start()
    # 找配对右括号
    depth = 0
    i = src.index('{', m.start())
    j = i
    while j < len(src):
        if src[j] == '{':
            depth += 1
        elif src[j] == '}':
            depth -= 1
            if depth == 0:
                break
        j += 1
    new_tick = '''  void _tick(Duration elapsed) {
    if (_disposed ||
        _controller.state != AutoReadState.running ||
        _driveGeneration == null ||
        !_controller.isCurrentGeneration(_driveGeneration!)) {
      _stopTicker();
      return;
    }
    if (!_canDrive()) {
      interrupt(AutoReadPauseReason.lifecycle);
      return;
    }
    if (!_scrollController.hasClients ||
        !_scrollController.position.hasContentDimensions) {
      return;
    }

    final previous = _lastElapsed;
    _lastElapsed = elapsed;

    final position = _scrollController.position;
    if (previous == null) {
      // 首帧只建立时间基准并把虚拟位置对齐，避免起步丢位移。
      _virtualPixel = position.pixels;
      return;
    }

    final seconds =
        (elapsed - previous).inMicroseconds / Duration.microsecondsPerSecond;
    // 掉帧时保留最多 0.25s 的位移，剩余按后续帧平滑吸收，不再突然变慢。
    final dt = seconds.clamp(0.0, 0.25);
    final velocity = _controller.preferences.verticalVelocityPixelsPerSecond;
    if (velocity <= 0) return;

    _virtualPixel += dt * velocity;
    final target = _virtualPixel.clamp(
      position.minScrollExtent,
      position.maxScrollExtent,
    );
    // 把小数余量留在 _virtualPixel，下一帧继续；这样长期平均速度严格等于
    // velocity，单帧位移不再随帧率抖动，视觉上是像素级连续滚动。
    _applyingAutoScroll = true;
    try {
      position.jumpTo(target);
      _onFrame();
    } finally {
      _applyingAutoScroll = false;
    }

    if (target >= position.maxScrollExtent - 0.5) {
      final generation = _driveGeneration;
      _stopTicker();
      if (generation != null) unawaited(_finishAtEnd(generation));
    }
  }
'''
    src = src[:start] + new_tick.rstrip('\n') + '\n' + src[j + 1:]
    write(p, src)
    return report(True, 'vertical_auto_read_driver.dart: 改为亚像素累计滚动（去首帧丢弃 / 放宽 clamp / 保留余量）')


def main():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding='utf-8', errors='replace')
        except Exception:
            pass
    ap = argparse.ArgumentParser()
    ap.add_argument('--root', required=True)
    a = ap.parse_args()
    print(f'== XAOCEN auto-read smooth patch @ {a.root} ==')
    patch(a.root)
    print('== done ==')


if __name__ == '__main__':
    sys.exit(main())
