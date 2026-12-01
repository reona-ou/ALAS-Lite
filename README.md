# ALAS-Lite (Frontend)

[AzurLaneAutoScript (ALAS)](https://github.com/LmeSzinc/AzurLaneAutoScript) 的轻量化前端重构版与 `.NET 10 + Edge WebView2` 原生桌面客户端。

在保持原版后端 API、配置字段、调度器与 Git 更新机制完全兼容的前提下，用 **Vue 3 + Tailwind CSS + `@tanstack/vue-virtual`** 替代臃肿的 PyWebIO / Electron 外壳，大幅降低内存占用并解决高分屏（125%/150%/200%）缩放模糊问题。

## Release 版本说明

在 GitHub Releases 提供两个版本，按需下载即可：

| 版本 | 压缩包 | 适用场景 | 包含内容 |
| :--- | :--- | :--- | :--- |
| **完整版 (Full)** | `ALAS-Lite-Full.zip` | **新电脑 / 空白目录开箱即用**（无需装 Python、Git、.NET 或原版 ALAS） | `AlasLite.exe`（自包含 .NET 10 + WebView2）+ 新前端/适配层 + 完整 ALAS 核心 + Python 3.7.6 `toolkit/`（已剔除旧 Electron `WebApp`） |
| **精简版 (Overlay)** | `ALAS-Lite-Overlay.zip` | **已有原版 AzurLaneAutoScript**（轻量覆盖升级） | `AlasLite.exe`（自包含 .NET 10 + WebView2）+ 新前端 + `backend/` + `schemas/`；不修改原 `config/`、`alas.py` 或 `toolkit/` |

> [!TIP]
> 直接下载解压到普通非临时文件夹后，双击 **`AlasLite.exe`** 即可启动桌面窗口；如需仅在浏览器中打开，可运行 **`AlasLiteWeb.bat`**。

## 主要特性

- **高性能虚拟化日志终端**：`@tanstack/vue-virtual` 虚拟列表 + 5,000 行前端环形缓冲 + 50ms 微批 WebSocket 推送 + 日志等级过滤/关键词高亮/智能吸底滚动。
- **全量 Schema 动态配置表单**：完全复用原版 `menu.json`、`args.json`、`i18n/*.json`，覆盖全部 ALAS 控件类型与 `option_{server}` 动态选项、`300ms` 防抖补丁保存与输入校验。
- **原生高分屏桌面壳（`.NET 10 WPF + WebView2`）**：`PerMonitorV2` DPI 感知、系统深色/浅色标题栏自适应、端口冲突自动探测、退出时托管清理后端进程树。
- **实例配置导入/导出与版本面板**：支持粘贴/选择原版 `alas.json` 覆盖或新建配置实例，并展示当前提交版本、更新摘要与最近 15 条上游推送历史。

## 目录结构

```text
src/                    Vue 3 + TypeScript + Vite 前端源码
backend/                Starlette + Uvicorn 轻量 API 适配层与 LogHub（兼容 Python 3.7+）
desktop/AlasLiteShell/  .NET 10 WPF + Edge WebView2 PerMonitorV2 原生桌面壳
scripts/                便携包与双发行版打包脚本 (package-portable.mjs)
docs/reports/           架构调研与排障报告
```

## 本地构建与开发

环境要求：`Node.js >= 20`、`.NET 10 SDK`、对应 Python 依赖（`starlette`、`uvicorn`、`websockets`、`rich`、`pyyaml`）。

```powershell
# 安装前端依赖并启动开发调试
npm install
npm run dev

# 类型检查与测试
npm run typecheck
npm test
pytest backend/test_api_lite.py -v

# 构建精简覆盖包 ALAS-Lite-Overlay.zip（需存在 ref/AzurLaneAutoScript 的 schema/i18n 文件）
npm run package:overlay

# 同时构建完整版与精简覆盖包（需同时备齐 ref/AzurLaneAutoScript 与 tmp/cache/alas_toolkit）
npm run package
```

## 开源致谢

- 上游核心项目：[LmeSzinc/AzurLaneAutoScript](https://github.com/LmeSzinc/AzurLaneAutoScript)
- 本项目遵循与上游一致的 [GNU General Public License v3.0](LICENSE)。
