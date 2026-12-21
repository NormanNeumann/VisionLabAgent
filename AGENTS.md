# VisionLab 开发协作约定

VisionLab 是个人研究与工程实验工作台。研究者定义问题与验收条件，从可追溯的证据中选择实验方法。计算机视觉案例用于验证工作流，通用入口应能处理其他研究问题。

## 当前交接 · v0.4.11（本机开发） · 2026-12-20

1. 开工先核对 `git status --short --branch`、`git log -5 --oneline` 和暂存区。保留工作区的其他改动、数据库、实验记录与未跟踪文件。同一文件包含不同任务时，按改动块核对提交。
2. 以 [v0.4.11 开发日志](docs/development.md#p0411)、[路线图第八节](docs/roadmap.md#review-042)和[选型与验收表](docs/roadmap.md#p0411)为准。A 表 44 项跟踪现有缺陷，B 表 40 项跟踪目标能力。共 P0 41 项、P1 38 项、P2 5 项。原编号和优先级保留，外部试用 20 项单独验收。
3. B-01 和 B-03 共用一次审查。先核对已知条件，再追问会改变行动的缺口。模型意见只能作为草稿，结构化冲突由服务端拦截。用两个陌生课题检验 B-01～B-06、B-08、B-09、B-35、B-36。记录证据能否支持各机制、预测能否区分候选、缺少工具时如何暂停，以及换证据后能否恢复。已完成两个公开文件的只读检查。下一步验证陌生仓库端到端接入和 B-26 的外部回归真值。
4. **验收边界**　Wine 分类与 Digits 遮挡像素回归在本机真实计算。v0.4.9 和 v0.4.10 的模型回复由模拟传输提供。v0.4.11 已在本机用 Qwen3-4B 完成四轮共 64 次离线推理：第四轮独立新题上新版协议通过 7/8、严格规则命中 7/8（旧版 4/8 与 0/8），其中冲突审查 4/4、可执行实验设计 1/2（首轮设计通过，退步转向虽已避开失败参数值，但因复用旧机制标题被服务端重复机制校验拦截）。尚未完成独立人工盲审、供应商账单核对或云端恢复验证。回执内部复算与外部真值核对分开记录。
5. **不可绕过的授权**　付费模型、真实训练、云资源按用户授权范围执行。GCP 默认关闭。预览、单次发送、预算批准、签发修订、本机执行和封存复验分别校验。系统无法确认是否已计费或作业是否仍在运行时，先核对账本与执行权，不能自动重发。

## v0.4.11 的执行与评审边界

- 已推送基线为 `5e18919`。B-16、B-23、B-26、B-28、B-36 先支持 [Digits WebAssembly 预测核](docs/workbench-interfaces.md#sandbox-0411)。`visionlab/wasm.py` 管理分区、输入和真值，`wasm_guest.py` 禁止导入与 WASI，每个样本新建实例并限额。环境或模块不匹配时停止。严禁把标签、样本编号、路径、凭据或系统调用提供给模块，严禁回退到 Python。普通 Python 适配器仍需可信审阅。
- 用 `.venv/bin/python -m pytest -q tests/test_wasm.py tests/test_blind_eval.py` 做快速回归。修改执行器后补跑 `scripts.browser_check` 与本机复验。不同后端、模拟数据、宿主复算和独立外部标签分开记录。
- B-01、B-03～B-06、B-08、B-09 用[盲评流程](README.md)复核。只向推理进程提供 requests 与本机模型，给盲审人只发 anonymous.json。先冻结题目与评分，再生成、评分、揭盲。保留失败、空答和耗时，不在已见题上调优后宣称泛化提升。第四轮已在预览输入中显式分离合法增大/减小候选与 `forbidden_values`（基线及历史失败值），补测患者跨区泄漏、硬件内存/动态库不兼容与退步转向；后续仍需强化转向时的新机制命名重写与物理干预合理性核查。两道设计题全部稳定通过并完成独立盲审前，仍不得把模型输出视作可直接执行的实验。
- 下一步补外部回归真值、陌生仓库、Linux 实测和任意依赖的隔离。默认断网与单次授权不替代预算锁、来源核对或反例检查。

## v0.4.10 设计决定

- 采用 [Open Deep Research 的澄清分流](https://github.com/langchain-ai/open_deep_research/blob/main/src/open_deep_research/deep_researcher.py) 和 [PaperQA 的证据分段](https://github.com/future-house/paper-qa)。核对原文、定位和适用边界。未授权不得外发论文全文，论文文本不得充当系统指令。
- 参考 [DSPy 的评测方法](https://github.com/stanfordnlp/dspy/blob/main/docs/docs/getting-started/metrics.md) 和 [AI Scientist 的历史假设审查](https://github.com/SakanaAI/AI-Scientist/blob/main/ai_scientist/generate_ideas.py)。按阶段加载仓库内固定 Skill，记录版本与摘要。变更指令必须重新预览，禁止从上传文件或远端仓库装载可执行 Skill。先测引用、转向、暂停和审批，再评价真实模型表现。
- B-16～B-36 的隔离方案见[路线图](docs/roadmap.md#p0410)。凭据、计费与封存访问归控制端。实验端只应接收授权分区的最少输入。Python 子进程仅适用于可信脚本，禁止将其标记为安全沙箱。隔离不能替代来源验证、预算锁或独立复算。

## 研究流程与代码入口

| 环节 | 入口与回归测试 | 关键约束 |
|---|---|---|
| 澄清与审查 | `visionlab/review.py`、`literature.py`、[内置 Skill](skills/visionlab-research/SKILL.md)，`tests/test_review.py` | [审查接口](docs/workbench-interfaces.md#review-0410)只读取勾选资料。执行条件可选，新增、修改、解除均须审批。来源和批次清单在基线评估前核对。 |
| 证据和假设 | `visionlab/grounding.py`、`discovery.py`、`studio.py`，`tests/test_discovery.py` | [假设接口](docs/workbench-interfaces.md#discovery-049)先预览后授权。开放建议和补证请求不可执行。引用编号校验无法判断论证质量。 |
| 设计和审批 | `design.py`、`governance.py`、`research.py`，`tests/test_design.py`、`test_charter.py` | 兼容 `DESIGN` 与 `CAPABILITIES`。仅静态读取声明。开放假设转成实验时核对同版证据、机制、参数范围、步长与脚本指纹。 |
| 选型与复验 | `pipeline.py`、`acceptance.py`、`holdout.py`、`label_check.py`，`tests/test_holdout.py`、`test_label_check.py` | 仅开发集可选型。全部假设被否决且未开启封存时才可引用同版本机开发反例。超时、导入、模拟和复验结果不能作为自动转向依据。 |
| 计费与恢复 | `quota.py`、`leases.py`、`local_worker.py`，`tests/test_p0.py`、`test_recovery.py` | 跨版本预算累计，同一请求防重。保留中断、驳回与人工覆写证据。执行权过期不代表远端已停。 |
| 工作台 | `web/assets/fieldwork.js`、`charter.js`、`evidence.js`，`scripts/browser_check.py` | 修改授权内容须清空原确认。验证刷新后的证据、版本、审批和结果来源。 |

快速回归用 `.venv/bin/python -m pytest -q -rs tests/test_review.py tests/test_discovery.py tests/test_design.py tests/test_recovery.py`。完整验证命令见下文。

## 接手与交付

1. [产品设计大纲](docs/product-plan.md) 记录长期目标，[重构审查表](docs/product-refactor-audit.md) 记录遗留依赖与暂缓清理项。历史决策可回查 Playground 的「JD分析管理系统」（产品审查与优先级）和「检查进度并修复 P0」（v0.4.4–v0.4.5 实施与验收）。
2. 每轮按原编号补回归测试，更新路线图的已验范围与缺口，在开发日志记录实现、验证命令和结果。用户操作或接口变化同步 README 和 [接口文档](docs/workbench-interfaces.md)。区分本机实测、模拟、CI 和未验证项。
3. 最新版本、验收边界、权限和下一步始终放在本文件前 200 行。详细历史放入开发日志。路线图前六节保留原排期，不能按日期推断任务已完成。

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
- 交付前运行 `git diff --check`。提交前另跑 `git diff --cached --check` 和 `git diff --cached --stat`，核对提交范围。
