# VisionLab 开发协作约定

VisionLab 是个人研究与工程实验工作台。研究者定义问题与验收条件，从可追溯的证据中选择实验方法。计算机视觉案例用于验证工作流，通用入口应能处理其他研究问题。

## 接手与交付

1. 先看 `git status --short --branch` 和近期提交，保留已有的工作区修改、数据库、实验记录和未跟踪文件。
2. 阅读 [开发日志](docs/development.md) 顶部的最新章节，再看 [路线图](docs/roadmap.md) 第八节的 P0 编号、验收表与后续优先级。前六节保留了原排期，实际进度以最新验收记录为准。
3. [产品设计大纲](docs/product-plan.md) 记录长期目标，[重构审查表](docs/product-refactor-audit.md) 记录遗留依赖与暂缓清理项。历史决策可回查 Playground 的「JD分析管理系统」（产品审查与优先级）和「检查进度并修复 P0」（v0.4.4–v0.4.5 实施与验收）。
4. 每轮按原编号补回归测试，更新路线图的已验范围与缺口，在开发日志记录实现、验证命令和结果。用户操作或接口变化同步 README。区分本机实测、模拟、CI 和未验证项。

## 工程边界

- 后端入口在 `visionlab/api.py`。研究版本与存储见 `research.py`，修订审批见 `governance.py`，本机调度与实验协议见 `studio.py`、`local_worker.py`、`pipeline.py` 和 `acceptance.py`。
- 由服务端校验版本、证据来源、执行权限和预算。任务书修订须经审批。保留驳回、超时和中断记录，避免重复执行、重复计费及封存数据复用。区分模拟、用户导入、本机实跑和独立复算。
- GCP 默认关闭。测试使用临时数据库和模拟传输。付费调用、云资源与真实训练按用户授权范围执行。本地子进程与静态自检不能隔离恶意代码，只运行已审阅的可信适配器。不要提交凭据、用户数据或本地配置。
- 前端在 `web/assets/`，遵守 CSP，使用 `el()` 和文本节点，避免内联脚本及 `innerHTML`。兼容离线预览中缺失的 DOM。维护 `/api/workbench/interfaces` 契约，历史测试迁移前保留 `/api/tasks/*` 和旧循环入口。

## 验证

在仓库根目录使用安装了 `requirements.txt` 的虚拟环境。按改动选择针对性测试，再跑相关回归。CI 配置见 [.github/workflows](.github/workflows)。

- Python 用 `.venv/bin/python -m pytest -q -rs`。仅将 `VL_TEST_MYSQL` 指向独立测试库。
- 前端用 `node --test tests/*.test.cjs` 和 `for file in web/assets/*.js; do node --check "$file" || break; done`。
- 基准用 `.venv/bin/python -m scripts.benchmark`。安装 Playwright 和 Chromium 后用 `.venv/bin/python -m scripts.browser_check` 验证真实工作台。
- 交付前运行 `git diff --check` 并复核文件清单。
