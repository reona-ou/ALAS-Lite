# AGENTS.md — D:\Dev\ALAS-RF（ALAS 前端重构工作区）

> 本文档刻意高度压缩。信任以下事实、直接照约定路径与命令块操作，勿重复探测环境（省往返）；仅当要做写入/变更前，才重新核验相关对象。

## 0. 环境与边界一句话
本机=Windows PC（PowerShell / `pwsh`），时区 JST（Asia/Tokyo，UTC+9），交流仅用中文；输出直接给代码/diff/结论，无寒暄与客套结尾。
前端运行时与工具链：`Node.js v26.2.0`、`npm 12.0.2`、`Git 2.45.1`（当前 PATH 未配置 `pnpm` / `bun` / `python` / `conda`；若后续启用特定包管理器、框架栈或联调 ALAS 后端地址，再写入本节）。
工作区严格限定根目录 `D:\Dev\ALAS-RF`；**未经用户明确指令与路径授权，不访问或修改工作区外文件**（含外部 ALAS 原仓库、全局工具配置等）。
版本控制：当前目录初始未建 `.git`；建议初始化 Git 后以**分支 + 小步提交 + `git diff`**管理重构与回滚。

## 1. 目录用途（东西放哪）
- `src/`（及工程根目录 `package.json` 等）：重构后的前端源码与配置，按选定前端框架规范组织
- `docs/reports/`：架构调研、接口对照、重构/排障报告 `<主题>_<类型>.md`，固定五段结构：`现象 → 根因(附 文件:行 实测证据) → 已实施 → 待执行 → 验证`
- `ref/`（按需）：外部迁入的 ALAS 旧版前端或接口文档只读对照副本，**只读不改**
- `tmp/`：草稿、截图与临时验证脚本（不入库，清理前先列清单确认）
- `.agents/skills/`：Antigravity 项目级技能目录（按需添加）

## 2. 硬性规则
1. **改动可回滚**：Git 就位后按特性分支开发、小步提交；未纳入 Git 的既有文件改动前先同目录留 `*.bak-YYYYMMDD-HHMMSS`。交付三件套=改了什么 / 如何回滚 / 验证输出（构建、类型检查、单测或页面实测）。
2. **环境隔离**：所有前端依赖限定在项目本地（`package.json` + `node_modules/`），**严禁全局安装或修改系统环境**，严禁越权读写 `D:\Dev\ALAS-RF` 之外路径。
3. **契约与资产保护**：重构不擅自变更 ALAS 后端 API 协议、WebSocket 事件或配置字段语义；不直接批量删除已有代码、测试或参考资产，任何清理/大迁移先列清单等用户确认。
4. **危险步骤前置**：删文件、批量移动、覆盖关键配置、强推（`git push --force`）或连接外部运行中 ALAS 实例写操作，先写成「待执行」，获确认后执行；报告与对话中不出现明文密钥或 Token。
5. **精简输出**：只输出更新代码片段或清晰 diff 与实测结果，不做冗长解释。

## 3. 一步到位命令（PowerShell，直接复制）
```powershell
# 初始化 Git 并创建重构分支（首次建仓时）
git init
git checkout -b feat/alas-frontend-refactor

# 常用开发与验证（package.json 就位后）
npm install
npm run dev
npm run build

# 回滚核验与单文件临时备份模板（未入库文件修改前）
git status -sb
Copy-Item -Force $F "$F.bak-$(Get-Date -Format 'yyyyMMdd-HHmmss')"
```
