# XAOCEN Reader — Shell-Only（只保留 书架 / 我的）

Windows 版改造：把一级导航裁掉「首页 / 发现 / 订阅」，只保留「书架 / 我的」，
并对 IndexedStack 加 TickerMode 提升流畅度。**仓库放原始源码，补丁由 CI 现场打。**

## 补丁内容（CI 里由 tools/patch_shell.py 执行）

| 文件 | 改动 |
|---|---|
| `lib/app/app_shell_contract.dart` | `AppShellLayout.destinations` 只保留 `书架` / `我的` |
| `lib/app/app_shell_page.dart` | `IndexedStack` 子页面裁到 2 个并包 `TickerMode(enabled: i == _selectedIndex)`；删除 `_HomeSurface` 与失效的 `_openHistoryEntry` |
| `lib/app/router.dart` | 摘除 `/feeds`、`/web-books` 路由与对应 import |
| `test/unit/app_shell_contract_test.dart` | 断言改为 `['书架','我的']` / `hasLength(2)` |
| `test/widget/app_shell_page_test.dart` | 移除「首页」断言 |

## 本地复现

```bash
python tools/patch_shell.py --root . --keep shelf,mine --drop-routes --perf
python tools/patch_tests.py  --root . --keep shelf,mine
```

`--keep` 支持 ASCII 别名：`shelf`=书架、`mine`=我的、`home`=首页、`discover`=发现、`subscribe`=订阅。
脚本幂等，重复执行安全。

## CI

`.github/workflows/build-windows.yml`（`windows-2022`）：
手动装 Flutter **3.44.7**（= Dart 3.12.2，匹配 `environment.sdk: ^3.12.2`，且与
`windows_engine_patches/pinned_engine_revision.txt` 锁定的引擎 revision 同版本）→
`patch_shell.py` → `flutter pub get` → `flutter build windows --release --split-debug-info=build/symbols`
→ `audit_appso.py --expect-absent-b64`（校验 首页/发现/订阅 已从 AOT 快照消失）
→ 上传 `xaocen-reader-windows-x64`。

## 附带修复：仓库二进制资源被 UTF-8 重新编码损坏

公开树里 `assets/branding/*.png|ico`、`assets/shortcuts/xc-jpkjjsyt.png`、
`android/.../ic_launcher*.png` 全部被以 UTF-8 读写过，PNG 头 `89 50 4E 47` 被替换成
`EF BF BD`（U+FFFD），导致 `RC2176: old DIB in resources/app_icon.ico`（Windows 资源编译失败）。
已用线上 r25 产物（`data/flutter_assets/`）与 APK 中的原始资源替换回真二进制。

## 工具

- `tools/patch_shell.py` —— 一级导航裁剪 / 路由摘除 / TickerMode / 权益状态直通（`--entitlement-bypass`），幂等
- `tools/patch_tests.py` —— 同步修正受影响的测试断言，幂等
- `tools/audit_appso.py` —— Dart AOT 快照静态审计 + `--expect-absent` / `--expect-absent-b64` 产物校验
- `tools/patch_appso_strings.py` —— `data/app.so` 等长字符串改写（唯一安全的二进制直改方式）
- `tools/snapshot_objects.py` —— Dart 快照对象解析核心
