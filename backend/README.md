# ALAS 轻量化后端适配层接入说明

`backend/api_lite.py` 与 `backend/log_hub.py` 遵循 `alas.md` 的零侵入适配方案：

1. 将前端构建产物 `dist/` 放置在 ALAS 根目录下的 `webui/dist`（或传入 `dist_dir`）。
2. 在 `gui.py` 解析命令行参数时新增 `--ui`（`classic` / `lite`，默认灰度可设 `classic`）：
   - `parser.add_argument("--ui", type=str, default="classic", help="UI mode: classic or lite")`
3. 在 `module/webui/app.py` 的 `app()` 工厂中，当启用 `lite` 模式时挂载 `create_lite_app(...)`，复用：
   - `ProcessManager.get_manager`
   - `AzurLaneConfig` / `ConfigUpdater`
   - `updater` 与 `State`
   - `alas_instance` / `alas_template` / `filepath_*` / `read_file` / `write_file`
4. `LogHub` 通过 `collections.deque(maxlen=1000)` 维护环形缓冲，并按 `50ms` 微批间隔将日志增量与 `ProcessManager.state` 推送至 `/ws/instances/{name}`。
