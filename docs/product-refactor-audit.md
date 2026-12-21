# VisionLab 成熟产品重构检查表单（v0.4.2 审查版）

- **审查日期**：2026-12-17
- **配套跟踪文档**：[开发计划与版本路线图](roadmap.md) · [设计与开发日志](development.md) · [产品设计流大纲](product-plan.md)
- **产品北极星定位**：**项目无关（Project-Neutral）、过程透明可追溯、可控省 Token、支持辅助 / 半自动 / 托管三档治理的计算机视觉自主研究工作台**。
- **审查原则**：
  1. **产品内核与具体领域实验解耦**：成熟版 VisionLab 自身不应绑定任何特定 CV 任务（如建筑四类语义分割、ZXing Data Matrix 读码、MVTec 螺钉质检）；特定项目只应作为**插件式 `adapter.py`** 或**极少量代表性工作流展示案例**存在。
  2. **示例库服务于能力证明，而非功能堆砌**：示例库只保留能清晰展示 Agent 核心优势（半自动治理纠错、自主多轮决策与复验、通用遥测与分分区对照）的极少数代表案例，移除专用工具与重复旧样例。
  3. **分阶段去冗余，零回归破坏**：本轮（v0.4.2）先彻底净化用户直接面对的产品界面与文档入口；后端历史接口与实验存档在下一阶段统一归档/移除，确保既有自动化测试（173 项 Python + JS 套件）与历史证据回放持续通过。

---

## 一、总览统计

| 分类 | 项数 | 本轮（v0.4.2）处理策略 |
|---|---:|---|
| **A1. 应立即删去（前端产品表面与视觉冗余）** | 8 项 | **本轮立即执行删除与精简** |
| **A2. 应择期删去 / 归档（后端遗留、仓库临时归档与废弃云配置）** | 9 项 | 登记入表，标注依赖与建议清理批次（v0.5 清理分支） |
| **B. 应修改 / 优化（核心价值保留，需向成熟产品形态演进）** | 11 项 | 本轮完成 B1–B3；B4–B11 列入 v0.4.3–v0.6 迭代排期 |
| **C. 当前仍缺失（迈向 v1.0 成熟产品的能力缺口）** | 9 项 | 明确协议、验收标准与优先级（P0/P1/P2） |

---

## 二、表单 A：与成熟 VisionLab 产品无关，应当删去 / 剥离的内容

### A1. 本轮（v0.4.2）立即从前端产品表面删除的内容

| 编号 | 模块 / 页面位置 | 具体对象与文件路径 | 为何与成熟产品无关 | 本轮实操 |
|---|---|---|---|---|
| **D-01** | 示例库（`web/index.html`） | **「四类分割专用工具」卡片**（`导入四类分割 CSV` 按钮与固定建筑/天空/窗户/楼梯 IoU 模板说明） | 强绑定作者早期单一建筑分割课题，成熟产品已通过通用「新建参考实验（自定义 CSV 指标）」完全取代 | **已删除** |
| **D-02** | 示例库（`web/index.html`、`web/assets/studio.js`） | 4 个旧领域/重复案例按钮：`建筑分割回放`、`街景逐图诊断`、`类别映射诊断`、`工业质检任务书` | 均属于早期特定任务验证或预填表单样例，无法直接展示 Agent 自主决策与半自动治理差异化能力，反而拉低产品通用感 | **已删除**（示例库收敛为 3 个代表性 Agent 能力展示） |
| **D-03** | 项目库（`web/index.html`、`web/assets/tasks.js`） | **「工具运行记录」区块**（`#history`、`#more`、`#catalogError` 及 `/api/tasks` 前端轮询列表） | 仅服务于已废弃的四类分割专用工具运行记录；与主线「我的研究」「参考实验」割裂且造成用户困惑 | **已删除** |
| **D-04** | 研究工作台隐藏面板（`web/index.html`、`web/assets/tasks.js`、`studio.js`、`workbench.js`） | 整套旧版 **`#run-view` 建筑分割专用运行视图**（含建筑/天空/窗户/楼梯滑动对比图、旧 `localAnswer` 规则聊天框、旧 `#runner` / `#act-log`） | 与现行 v0.4.1 五标签统一工作台并存，形成“双套工作台”死代码，增加维护负担 | **已删除** |
| **D-05** | 专用弹窗（`web/index.html`） | `#editor`（四类分割 CSV 导入弹窗）与 `#details`（固定天空 IoU 逐种子弹窗） | 仅由 D-01/D-02/D-04 触发，成熟产品完全用不到 | **已删除** |
| **D-06** | 静态资源与样式（`web/assets/segmentation.jpg`、`web/assets/workbench.css`） | 建筑分割示例图 `segmentation.jpg` 及约 120 行专用滑动预览/旧侧栏 CSS 规则 | 仅服务于已删去的 `#preview`；保留通用 `.spark`、`.plot`、`.visuals`、`.curve-legend`、`.tooltip` | **已删除** |
| **D-07** | 实验报告旧分支（`web/index.html`、`web/assets/workbench.js`） | `#downloads` / `#full` / `#report` / `#export` / `#full-report` 及 `snapshotText` / `fullText` 旧任务报告分支 | `research.js` 已提供统一完整报告与 `.txt`/`.json` 导出，旧分支仅面向 `#run-view` | **已删除** |
| **D-08** | 首页说明文档（`README.md`） | 面向用户的「四类分割专用工具」宣传入口说明 | 文档应与当前产品表面一致，避免引导新用户寻找已移除的专用入口 | **已同步更新** |

### A2. 后续版本建议剥离 / 删除的后端遗留与仓库杂项（暂缓以保障零回归）

| 编号 | 所在位置 | 具体文件 / 接口 | 冗余原因 | 当前暂缓原因 | 建议清理批次 |
|---|---|---|---|---|---|
| **D-09** | 后端早期四类分割内核 | `visionlab/agent.py`、`datasets.py`、`diagnosis.py`、`metrics.py`、`policy.py`、`recheck.py`、`report.py`、`verify.py`、`harness.py`、`actlog.py` 与 `/api/tasks/*`、`/api/paired-template.csv` | 约 1,200 行 v0.1/v0.2 建筑分割状态机代码，已不再由前端调用 | `tests/test_api.py` 与 `tests/test_paired_workflow.py` 仍覆盖其历史行为 | **v0.5**（归档至 `legacy/` 或整体移除并同步迁移测试） |
| **D-10** | 早期分割数据与探针脚本 | `data/diagnosis/*`、`data/evaluation.csv`、`data/selection.csv`、`data/paired-template.csv`、`scripts/benchmark.py`、`diagnostic_benchmark.py`、`pet_probe.py`、`pixel_probe.py`、`render.py` | 仅服务于早期建筑分割和街景个案实验 | `data/training.csv` 仍被 `validation.js` 与 `preview_studio.py` 引用作历史损失曲线演示 | **v0.5**（用中性合成遥测数据替换 `training.csv` 后一并移除） |
| **D-11** | 已停用 Cloud SQL 配置 | `cloudsql.instance.local`、`start-cloud-sql.command`、`requirements-cloudsql.txt`、`visionlab/cloudsql.py`、`visionlab/cloud_setup.py` | 用户已明确关停并永久删除 Cloud SQL 实例，单机个人研究场景 SQLite 已足够 | 暂保留以防误删尚未解耦的导入点（`store.py` 仍兼容 MySQL URL） | **v0.4.3**（解耦 `cloudsql` 辅助模块后删除启动脚本） |
| **D-12** | 跨仓库硬编码旧库路径 | `visionlab/monitor.py` 中的 `VL_LEGACY_DB` 默认指向 `../normanneumann.github.io/.../metrics.sqlite3` 及包内 `visionlab/metrics.sqlite3`（278 KB） | 强耦合开发者个人本机相邻目录结构，其他用户机器上完全无效 | `dashboard.js` 旧版采集监控下拉仍支持读取旧库演示 | **v0.5**（改为纯可选环境变量，移除硬编码相对路径与包内数据库文件） |
| **D-13** | 根目录测试路由夹具与打包物 | `routes.astra-sol.test.json`、`routes.example.json`、`VisionLab_Presentation.pptx` | 非运行时产品代码，散落根目录造成工程结构混乱 | 不影响运行 | **v0.4.3**（移至 `docs/presentations/` 与 `tests/fixtures/`） |
| **D-14** | 历史打包压缩包堆积 | `artifacts/VisionLab-v0.3.zip`（8.3 MB）、`vl03-verified.zip`（8.1 MB）、`vl03.zip`、`vl03b.zip`、`vl03qa.zip`、`vl03test.zip`、`visionlab-v0.3-cloud-check.zip`、`VisionLab-v0.4-preview.zip` | 阶段性云端回归打包产物，体积超 17 MB，且属于构建中间产物 | 不影响代码执行，已在 `.gitignore` 中忽略部分 | **v0.4.3**（清理临时 zip，仅保留最新 release tag 产物） |
| **D-15** | 领域硬编码工业执行器 | `visionlab/optimization.py`、`visionlab/jobs.py` 中的 `zxing` / `screw` 内置模式与 `dashboard.js` 的 `industrialRunner` | 成熟版不应把 ZXing 或螺钉检测写死在工作台运行表单中 | 用户要求当前保留 GCP 入口（默认锁定） | **v0.6**（升级为通用 `adapter.py` + 通用 GCP Worker 后移除 `zxing`/`screw` 专用表单） |
| **D-16** | v0.3 ZXing 专用循环栈 | `visionlab/loop.py`、`loop_contract.py`、`loop_policy.py`、`loop_worker.py`、`loop_transport.py`、`loop_recheck.py`、`replication.py`（约 1,500 行） | 自主研究闭环思想正确，但实现上深度绑定 Data Matrix 528 张合成图协议 | `tests/test_loop.py`、`tests/loop_ui.cjs` 及示例库 v0.3 实测回放依赖其只读接口 | **v0.5–v0.6**（将通用循环能力合并进 `pipeline.py` 自主引擎，ZXing 降级为只读归档 JSON + 示例适配器） |
| **D-17** | 历史阶段设计文档 | `docs/design-v0.2.html`、`docs/design-v0.2.md`、`docs/street-diagnosis.md` | 反映已被替代的早期架构，放在 `docs/` 顶层易与现行方案混淆 | 具备历史考据价值 | **v0.4.3**（归档到 `docs/archive/`） |

---

## 三、表单 B：现有能力中应当修改 / 优化的内容

| 编号 | 所在模块 | 当前现状与问题 | 建议修改 / 优化方案 | 优先级 | 状态 |
|---|---|---|---|---|---|
| **O-01** | 示例库（`web/index.html`、`web/assets/governance_demo.js`） | 6 个按钮杂糅旧案例与专用工具，看不出 Agent 的半自动治理边界与纠错价值 | **收敛为 3 个代表案例**，并新增旗舰交互演示：**「半自动治理 · 踩坑任务书检出与修正请求」**——故意跳过任务书审查载入含双漏洞的踩坑任务书 v1，Agent 经实验诊断检出数据泄漏与弱类退步后暂停，请求用户审批修正为 v2（支持「批准修正并复验」与「驳回并留存人工覆写审计」双分支），绝不代改或代执行 | **P0** | **本轮已完成** |
| **O-02** | 示例库交互互斥与导航 | `validation.js`、`loop.js`、`governance_demo.js` 各自管理面板显隐 | 统一三面板严格互斥切换与 `aria-expanded` 同步，且保持对独立预览构建 `scripts/preview_studio.py` 的零破坏兼容 | **P0** | **本轮已完成** |
| **O-03** | 项目库与空报告文案 | 仍残留“工具运行记录”“打开一次工具运行”等旧概念措辞 | 统一为“研究项目 / 参考实验”，移除工具运行遗留概念 | **P0** | **本轮已完成** |
| **O-04** | v0.4 实验合同（`visionlab/pipeline.py`、`web/assets/fieldwork.js`） | 目前 `Contract` 仅支持单一主指标（`metric` + `direction` + `tolerance`），而真实 CV 任务（含本次踩坑案例）往往要求**主指标 + 弱类/误报护栏指标** | 扩展 `Contract` 支持 `guardrails: list[MetricGuardrail]`（多指标联判：任一护栏失守即自动阻断替换并触发诊断） | **P0** | 下一轮（v0.4.3） |
| **O-05** | 资料检索器（`visionlab/grounding.py`） | 当前仅靠关键词字面打分截取文本片段，遇到自定义代码命名或跨文件数据流时命中率有限 | 引入 Python AST 符号索引（函数/类签名、数据划分与评测入口自动识别）+ UI 允许用户**手动钉选（Pin）关键文件/行段**进入证据包 | **P1** | v0.4.3 |
| **O-06** | 运行大屏与表单分离（`web/assets/fieldwork.js`） | 「实验执行与实时大屏」里仍保留历史「旧版采集监控」子标签和 ZXing 专属字段映射 | 当研究已有 v0.4 遥测数据时自动隐藏旧采集器噪音，仅在用户主动切换兼容模式时展开 | **P1** | v0.4.3 |
| **O-07** | Token 账本与成本透明度（`visionlab/assistant.py`、`dashboard.js`） | 已实现常规 Token 与重试超额 Token 分账（k tokens），但尚未换算为预估金额（USD/CNY），且未区分缓存命中 Token（Cached Input） | 为每个 API 连接增加可选单价配置（Input / Cached / Output per 1M tokens），自动计算本次研究估算费用与缓存节费比例 | **P1** | v0.5 |
| **O-08** | 执行策略与 Colab 闭环（`notebooks/`、`visionlab/studio.py`） | Colab T4/A100 已提供模板下载与策略开关，但结果仍需手动下载 JSONL 后回传 | 增加 Colab 结束一键导出签名结果包（`.vlrun.json`）及 Web 端拖拽回填验证（校验环境指纹与数据划分哈希） | **P1** | v0.5 |
| **O-09** | 保留的 GCP 执行入口（`visionlab/gce.py`、`dashboard.js`） | 目前保留的 GCP 入口仍绑定 `zxing` / `screw` 两个专用脚本模式 | 未来重启 GCP 时，将 `gce.py` 改造为执行任意标准 `adapter.py` 的通用远端 Worker，统一上报 v0.4 JSONL 遥测流 | **P2** | v0.6 |
| **O-10** | 提示词与多模型分工（`visionlab/team.py`、`assistant.py`） | 9 类角色目前共享较通用的系统提示词与简单委派触发策略，未量化多模型路由是否真正省 Token | 精简并固化角色职责边界（合并重叠角色至 5–6 个高辨识度角色），增加路由命中统计与早停策略 | **P1** | v0.5 |
| **O-11** | 运行环境与依赖兼容（`requirements.txt`、`pyproject`/venv） | 当前仓库 `.venv` 依赖 Python 3.12（系统默认 Python 3.14 尚缺 `pydantic-core` 预编译轮子） | 在 `README.md` 与 `start.command` 显式校验 Python 版本（3.11–3.13）并提供一键环境诊断提示 | **P2** | v0.4.3 |

---

## 四、表单 C：成熟 VisionLab 产品当前仍缺失的关键能力

| 编号 | 缺失能力 | 具体价值与典型场景 | 建议设计方案与验收标准 | 优先级 | 目标版本 |
|---|---|---|---|---|---|
| **M-01** | **运行时「任务书修正提案（Charter Amendment）」真实协议** | 本轮已在示例库演示“检出踩坑任务书 → 半自动暂停 → 请求修正 v1→v2”，但真实研究项目运行时尚未具备结构化提案审批机制 | 在 `visionlab/research.py` 与 `studio.py` 增加 `amendments` 表与 `/api/research/items/{id}/amendments` 接口：Agent 在发现数据泄漏、指标盲区或假设被证伪时，只能提交 `pending` 修正提案（含证据 ID + Diff）；用户点击**批准**才生成 `vN+1` 任务书，点击**驳回**则写入不可篡改的人工覆写审计日志 | **P0** | **v0.4.3** |
| **M-02** | **三档运行策略的运行时强制治理（Copilot / Supervised / Autonomous）** | 目前前端仅在演示中体现“半自动暂停审批”，真实研究对象（`Study`）尚未绑定托管等级与动作级审批门 | 在 `Study` 增加 `governance_mode`（`copilot` / `supervised` / `autonomous`），由后端 Harness 硬拦截：修改任务书、申请额外预算、触发冻结集复验、提交高成本训练均按等级自动暂停或放行 | **P0** | **v0.4.3** |
| **M-03** | **Web UI 驱动的通用 LLM 多轮自主研究闭环（Autonomous Research Loop）** | 目前 CLI `run_study.py` 仅按固定变体清单顺序运行；`team.py` 仅支持对话委派；二者尚未打通成「读结果 → 更新假设 → 提出下一轮实验 → 决定消融或停止」的通用闭环 | 在 `pipeline.py` 上层构建通用 `ResearchLoopEngine`，每轮写入结构化 `ResearchDecision`（假设、证据、动作、预测、反证条件、预估成本），支持 `inspect / experiment / diagnose / ablate / amend_charter / verify / stop` 动作空间 | **P0** | **v0.5** |
| **M-04** | **陌生 CV 仓库的 `adapter.py` 辅助生成与契约自检器** | 真实 CV 研究者接手自己的 PyTorch/OpenMMLab/Ultralytics 仓库时，手写 `adapter.py` 门槛高 | 提供「读取仓库结构 → 生成 `adapter.py` 草案 → 运行 `--dry-run` 契约自检（校验 `baseline`/`trial`/`verify` 划分隔离与 JSONL 字段）」向导，降低陌生项目接入成本 | **P0** | **v0.5** |
| **M-05** | **内置「CV 实验常见陷阱探针」（数据泄漏 / 类别退步 / 随机种子波动）** | 让“检出踩坑任务书”不止停留在示例，而是对每个真实导入 CSV 或遥测运行自动生效 | 在 `measurements.py` / `pipeline.py` 增加确定性探针：自动检测（1）同源 ID 跨 split 重叠泄漏；（2）总体均值提升但单个子组/类别退步超阈值；（3）跨种子方向不一致；（4）样本量过小提示 | **P1** | **v0.4.3** |
| **M-06** | **长任务断点续跑（Checkpointing）与异常早停监控** | 真正无人值守托管训练时，服务重启、进程崩溃、Loss NaN 或连续多轮无改善需自动止损 | 每轮结束持久化检查点状态至 SQLite；后台监控器检测 NaN/发散/超时/连续无改善后自动中止并保留已产出证据，支持服务重启后一键从最近有效检查点恢复 | **P1** | **v0.5** |
| **M-07** | **多模型节费与交付质量真实对照 Benchmark** | 目前 33.59% 节费仍以情景测算为主，缺少 20–30 个标准研究任务的端到端真实对照数据 | 建立可复跑评测集（覆盖需求澄清、异常诊断、陷阱检出、消融判断、报告撰写），对比单高阶模型 vs 多模型分层路由的**单位合格交付成本、通过率、错误归因率、人工耗时** | **P1** | **v0.5** |
| **M-08** | **跨项目研究经验记忆与策略回放（RAG / Decision Memory）** | 历史上踩过的坑（如预处理破坏低对比度特征、某类增广导致分布偏移）目前停留在单项目隔离中 | 基于已积累的 `ResearchDecision` 与审计结论构建本地可检索研究记忆库（默认开启脱敏与项目边界控制），供新研究在立项和诊断阶段检索参考 | **P2** | **v0.7** |
| **M-09** | **异步完成 / 审批阻塞通知** | 半自动或托管模式下，用户离开电脑后无法第一时间获知“等待审批”或“复验完成” | 支持本机桌面通知（macOS Notification）及可选 Webhook（飞书 / Slack / Email），仅在进入 `waiting_approval`、`failed`、`completed` 时触发 | **P2** | **v0.6** |

---

## 五、成熟版 VisionLab 核心架构边界建议（精简后）

成熟版应当收敛为 **4 个高内聚内核模块 + 2 个可扩展外围层**：

| 层级 | 模块 | 职责 |
|---|---|---|
| **内核 1** | **研究契约与治理引擎** (`research.py` + `policy` + `amendments`) | 任务书版本化、多指标护栏、三档托管权限、任务书修正提案审批与不可篡改审计 |
| **内核 2** | **证据检索与多模型调度** (`grounding.py` + `assistant.py` + `team.py` + `routing.py`) | 代码/实验受控检索、统一 k-tokens 额度控制、二次确认失败重试、按需专家委派与分账 |
| **内核 3** | **通用实验管线与自主闭环** (`pipeline.py` + `studio.py` + `run_study.py`) | `inspect → experiment → diagnose → ablate → verify` 闭环、划分隔离、确定性陷阱探针与复现报告 |
| **内核 4** | **统一工作台 UI** (`web/` 五标签工作台 + 极简代表性示例库) | 项目库、资料与计划、实验执行大屏、对话、账本、统一报告与可视化运行策略开关 |
| **外围 1** | **执行后端插件** (Mac 本地 / Colab GPU / 通用 GCP Worker) | 全部受服务端硬约束开关控制，统一通过标准 `adapter.py` 协议运行与回传 JSONL |
| **外围 2** | **精选示例库（仅 3 项）** | （1）半自动踩坑任务书治理演示；（2）自主读码多轮决策与复验实测回放；（3）通用遥测与分分区对照演示 |
