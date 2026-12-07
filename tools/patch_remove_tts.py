#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""XAOCEN Reader —— 删除朗读（TTS）功能补丁（幂等）。

目标：彻底移除朗读功能，包括第三方语音插件与产物里的
flutter_tts_plugin.dll，同时不影响 AutoRead、书签、进度等其它阅读能力。

实现策略（按耦合度从低到高）：
  1. 删除第三方插件 third_party/flutter_tts/ 与 pubspec 依赖
     -> 产物不再包含 flutter_tts_plugin.dll，语音引擎不再存在。
  2. 把 FlutterTtsEngine 换成 DisabledTtsEngine（null-object）
     -> TtsReadingController 与 AutoRead 的 handoff 逻辑一行不动，
        但引擎永远不朗读；TtsReadingState 恒为 idle。
  3. UI 入口不再传入 onTts / onTtsSettings
     -> reader_chrome 的「朗读」按钮由 `if (onTts != null)` 控制，
        不传即完全不渲染；自动化浮层的朗读按钮同理。
  4. 删除 TTS 偏好设置链路（tts_preferences.dart / repository / provider /
     ReaderLaunchContext 的 ttsPreferencesRepository 参数与 4 处调用点）。
     偏好原本存在 app_settings 的 KV 行里，删代码不影响 DB schema。

不做的事：不动 AutoRead、不动阅读器排版/定位/进度语义、不改 DB schema 版本。
"""

import os
import re
import shutil
import sys


def report(ok, msg):
    print(("  [ok]   " if ok else "  [skip] ") + msg)
    return ok


def read_text(path):
    with open(path, "r", encoding="utf-8") as handle:
        return handle.read()


def write_text(path, content):
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(content)


# ------------------------------------------------------------ P1 移除第三方插件
def patch_remove_plugin(root):
    """删除 third_party/flutter_tts 与 pubspec 里的 flutter_tts 依赖。"""
    results = []

    # 1a) 删除第三方插件目录
    plugin_dir = os.path.join(root, "third_party", "flutter_tts")
    if os.path.isdir(plugin_dir):
        shutil.rmtree(plugin_dir)
        results.append(report(True, "已删除 third_party/flutter_tts/"))
    else:
        results.append(report(True, "third_party/flutter_tts/ 已不存在"))

    # 1b) pubspec.yaml：移除依赖与 dependency_overrides
    pubspec = os.path.join(root, "pubspec.yaml")
    if os.path.exists(pubspec):
        src = read_text(pubspec)
        if "flutter_tts" in src:
            lines = src.splitlines()
            out = []
            skip_override_block = False
            for line in lines:
                if skip_override_block:
                    # dependency_overrides 下的 flutter_tts 两行缩进块
                    if line.strip() == "" or line.startswith("    ") or line.startswith("  "):
                        if line.strip() == "flutter_tts:" or line.startswith("    "):
                            continue
                    skip_override_block = False
                if line.strip() == "flutter_tts:" and line.startswith("  "):
                    # dependency_overrides 下的条目：连同其缩进子行一起跳过
                    skip_override_block = True
                    continue
                if line.strip().startswith("flutter_tts:"):
                    continue
                out.append(line)
            src = "\n".join(out) + "\n"
            # 清掉可能留下的空 dependency_overrides 段
            src = re.sub(
                r"\ndependency_overrides:\n(?=\n)",
                "\n",
                src,
            )
            write_text(pubspec, src)
            results.append(report(True, "pubspec.yaml 已移除 flutter_tts 依赖"))
        else:
            results.append(report(True, "pubspec.yaml 已无 flutter_tts 依赖"))

    # 1c) pubspec.lock 里的 flutter_tts 条目（YAML 块：2 空格缩进的键 +
    #     其下更深缩进的子项），按行删除整块。
    lock = os.path.join(root, "pubspec.lock")
    if os.path.exists(lock):
        src = read_text(lock)
        if "flutter_tts" in src:
            lines = src.splitlines()
            out = []
            i = 0
            removed = False
            while i < len(lines):
                line = lines[i]
                if line.startswith("  flutter_tts:"):
                    removed = True
                    i += 1
                    # 跳过该块的所有更深缩进的子项
                    while i < len(lines) and (
                        lines[i].startswith("    ") or lines[i].strip() == ""
                    ):
                        # 空行后如果下一行不是更深缩进，说明块结束
                        if lines[i].strip() == "":
                            j = i + 1
                            while j < len(lines) and lines[j].strip() == "":
                                j += 1
                            if j < len(lines) and lines[j].startswith("    "):
                                i = j
                                continue
                            break
                        i += 1
                    continue
                out.append(line)
                i += 1
            src = "\n".join(out) + "\n"
            write_text(lock, src)
            results.append(
                report(
                    not ("flutter_tts" in src),
                    "pubspec.lock 已移除 flutter_tts 条目",
                )
            )
        else:
            results.append(report(True, "pubspec.lock 已无 flutter_tts 条目"))

    # 1d) Windows 生成文件：显式移除 flutter_tts 条目。
    #     flutter build windows 会通过 injectPlugins 重新生成这两个文件，
    #     这里再清一遍是为了避免缓存或工具版本差异导致残留。
    registrant = os.path.join(
        root, "windows", "flutter", "generated_plugin_registrant.cc"
    )
    if os.path.exists(registrant):
        src = read_text(registrant)
        if "flutter_tts" in src:
            src = re.sub(
                r"#include <flutter_tts/flutter_tts_plugin\.h>\n",
                "",
                src,
            )
            src = re.sub(
                r"\s*FlutterTtsPluginRegisterWithRegistrar\(\s*"
                r"registry->GetRegistrarForPlugin\(\"FlutterTtsPlugin\"\)\);\n",
                "\n",
                src,
            )
            write_text(registrant, src)
            results.append(
                report(
                    not ("flutter_tts" in src),
                    "generated_plugin_registrant.cc 已移除 flutter_tts",
                )
            )
        else:
            results.append(report(True, "generated_plugin_registrant.cc 已无 flutter_tts"))

    plugins_cmake = os.path.join(
        root, "windows", "flutter", "generated_plugins.cmake"
    )
    if os.path.exists(plugins_cmake):
        src = read_text(plugins_cmake)
        if "flutter_tts" in src:
            src = re.sub(r"\n  flutter_tts\n", "\n", src)
            write_text(plugins_cmake, src)
            results.append(
                report(
                    not ("flutter_tts" in src),
                    "generated_plugins.cmake 已移除 flutter_tts",
                )
            )
        else:
            results.append(report(True, "generated_plugins.cmake 已无 flutter_tts"))

    return all(results)
# ------------------------------------------------- P2 语音引擎换成 null-object
def patch_disable_engine(root):
    """把 FlutterTtsEngine 换成 DisabledTtsEngine，彻底去掉 flutter_tts 依赖。"""
    path = os.path.join(root, "lib", "domain", "reader", "tts_reading_controller.dart")
    if not os.path.exists(path):
        return report(False, "tts_reading_controller.dart 不存在")

    src = read_text(path)
    if "DisabledTtsEngine" in src:
        return report(True, "语音引擎已替换为 DisabledTtsEngine")

    # 删除 flutter_tts 的 import
    src = re.sub(r"import 'package:flutter_tts/flutter_tts\.dart';\n", "", src)

    # 找到 FlutterTtsEngine 类的起止，替换为 DisabledTtsEngine
    start = src.find("final class FlutterTtsEngine implements TtsEngine, TtsAudioFocusAware {")
    if start < 0:
        return report(False, "未找到 FlutterTtsEngine 类")
    # 类体结束：下一个顶层 "final class TtsReadingController"
    end = src.find("final class TtsReadingController extends ChangeNotifier {")
    if end < 0 or end < start:
        return report(False, "未找到 TtsReadingController 类")

    replacement = '''/// 朗读功能已移除：引擎为空实现，永远不产生语音。
///
/// 保留这个类是为了让 [TtsReadingController] 与 AutoRead 之间既有的
/// handoff 逻辑保持原样、不需要连带重写；朗读入口已经不再暴露给用户。
final class DisabledTtsEngine implements TtsEngine, TtsAudioFocusAware {
  DisabledTtsEngine({TtsAudioFocusAware? backgroundSession})
    : _backgroundSession = backgroundSession ?? AndroidTtsBackgroundSession();

  final TtsAudioFocusAware _backgroundSession;
  VoidCallback? _onComplete;
  ValueChanged<Object?>? _onError;
  ValueChanged<TtsSpeechProgress>? _onProgress;

  @override
  void setOnComplete(VoidCallback callback) => _onComplete = callback;

  @override
  void setOnError(ValueChanged<Object?> callback) => _onError = callback;

  @override
  void setOnProgress(ValueChanged<TtsSpeechProgress> callback) =>
      _onProgress = callback;

  @override
  Future<void> speak(String text) async {
    // 朗读已移除：不发声，直接报告不可用并结束当前段。
    if (_onError != null) _onError!.call('朗读功能已移除');
    if (_onComplete != null) _onComplete!.call();
  }

  @override
  Future<void> pause() async {}

  @override
  Future<void> resume(String text) async {
    // 朗读已移除：恢复时报告不可用并结束当前段。
    if (_onError != null) _onError!.call('朗读功能已移除');
    if (_onComplete != null) _onComplete!.call();
  }

  @override
  Future<void> stop() async {}

  @override
  Future<void> setRate(double rate) async {
    // 朗读已移除：没有正在朗读的段需要汇报进度。
    if (_onProgress != null) {
      _onProgress!(const TtsSpeechProgress(start: 0, end: 0));
    }
  }

  @override
  Future<List<TtsVoice>> voices() async => const <TtsVoice>[];

  @override
  Future<void> setVoice(TtsVoice voice) async {}

  @override
  Future<void> dispose() async {
    _onComplete = null;
    _onError = null;
    _onProgress = null;
  }

  @override
  void setOnAudioFocusLost(VoidCallback callback) {}

  @override
  void setOnAudioFocusGained(VoidCallback callback) {}

  @override
  void setOnMediaCommand(ValueChanged<String> callback) {}

  @override
  Future<void> startBackgroundSession() async {}

  @override
  Future<void> stopBackgroundSession() async {}

  @override
  Future<void> disposeBackgroundSession() async {
    // 释放后台会话（若曾被创建）。
    await _backgroundSession.disposeBackgroundSession();
  }

  @override
  Future<void> updateMediaPlaybackState(String state) async {}
}

'''

    src = src[:start] + replacement + src[end:]

    # controller 默认 engine 改为 DisabledTtsEngine
    src = src.replace(
        "_engine = engine ?? FlutterTtsEngine(),",
        "_engine = engine ?? DisabledTtsEngine(),",
        1,
    )

    write_text(path, src)
    return report(True, "语音引擎已替换为 DisabledTtsEngine（不再依赖 flutter_tts）")


# ------------------------------------------------------- P3 移除 UI 入口
def patch_remove_ui_entries(root):
    """reader_page 不再传入 onTts / onTtsSettings，朗读入口从 UI 消失。"""
    path = os.path.join(root, "lib", "reader", "reader_page.dart")
    if not os.path.exists(path):
        return report(False, "reader_page.dart 不存在")

    src = read_text(path)
    if "onTts: _startTtsFromHub," not in src and "onTts: _openTtsControls," not in src:
        return report(True, "朗读 UI 入口已移除")

    # 1) showReaderAutoHub 的参数
    src = src.replace("        onTts: _startTtsFromHub,\n", "")
    src = src.replace("        onTtsSettings: _openTtsControls,\n", "")
    # 2) ReaderChrome 的参数
    src = src.replace("                onTts: _openTtsControls,\n", "")

    # 3) 删除 _startTtsFromHub / _openTtsControls / 相关回调方法
    for method in (
        "_startTtsFromHub",
        "_pauseTtsFromOverlay",
        "_resumeTtsFromOverlay",
        "_stopTtsFromOverlay",
        "_openTtsControls",
        "_persistTtsPreferences",
        "_loadTtsPreferences",
        "_stopAutoReadForTtsHandoff",
    ):
        src = _remove_method(src, method)

    # 3b) _startAutoReadAfterTtsHandoff：朗读移除后不再需要等 TTS 停止，
    #     但必须保留 handoff generation 检查（AutoRead 的并发保护）。
    old_handoff = """  Future<void> _startAutoReadAfterTtsHandoff(int handoff) async {
    if (_ttsController.state != TtsReadingState.idle) {
      await _ttsController.stop();
    }
    if (!mounted || handoff != _automaticModeHandoffGeneration) return;
    // A fresh AutoRead session may only start after the previous automatic
    // mode has fully ended.  This prevents a delayed TTS stop callback from
    // racing a newly started driver.
    if (_ttsController.state != TtsReadingState.idle) return;
    if (_mode == ReaderMode.vertical) {
      startVerticalAutoRead();
    } else {
      startPagedAutoRead();
    }
    _scheduleAutoReadChromeHide();
  }"""
    new_handoff = """  Future<void> _startAutoReadAfterTtsHandoff(int handoff) async {
    // 朗读已移除，不再需要等待 TTS 停止；handoff generation 检查保留，
    // 它是 AutoRead 的并发保护（过期请求不得启动新的自动阅读会话）。
    if (!mounted || handoff != _automaticModeHandoffGeneration) return;
    if (_mode == ReaderMode.vertical) {
      startVerticalAutoRead();
    } else {
      startPagedAutoRead();
    }
    _scheduleAutoReadChromeHide();
  }"""
    if old_handoff in src:
        src = src.replace(old_handoff, new_handoff, 1)
    else:
        # 兜底：整方法替换
        src = _replace_method(
            src,
            "_startAutoReadAfterTtsHandoff",
            new_handoff,
        )

    # 4) 删除残留的调用点：
    #    - _loadTtsPreferences() 的调用
    src = re.sub(r"\n[ \t]*await _loadTtsPreferences\(\);", "", src)
    #    - refreshed.ttsPreferencesRepository 参数
    src = re.sub(
        r"\n[ \t]*ttsPreferencesRepository:\s*refreshed\.ttsPreferencesRepository,",
        "",
        src,
    )
    #    - overlay 的 TTS 回调
    src = re.sub(r"\n[ \t]*onPauseTts:\s*_pauseTtsFromOverlay,", "", src)
    src = re.sub(r"\n[ \t]*onResumeTts:\s*_resumeTtsFromOverlay,", "", src)
    src = re.sub(r"\n[ \t]*onStopTts:\s*_stopTtsFromOverlay,", "", src)
    #    - ttsSpeechRate（overlay 上显示语速，朗读已移除）
    src = re.sub(r"\n[ \t]*ttsSpeechRate:\s*_ttsController\.speechRate,", "", src)

    write_text(path, src)
    return report(True, "reader_page 的朗读 UI 入口已移除")


def _remove_method(src, name):
    """删除 `void name(...)` / `Future<void> name(...)` 这样的顶层方法体。"""
    pattern = re.compile(
        r"\n  (?:Future<void>|void|int|bool)\s+" + re.escape(name) + r"\s*\([^)]*\)\s*(?:async\s*)?\{"
    )
    match = pattern.search(src)
    if not match:
        return src
    # 从匹配起点开始做括号配平
    i = match.end() - 1  # 指向 '{'
    depth = 0
    while i < len(src):
        if src[i] == "{":
            depth += 1
        elif src[i] == "}":
            depth -= 1
            if depth == 0:
                # 删到闭合大括号，并吃掉后面的换行
                end = i + 1
                while end < len(src) and src[end] in "\r\n":
                    end += 1
                return src[: match.start()] + "\n" + src[end:]
        i += 1
    return src


# ------------------------------------------------- P4 删除 TTS 偏好链路
def patch_remove_tts_preferences(root):
    """删除 TTS 偏好模型、仓储、provider 与所有调用点参数。"""
    results = []

    # 4a) 删除文件
    for rel in (
        ("lib", "domain", "reader", "tts_preferences.dart"),
        ("lib", "data", "repositories", "tts_preferences_repository.dart"),
    ):
        path = os.path.join(root, *rel)
        if os.path.exists(path):
            os.remove(path)
            results.append(report(True, "已删除 %s" % "/".join(rel)))
        else:
            results.append(report(True, "%s 已不存在" % "/".join(rel)))

    # 4b) providers.dart：删 import 与 provider
    providers = os.path.join(root, "lib", "app", "providers.dart")
    if os.path.exists(providers):
        src = read_text(providers)
        src = re.sub(
            r"import '\.\./data/repositories/tts_preferences_repository\.dart';\n",
            "",
            src,
        )
        src = re.sub(
            r"\nfinal ttsPreferencesRepositoryProvider = Provider<TtsPreferencesRepository>\(\([^)]*\)\s*\{[^}]*\}\);\n",
            "\n",
            src,
            flags=re.S,
        )
        write_text(providers, src)
        results.append(report(True, "providers.dart 已移除 TTS provider"))

    # 4c) ReaderLaunchContext：移除 ttsPreferencesRepository 参数
    reader = os.path.join(root, "lib", "reader", "reader_page.dart")
    if os.path.exists(reader):
        src = read_text(reader)
        src = src.replace("    this.ttsPreferencesRepository,\n", "")
        src = re.sub(
            r"\n  final TtsPreferencesRepository\? ttsPreferencesRepository;",
            "",
            src,
        )
        src = re.sub(
            r"import '\.\./data/repositories/tts_preferences_repository\.dart';\n",
            "",
            src,
        )
        src = re.sub(
            r"import '\.\./domain/reader/tts_preferences\.dart';\n",
            "",
            src,
        )
        write_text(reader, src)
        results.append(report(True, "ReaderLaunchContext 已移除 TTS 偏好参数"))

    # 4d) 4 个调用点：ttsPreferencesRepository: ...
    for rel in (
        ("lib", "app", "app_shell_page.dart"),
        ("lib", "app", "library_page.dart"),
        ("lib", "app", "reading_history_page.dart"),
    ):
        path = os.path.join(root, *rel)
        if not os.path.exists(path):
            continue
        src = read_text(path)
        before = src
        src = re.sub(
            r"\n[ \t]*ttsPreferencesRepository:\s*ref\.read\(ttsPreferencesRepositoryProvider\),",
            "",
            src,
        )
        if src != before:
            write_text(path, src)
            results.append(report(True, "%s 已移除 TTS 偏好参数" % "/".join(rel)))

    return all(results)


# ------------------------------------------ P5 删除 TTS 控件浮层与测试
def patch_remove_tts_controls_and_tests(root):
    """删除朗读控件浮层与相关测试文件。"""
    results = []

    controls = os.path.join(root, "lib", "reader", "tts_controls.dart")
    if os.path.exists(controls):
        os.remove(controls)
        results.append(report(True, "已删除 lib/reader/tts_controls.dart"))
    else:
        results.append(report(True, "tts_controls.dart 已不存在"))

    # reader_page 的 import
    reader = os.path.join(root, "lib", "reader", "reader_page.dart")
    if os.path.exists(reader):
        src = read_text(reader)
        src = re.sub(r"import 'tts_controls\.dart';\n", "", src)
        write_text(reader, src)
        results.append(report(True, "reader_page.dart 已移除 tts_controls import"))

    # 测试文件
    for rel in (
        ("test", "unit", "tts_preferences_repository_test.dart"),
        ("test", "unit", "tts_reading_controller_test.dart"),
        ("test", "widget", "reader_tts_ui_test.dart"),
    ):
        path = os.path.join(root, *rel)
        if os.path.exists(path):
            os.remove(path)
            results.append(report(True, "已删除 %s" % "/".join(rel)))

    return all(results)


def _replace_method(src, name, replacement):
    """把 `name` 方法整体替换为 replacement（保留缩进风格）。"""
    pattern = re.compile(
        r"\n  (?:Future<void>|void|int|bool)\s+" + re.escape(name) + r"\s*\([^)]*\)\s*(?:async\s*)?\{"
    )
    match = pattern.search(src)
    if not match:
        return src
    i = match.end() - 1
    depth = 0
    while i < len(src):
        if src[i] == "{":
            depth += 1
        elif src[i] == "}":
            depth -= 1
            if depth == 0:
                end = i + 1
                while end < len(src) and src[end] in "\r\n":
                    end += 1
                return src[: match.start()] + "\n" + replacement + src[end:]
        i += 1
    return src


def main():
    root = os.getcwd()
    args = sys.argv[1:]
    if "--root" in args:
        idx = args.index("--root")
        if idx + 1 < len(args):
            root = args[idx + 1]
    elif args:
        root = args[0]
    print("== XAOCEN 朗读功能移除 @ %s ==" % root)
    results = [
        patch_remove_plugin(root),
        patch_disable_engine(root),
        patch_remove_ui_entries(root),
        patch_remove_tts_preferences(root),
        patch_remove_tts_controls_and_tests(root),
    ]
    print("== done (%d/%d 项) ==" % (sum(1 for r in results if r), len(results)))
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
