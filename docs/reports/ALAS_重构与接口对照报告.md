# ALAS 轻量化前端重构与接口对照报告

## 现象

原版 AzurLaneAutoScript WebUI 基于 PyWebIO Server-Driven UI 运行，存在以下核心问题：
1. 长时间运行后日志容器 DOM 节点持续增长且高频日志无节流推送，导致滚动掉帧与内存膨胀。
2. 切换实例或任务菜单时需在 Python 端重建整页组件树并通过 WebSocket 全量传输，响应迟缓。
3. UI 渲染与 Python 业务逻辑耦合在 `module/webui/app.py` 与 `module/webui/widgets.py` 中，移动端适配与现代前端交互受限。

## 根因（附文件:行实测证据）

- **PyWebIO RPC 与全量组件重建**：`ref/AzurLaneAutoScript/module/webui/fastapi.py` 通过 `webio_routes` 暴露 `/index` 与 `/manage` 会话；切换任务菜单时 `ref/AzurLaneAutoScript/module/webui/app.py` 需动态遍历 `menu.json` / `args.json` 重构组件树并下发 DOM 指令。
- **日志同步裁剪与无批处理渲染**：`ref/AzurLaneAutoScript/module/webui/process_manager.py` 将 rich `ConsoleRenderable` 与退出 sentinel 文本写入 `State.manager.Queue()`，并在 `renderables` 达到上限（400 条裁剪 80 条）时做列表切片；旧版前端逐条向 DOM 插入节点。
- **表单与保存语义契约**：`ref/AzurLaneAutoScript/module/webui/app.py:315-380` 决定 `display: hide/disabled`、`option_{server}` 覆盖、`GemsFarming.Campaign.Event` 单选项跳过、`select` 单选项命中 `option_bold` 降级为 `state`，以及 `pin` 下划线命名（`{task}_{group}_{arg}`）与点号路径（`{task}.{group}.{arg}`）；`ref/AzurLaneAutoScript/module/config/config_updater.py:823-836` 定义 `save_callback` 对 `Emotion.*.Value` 自动联动更新 `*Record` 时间戳。

## 已实施

1. **后端零侵入 API 适配层（Python Starlette / FastAPI）**：
   - [backend/log_hub.py](file:///D:/Dev/ALAS-RF/backend/log_hub.py)：实现 `LogHub`，以 `collections.deque(maxlen=1000)` 维护后端环形缓冲，按 50ms 微批间隔向 `/ws/instances/{name}` 广播 JSON 增量帧与 `ProcessManager.state`（1/2/3/4）。
   - [backend/api_lite.py](file:///D:/Dev/ALAS-RF/backend/api_lite.py)：实现 `/api/instances`、`POST /api/instances/{name}/start|stop`、`/api/meta/schema?lang=...`（强 `ETag` + `304`）、`GET/PATCH /api/instances/{name}/config`（含 `valuetype` 解析、`validate` 正则/datetime 校验、`*un` 31 天清理、`save_callback` 联动）、`/api/instances/{name}/scheduler`、`/api/updater`、`/api/auth/verify` 与静态资源托管。
   - [backend/README.md](file:///D:/Dev/ALAS-RF/backend/README.md)：提供 `gui.py --ui=lite` 挂载说明。

2. **轻量化前端（Vite + Vue 3 + TypeScript + Tailwind CSS v4 + `@tanstack/vue-virtual`）**：
   - **应用骨架与主题/国际化**：[index.html](file:///D:/Dev/ALAS-RF/index.html)、[src/styles/main.css](file:///D:/Dev/ALAS-RF/src/styles/main.css)、[src/composables/useTheme.ts](file:///D:/Dev/ALAS-RF/src/composables/useTheme.ts)、[src/App.vue](file:///D:/Dev/ALAS-RF/src/App.vue)、[public/manifest.webmanifest](file:///D:/Dev/ALAS-RF/public/manifest.webmanifest)（三态外观主题 + FOUC 预防、PWA 移动端底部 Tab 切换、密码锁与 Toast 通知）。
   - **高性能日志终端**：[src/composables/useLogStream.ts](file:///D:/Dev/ALAS-RF/src/composables/useLogStream.ts) 与 [src/components/LogTerminal.vue](file:///D:/Dev/ALAS-RF/src/components/LogTerminal.vue)（`@tanstack/vue-virtual` 虚拟滚动、默认 5,000 行环形缓冲、`pendingLogs` + `requestAnimationFrame` + `shallowRef` 批量刷入、`< 20px` 智能自动滚动与“回到底部 +N”浮标、级别过滤与关键字高亮、`.txt` 导出）。
   - **Schema 驱动表单与调度/实例管理**：[src/utils/schemaHelpers.ts](file:///D:/Dev/ALAS-RF/src/utils/schemaHelpers.ts)、[src/components/SchemaField.vue](file:///D:/Dev/ALAS-RF/src/components/SchemaField.vue)、[src/components/SchemaTaskForm.vue](file:///D:/Dev/ALAS-RF/src/components/SchemaTaskForm.vue)（完整覆盖 `input`/`select`/`state`/`lock`/`datetime`/`textarea`/`checkbox`/`storage`/`stored` 9 类控件与 300ms 防抖 `PATCH`）；[src/components/SchedulerOverview.vue](file:///D:/Dev/ALAS-RF/src/components/SchedulerOverview.vue)（可见性感知轮询 + Running/Pending/Waiting 三栏调度视图）；[src/components/InstanceManageView.vue](file:///D:/Dev/ALAS-RF/src/components/InstanceManageView.vue) 与 [src/components/HomeAndDevelopView.vue](file:///D:/Dev/ALAS-RF/src/components/HomeAndDevelopView.vue)。

3. **本地 Node/Vite 联调桥接与测试**：
   - [server/alasBridgePlugin.ts](file:///D:/Dev/ALAS-RF/server/alasBridgePlugin.ts)：直读 `ref/AzurLaneAutoScript` 真实 `menu.json`、`args.json`、`i18n/*.json` 与 `template.json`，提供完整 `/api/*` 与 `/ws/instances/:name` 服务及 5,000 行压测端点。
   - [src/utils/schemaHelpers.test.ts](file:///D:/Dev/ALAS-RF/src/utils/schemaHelpers.test.ts) 与 [src/composables/useLogStream.test.ts](file:///D:/Dev/ALAS-RF/src/composables/useLogStream.test.ts)。

## 待执行

- 在连接真实模拟器与完整 ALAS 核心进程时，需按 [backend/README.md](file:///D:/Dev/ALAS-RF/backend/README.md) 将 `dist/` 复制至原版 ALAS 仓库并在 `gui.py` / `module/webui/app.py` 挂载 `--ui=lite` 路由后实测 `ProcessManager` 子进程与 OCR/ADB 启停。
- 当前工作区文件尚未提交至 Git 分支 `feat/alas-frontend-refactor`，如需提交请确认后执行 `git add` 与 `git commit`。
- 临时联调脚本 [tmp/smoke-verify.mjs](file:///D:/Dev/ALAS-RF/tmp/smoke-verify.mjs)、[tmp/py-uvicorn-smoke.py](file:///D:/Dev/ALAS-RF/tmp/py-uvicorn-smoke.py) 与临时实例目录位于 `tmp/`（已在 `.gitignore` 忽略），如需清理请确认。

## 验证

- **类型检查（`npm run typecheck`）**：通过（0 errors）。
- **前端单元与 Schema 集成测试（`npm test`）**：`src/utils/schemaHelpers.test.ts`（4 tests）与 `src/composables/useLogStream.test.ts`（3 tests，含全量解析真实 `ref/AzurLaneAutoScript/module/config/argument/menu.json`、`args.json`、`zh-CN.json`）共 2 个测试文件、7 项测试全部通过。
- **生产构建与包体积（`npm run build`）**：通过，Gzip 总体积 **62.45 kB**（远低于 150KB ~ 300KB 目标）：
  - `dist/index.html`: 1.08 kB（gzip: 0.57 kB）
  - `dist/assets/index-BDc5pTGA.css`: 30.02 kB（gzip: 6.75 kB）
  - `dist/assets/index-BXD_Lknt.js`: 55.08 kB（gzip: 17.04 kB）
  - `dist/assets/vendor-B0fP3Qpe.js`: 107.50 kB（gzip: 38.09 kB）
- **Node 预览服务端到端冒烟验证（`node tmp/smoke-verify.mjs`）**：通过（`SMOKE_OK receivedLogs=5000 etag="b5461b6e341fc02a"`）。
- **Python 后端适配层测试（`D:\conda\envs\Agent\python.exe -m pytest backend/test_api_lite.py -v`）**：3 项测试全部通过（`LogHub` rich 渲染与 400/80 裁剪对齐、全量 REST/ETag/`PATCH`/`save_callback`/WebSocket 帧推送、`401` 鉴权守卫），同时修复了 [backend/api_lite.py](file:///D:/Dev/ALAS-RF/backend/api_lite.py) 中 Starlette 1.7.0 移除 `on_startup`/`on_shutdown` 参数的问题（已改用 `lifespan` 上下文管理器）。
- **Python Uvicorn 实服务联调冒烟（`D:\conda\envs\Agent\python.exe tmp/py-uvicorn-smoke.py`）**：通过（`PY_UVICORN_SMOKE_OK etag="5f28ce62529f32fc"`），实测 Uvicorn 0.54.0 + Starlette 1.7.0 + WebSockets 13.1 托管 `dist/` SPA 与真实 ALAS Schema 全链路可用。
