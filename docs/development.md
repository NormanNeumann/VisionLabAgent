# 设计与开发日志

始记于 2026-12-09　｜　[早期设计 v0.2](design-v0.2.md) · [HTML 阅读版](design-v0.2.html) · [启动与复现](runbook.md)

[最新进展 · v0.4.5](#p045)　｜　[v0.4.4 P0 合入](#p044)　｜　[v0.4.3 复核](#p043)　｜　[v0.4.2](#v042)　｜　[开发计划路线图](roadmap.md)　｜　[重构审查表单](product-refactor-audit.md)　｜　[v0.4.1](#v041)　｜　[v0.4 预览](#v04)　｜　[v0.3 记录](#v03)　｜　[首次体验报告](visionlab_ux_test_report.md)

本页按日期记录各阶段的设计思路、采用的方法、实际更新和验证结果。后续开发沿用这一记录方式。[产品立项](https://normanneumann.github.io/projects/visionlab/)介绍背景和功能展望，当前实施与验收依据见[产品设计流大纲](product-plan.md)。

<a id="p045"></a>
## v0.4.5 · 本机封存复验与项目恢复（2026-12-18）

### 运行行为

- 项目库归档或移入回收站时清理失效的详情，保留项目库路由。修复前，操作刚打开过的研究会跳回首页，导致刷新后无法就地恢复。
- 受信任的本机子进程先报告清单，父进程在首次评测前按研究核对历史本机记录。开发阶段结束后停在复验入口，审批期间不中止原计时。复验不再调用选型逻辑。批准记录先入库，再允许子进程进入复验。进程意外终止也不退还已批准的封存集。
- 半自动模式在界面展示开发指标、冻结候选、样本数和截止时间。无合格候选只复核基线。预授权模式在存在清单时自动放行。辅助模式继续禁止启动。未提供过清单的旧适配器需人工判断风险，已登记的标识字段不能在后续运行省略。
- 审批接口为 `POST /api/research/items/{item}/studio/run-local/{token}/decision`。从 `run-local/status?revision=N` 读取 `review.state=pending` 和 `review.fingerprint`，提交 `revision`、`fingerprint`、`action`（approve 或 reject）及非空 `reason`。等待期间作业仍为 running。旧调用方需要处理待审状态，否则将达到原时限。服务重启后沿用中断核对流程，不自动重跑。

### 验证与边界

在独立 Python 3.13 虚拟环境安装 requirements.txt，并使用临时数据库复测。Python 212 项通过，4 项需独立 MySQL 服务。Node 26 项通过，18 个前端脚本语法通过，5 项基准测试和 digits 的 16 样本自检通过。

新增 `tests/test_holdout.py` 记录适配器实际收到的分区，覆盖驳回、审批超时、错误指纹、重复并发审批、换版与服务重启、三类标识重叠及合法新划分。新增 `scripts/browser_check.py` 与 Chromium CI 步骤，使用独立 SQLite、回环随机端口及真实工作台。手动复跑可在测试环境安装 `playwright==1.66.0`，执行 `python -m playwright install chromium --only-shell` 后运行 `python -m scripts.browser_check`。

[Linux CI 验收](https://github.com/NormanNeumann/VisionLabAgent/actions/runs/50228780185) 通过 216 项 Python 测试（含 4 项 MySQL）、26 项前端测试与 5 项基准。Chromium 验证了提交修订与刷新、批准 v2 与驳回保留 v2、归档恢复、回收站恢复、digits 驳回停止和批准复验。两次恢复均核对了原项目地址、版本和人工覆写标记。本机 Chromium 的进程注册被 macOS 拒绝，浏览器验收在 Linux 上完成。

原仓库环境复跑发现墙钟定时器和退出清理可能重复终止进程组，造成权限异常覆盖原超时信息。清理前等待定时器回调结束，并记录进程组已处理状态。`tests/test_p0.py` 检查超时只发出一次终止信号。该用例连续通过 3 次，原环境随后通过 212 项 Python 测试，跳过 4 项专用 MySQL 测试。

**适用范围**　查重针对当前研究的本机运行，依赖适配器如实申报分区和稳定 ID。脚本的 setup 及其他代码仍有当前账号文件权限。CLI、导入日志、云端和其他研究没有共享这项保护。未使用付费模型或 GCP。详见[验收表](roadmap.md#p045)。

<a id="p044"></a>
## v0.4.4 · P0 修复与原仓库验证（2026-12-17）

**合入记录**　已在原仓库 `product/local-workbench` 应用 `VisionLabAgent-P0-v0.4.4.patch`。先保存从 `2cc8d5c` 到 v0.4.3 的本地源码、测试和文档基线，再叠加本轮修复。应用前核对旧文件及新增路径，应用后按补丁逐文件核对 Git 对象哈希，21 项全部匹配。下列结果来自原仓库复测。个人数据库、密钥、运行产物和演示文稿均未纳入提交。

### 本次修改

- 补记 [A 表复核](#p043)。A-31 的内置模拟模板即使被显式改写为 simulated=false，仍按已知模板特征排除。自定义日志的真实性仍须核验。
- 真实任务书新增治理模式和审查问题。编辑研究时，提交带理由的字段差异，可选择任务书快照、同版资料、计划或非模拟运行作为依据。待审暂停新实验，审批原子签发下一版本，驳回保留原版本和人工覆写标记。原接口保留同内容版本和仅收紧预算的兼容路径。辅助模式阻止本机、云作业和旧循环提交。审批人按单用户工作台记为 local_user。
- 新增 research_amendments、research_audit、research_local_runs 三张表，使用既有 SQLAlchemy 元数据建表。记录审批、预算收紧、本机执行授权和结果。本机请求编号绑定脚本、计划、版本和上限，回放相同请求返回原作业。重启后未决作业不自动重跑，原时限过后可人工确认进程停止并解锁。未传 request_id 的旧调用按新请求处理。
- 任务书指标接入本机筛选与冻结复验，保留旧 guardrails 上限格式。Contract.checks 增加绝对值、差值和相对变化，支持均值及逐种子约束。相对变化使用正基线和小数比例，例如 0.10 表示 10%。候选可声明优先级、反证条件和针对指标，上轮未达标项影响后续排序。区分候选耗尽、轮次上限、未确认、基线差距、证据不足和人工覆写。
- Manifest 校验样本、源图及批次，复验时核对样本与配对种子。分类回执可提交标签与预测供准确率复算。digits 实跑覆盖开发 225 条、封存 899 条，并记录环境、脚本、配置、模型与样本指纹。复算只能确认所提供数据内部一致，不能证明数据来源。
- 选中资料后可生成带文件、行段和函数线索的适配器草案。草案保留待实现入口。新增静态检查和显式授权的开发集小样本试跑。试跑仅使用受信任的脚本，独立进程仍能访问同一账号可读的文件。

### 原仓库验证（macOS · Python 3.13.5 · Node 26.14.0）

| 命令或环境 | 结果 |
|---|---|
| python -B -m pytest -q -rs | 209 通过，4 项专用 MySQL 测试跳过，18.18 秒。含本轮新增的 20 项 Python 回归 |
| node --test tests/*.test.cjs | 26 通过，含批准、驳回两项新增交互测试 |
| node --check 逐个检查 web/assets/*.js | 18 个脚本全部通过 |
| python -B -m scripts.benchmark | guard、mean、each、budget、reverse 共 5 项通过 |
| scripts.preview_studio.build | 临时目录独立预览构建成功，58,906 字节 |
| python -B -m scripts.check_adapter validation/digits.py --trusted-smoke | 基线和候选在相同 16 个开发样本上试跑，结果仅作自检 |
| 真实浏览器 | 当前环境拒绝绑定本地回环端口。批准与驳回已覆盖 API 和 Node 交互测试，仍待真实浏览器端到端验收 |

本机临时 MySQL 8.4 实例在初始化阶段崩溃，4 项数据库测试由仓库 CI 的独立 MySQL 服务执行。

**CI 复核**　[首次检查](https://github.com/NormanNeumann/VisionLabAgent/actions/runs/50009801648) 中 212 项通过，旧循环检查点测试因未显式授权而收到 403。已更新 `tests/test_mysql.py`，先验证默认拒绝，再仅向专用测试库写入授权并复查 202、冲突与取消。测试结束恢复原策略，若触发真实云传输则立即失败。临时 SQLite 库已覆盖无原策略和已有策略两种情况。最终 MySQL 结果见 [VisionLab checks](https://github.com/NormanNeumann/VisionLabAgent/actions/workflows/checks.yml?query=branch%3Aproduct%2Flocal-workbench)。

回归中曾发现直接调低常规预算被误拦截，已修正并增加兼容性测试。真实云端、GPU 和付费模型未调用。未启动后续批次，剩余范围见 [路线图验收表](roadmap.md#pause-044)。

### 改动文件

新增 visionlab/ 下的 governance.py、acceptance.py、preflight.py，以及 scripts/check_adapter.py、web/assets/charter.js、tests/test_charter.py、tests/charter.test.cjs。修改 visionlab/ 下的 research.py、studio.py、pipeline.py、local_worker.py、assistant.py、jobs.py、loop.py，以及 validation/digits.py、web/index.html、web/assets/ 下的 intake.js、research.js、fieldwork.js 和两份开发文档。合入时另更新 README 入口与测试记录。本次补丁未删除文件。

<a id="p043"></a>
## v0.4.3 · A 表第一批复核（2026-12-17）

基于 2cc8d5c 后的本地未提交工作树（含未跟踪源码与测试），在独立目录用原项目虚拟环境复跑。Python `python -B -m pytest -q -rs` 通过 189 项，4 项需专用 MySQL 库而跳过。Node `node --test tests/*.test.cjs` 通过 24 项。包含真实 digits 与超时中断，模型和云调用使用替身。逐项范围见 [A 表](roadmap.md#p0-results)。未复制用户数据库、云配置或历史运行产物。

## 01　实验基础设施

[82429a7](https://github.com/NormanNeumann/VisionLabAgent/commit/82429a7660d6faec1e097db81bac44a8280baf18)　引入 SQLAlchemy、SQLite 离线库、MySQL 服务配置与原 Monitor 写入器。24 条训练记录、90 条选型和 24 条历史评测共 138 条。重复导入应新增零行，同主键异值必须拒绝。采集器事件可按来源单独导入。

## 02　任务与执行边界

[4ab3c51](https://github.com/NormanNeumann/VisionLabAgent/commit/4ab3c51d920d0dd310c7f5f25b66964555cb6341)　已确认任务派生临时 Skill 和允许动作，角色限制由服务端重读。每个动作在事务中检查任务版本、前置条件、动作配额与重复请求。SQLite 并发下两个检查申请最后一次额度，只有一个成功。已有动作直接返回已有结果。独立计分使用隔离的 Python 进程读取原始 CSV 并复算四类均值。

GPU 账本函数区分忽略、固定合同与按用量计费。它目前接受调用方提供的时长，不会自动读取设备或租赁账单。只有动作次数具备运行时硬上限。未开放模型任意代码执行。

## 03　研究决策与诊断

[9d7b865](https://github.com/NormanNeumann/VisionLabAgent/commit/9d7b86540650cb9d00c15d2570500e571fdde471)　首版由固定领域规则生成假设和预期结果，允许模型在符合条件的检查中选择动作。可从数据库恢复，展示观察、假设、检查、反证和决策。未实现跨任务自由生成实验。回放中的双因素分析只读取已存在的四组结果，不触发追加训练。

| 检查 | 结果 | 解释 |
|---|---|---|
| 天空限降 2 pp | 暂缓替换 | 均值下降 9.96 pp |
| 天空限降 10 pp，按均值 | 进入候选 | 仍需新样本 |
| 天空限降 10 pp，逐种子 | 暂缓替换 | 种子 1 下降约 21.67 pp |
| 仅给一次动作 | 暂停 | 独立复算未完成 |
| 人工植入类别映射错位 | 0% → 100% → 0% | 修改映射后恢复，再引入错误后复现 |

上述结果分别来自历史数据和合成小样本。没有据此推断真实天空退步的原因，也没有证明模型能普遍诊断任意故障。

## 04　记忆与提议来源

[8d37bab](https://github.com/NormanNeumann/VisionLabAgent/commit/8d37bab4fe5d27111304d251888611379153a747)　支持本地、外部和混合读取。未接入文献服务时明确返回 unavailable。支持 CRISP 草拟与按角色选择在线规划模型。四类协议完成模拟请求与响应测试，未实际调用付费服务。每个提议关联原调用、实际返回型号、参数、值、动作和时间。人工判定可关联采纳记录与单项证据。组合通过时单项命中率保持未知。全面路由、验证证据真实性和模型公平排名仍需独立实验。

## 05　工作台与验证

[2722abe](https://github.com/NormanNeumann/VisionLabAgent/commit/2722abed5eee086c2a05ddc4d2e57cecc0803e31)　提供 FastAPI 本地服务和轻量浏览器工作台。支持任务确认、逐步执行、继续运行、查看证据与 JSON 导出。前端当前为原生 HTML 与 JavaScript。React、TypeScript、ECharts 工作台及实时训练集成仍按设计规划。SSE 当前只回放已落库动作。

首次 GitHub Actions 测试的 FastAPI 链路通过，MySQL 重复导入失败。冲突定位到 multi 组种子 0 的第 128 步，mean_l1 为 0.23636120557785034。调整后 MySQL 将证据载荷保存为可无损往返的 JSON 文本，保留主键和可索引的结构化列，继续严格比较原值。未通过放宽容差消除冲突。早期试验库若已使用原生 JSON 列，建议另建空测试库后重新导入，保留历史库供核对。

## 验证记录

[修复提交 d3ea479](https://github.com/NormanNeumann/VisionLabAgent/commit/d3ea479bc1c1f8defc57477ac66222273191b2be) 的 [GitHub Actions 复测](https://github.com/NormanNeumann/VisionLabAgent/actions/runs/48137378418) 在 Python 3.12 和 MySQL 8.4 上通过全部 19 项测试，另有 1 条警告。五个离线验收探针通过。本地 Python 3.13 环境通过 17 项，另两项由 CI 覆盖。API 使用 TestClient，浏览器脚本通过语法检查，尚未完成真实浏览器端到端、真实模型与 GPU 训练验证。

## 下一阶段

- 接入合法可用的编码器权重、映射及逐图样本清单，按原始实现复跑。准备独立新样本后才讨论泛化。
- 将当前显式字段确认与 CRISP 草拟、审查、版本差异展示串联。扩充未决假设的动态生成、独立复核与人工消融请求。
- 在真实提供方接入前加入 API 金额预留和限额、租赁合同分摊、按模型的完整评测。外部检索、新代码隔离执行与正式 A/B 研究单独验收。

## 2026-12-10 · Module 2 下一阶段

基础测试采用 Astra / Sol 两种模型，复用同一 API 连接凭据。沿用 Astra 审查、严格研究和独立复核的预设，其余角色使用 Sol。当前 CLI 实际调用 clarify 和 research。其他角色的配置供后续实现使用，最终实验结论仍须由程序复算。

核对[原始实验固定版本](https://github.com/NormanNeumann/single-image-segmentation-showcase/tree/44b976c68dbad504c02f9370a6618092a13ca75d/experiments)后，确认已有三个种子的单图与多图编码器、两套配置对应的聚类中心、推理脚本、分区清单和逐图结果。确认集的 168 条配对记录覆盖 56 张图，41 张在所有种子上提升，1 张在所有种子上下降。图像 ADE_train_00018388 的逐图指标平均变化约为 −13.03 个百分点。该指标是当张图中存在的目标类别的平均 IoU，并非逐图天空 IoU。

首个里程碑是让分析器按样本 ID 和种子检索反例，规划器在执行前登记竞争假设、预期结果与判断条件，再由独立计分工具返回逐图混淆矩阵。每次根据结果更新假设并记录对应证据。先用历史 CSV 和冻结权重复核，再用独立样本检查迁移。用相同模型、工具和预算对比固定顺序与动态选查，统计经复验的故障诊断率、无故障误报、无效动作和耗时。

## 2026-12-10 · 路由纠正与逐图诊断

恢复产品推荐配置。Astra / Sol 临时测试独立保存在 routes.astra-sol.test.json，用户已有的 routes.local.json 使用原有映射。新增逐图诊断入口，在线计划的真实假设、事前预测、模型及调用 ID 与实际动作绑定。历史任务沿用原有展示逻辑。离线策略与应用外双模型试验的证据分别记录。[诊断结果](street-diagnosis.md)

SQLite 继续服务个人离线回放与 Colab 采集，MySQL 用于多进程共享任务、配额和模型调用记录。低延迟的本地只读检查目前在短事务中完成。未来将较慢训练或远端推理接入 Worker 时，使用短事务认领任务与预留额度，事务外运行，最后幂等提交证据和结算。大文件保存于文件或对象存储，MySQL 存索引、内容摘要和关联键。

## 2026-12-11 · 本机工作台接入自有实验

从工作台新建任务时可直接导入真实配对 CSV。任务绑定原始文本摘要与实际种子，通过同一 Harness 执行比较和独立复算。可从任务目录跨会话恢复、查看逐种子证据，导出报告与原始输入。CLI 和网页共用任务、计分与复核路径。数据格式与使用入口见[项目首页](../README.md)。

## 2026-12-11 · 大屏记录 Agent 决策和执行结果

为让研究者看清一次动作的依据和结果，Agent 在进入 Act 前写入分析摘要、决策摘要和时间戳，返回后以同一执行编号登记成功或失败。本地大屏按事件序号刷新，作品集公开回放一次类别映射诊断的检查、修复和反向复现，共六条事件。验证覆盖执行失败后重试，以及网页日志窗口独立滚动。[Agent 提交](https://github.com/NormanNeumann/VisionLabAgent/commit/f955f2ed7c34d9bb87ce2750cc4be641b1493419) · [监控与数据大屏](https://normanneumann.github.io/projects/visionlab/monitor/)

## 2026-12-11 · 确定三份产品文档的分工

《产品立项》用于快速了解项目背景与功能展望。《产品设计流大纲》作为当前需求基线，指导后续开发和验收，需求发生变更时同步修订。《设计与开发日志》持续记录各阶段的设计考虑、实施方法和更新内容。本次将大纲全文接入作品集，并在立项页提供大纲和日志的阅读入口。

## 2026-12-12 · 工业质检选型与首轮复现实验设计

**本次完成。** 核对行业调研、开源实现与数据说明，选定螺钉漏检诊断作为第二类视觉课题。Mordor Intelligence 估算，2025 年制造业占全球 CV 市场收入的 28.49%，检测与质量保证占应用收入的 41.08%。Grand View Research 在较窄的机器视觉市场估算质检占 44.0%。企业使用调查中，维修维护、产线监控或检查、质量检测分别占受访者的 34%、33%、32%。这些数据支持试点选题；客户需求与付费意愿仍待现场验证。[全球 CV 市场估算](https://www.mordorintelligence.com/industry-reports/computer-vision-market) · [机器视觉市场估算](https://www.grandviewresearch.com/industry-analysis/machine-vision-market) · [Panasonic Connect 企业调查，第 8 页](https://eu.connect.panasonic.com/sites/default/files/media/document/2024-04/Visions%20of%20the%20Future%20-%20How%20Computer%20Vision%20Technology%20is%20Transforming%20Industries.pdf#page=8)

| 开源项目 | 选型依据 | 拟验证的问题 |
|---|---|---|
| Anomalib / PaDiM，首选 | 预训练 ResNet-18 提取局部特征，从正常品估计各位置的特征分布，可输出整图异常分数和热图。[官方示例](https://github.com/open-edge-platform/anomalib/blob/main/examples/api/03_models/padim.py) | 用 MVTec AD 的 screw 类别检查细划痕漏检，先在本机测拟合耗时、峰值内存与推理延迟。 |
| Amazon Science / PatchCore，同数据对照 | 保存正常图像的代表性局部特征；作者示例使用 WideResNet-50 和 GPU 近邻检索。[作者实现](https://github.com/amazon-science/patchcore-inspection) | 在相同数据划分和误报约束下缩减特征库，观察内存、查询时间与分缺陷漏检数。 |
| ZXing-C++，低算力备选 | 支持生成、读取条码，有 Python 接口，无需训练视觉模型。[项目与接口](https://github.com/zxing-cpp/zxing-cpp) | 用已知内容的 Data Matrix 码分别改变模糊、分辨率和对比度，区分正确读取、拒读、误读；迁移到工位前补做实拍对照。 |

**首轮实验待执行。**

1. 固定 Anomalib 版本、权重、随机种子和样本清单。仅用正常拟合样本建立基线；另留正常图校准阈值。将带标注的评估图片预先划为诊断和封存复验两组，记录各缺陷样本数。这样得到的子集成绩单列，不冒充完整公开基准成绩。[数据、标注与评测脚本](https://www.mvtec.com/research-teaching/datasets/mvtec-ad)
2. 保存逐图原始分数、热图、配置与耗时。在诊断集上按缺陷类型查漏检，对照标注判断缺陷位置是否已有响应。若响应清楚，先重用已有分数检查降低阈值的误报代价；若小划痕处响应很弱，固定其他设置，只改变输入分辨率，按同一规则重新校准后做配对比较。每轮先登记预测和推翻条件。
3. 给固定顺序与 Agent 自选检查相同的数据、动作、模型和预算，记录得到可复验证据前的实验次数、人工时间与算力。独立评测程序在封存样本上复算锁定方案，报告各类漏检数、正常品误报数、各自分母和单图耗时。不能复验的解释保留为未决。
4. 公开数据用于按许可开展研究复现。进入工业现场后，以获准使用的工厂历史批次和现行质检结果建立基线，再对接单工位并行记录。按工件关联采图时间、预测、人工判定和批次，抽检放行件，并测量包含采集与传输的端到端延迟。扩围、停用与回退条件见[产品设计流大纲](product-plan.md)。

本次没有运行 PaDiM、采集工厂数据或改动执行器。下一项可核验的产物是螺钉任务书、数据划分清单和本机单类别基线记录。

## 2026-12-12 · 工作台改版与动态布局设计

### 已实现的工作台与复用边界

本机工作台已将实验预览、指标、训练监控与研究助手放在同一页。打开首页时，前端按预设布局读取建筑分割的历史数据。用户可以从天空 IoU 退步的提示直接发起逐图诊断，或调整验收判据后重新计算。当前布局由前端代码定义，助手使用本地规则，报告由程序根据任务快照生成。

| 部分 | 当前能复用什么 | 换课题时需要处理什么 |
|---|---|---|
| 工作台框架 | 项目库、任务书草稿、阶段模型配置、执行控制、决策时间线、证据与报告入口 | 可执行任务仍限历史回放、配对结果、逐图诊断与合成故障四种模式。工业质检目前提供任务书模板。 |
| 通用图表 | 监控接口能按任务返回曲线和图像帧，用户可选择视图与列数 | 实时曲线读取训练与验证损失。呈现学习率、吞吐量等指标还需要声明字段、单位和横轴。 |
| 分割专用视图 | 原图与掩码对比、逐种子 IoU、天空限降判据、逐图像素诊断 | 将这些组件和评测规则归入分割扩展。只有任务提供对应产物时才展示。 |

本轮已在桌面和窄屏检查界面，走通 CSV 导入、逐步执行、历史任务恢复、逐图诊断与报告生成。实时曲线和图像帧使用隔离测试数据验证。自动化测试 34 项通过，2 项因缺少独立 MySQL 测试库跳过。

### 设计决定 · 由可视化子智能体编排研究视图

保留项目导航、目标、预算、运行控制、助手对话和决策日志的位置。中央区域随研究阶段与可用证据调整。主 Agent 指明当前要回答的问题，实验执行器登记产物，Visualization Sub-Agent 选择视图、数据来源、排列方式和允许的交互。Report Sub-Agent 根据同一份证据整理结论、适用范围与复验步骤。二者可以共用模型，各自使用独立的 Skill 和上下文。

**计划按以下顺序实现。**

1. **组件注册表（Widget Registry）**。登记曲线、分布图、表格、热图、图像及文本对比等组件，注明所需输入和支持的交互。领域扩展可随 Skill 一并提供评测工具、专用视图和报告模板。
2. **实验产物规范（Artifact Schema）**。统一记录任务和版本、来源、数据划分、字段类型、单位、指标方向和访问范围，使图表与报告都能追溯到同一次实验。
3. **动态布局渲染器（Dynamic Layout Renderer）**。可视化子智能体只提交声明式配置。Harness 校验组件、字段、版本与权限，前端调用已注册组件。缺少产物时说明缺口，配置无效时保留上一次有效布局。用户可以固定、缩放组件，拒绝自动调整或恢复历史布局。
4. **可视化 Skill（Visualization Skill）**。初始化时突出研究问题与数据，训练时突出收敛和资源，诊断时突出反例与对照，交付时突出结论与证据。新产物出现、阶段切换、关键异常或用户要求分析时，按需重新编排。逐轮数值刷新、缩放与拖动由前端直接处理，避免每个 Epoch 都调用模型。

### 迁移验收计划

| 课题 | 中央区域应呈现的内容 | 验收重点 |
|---|---|---|
| 建筑语义分割 | 原图与掩码、类别 IoU、逐种子变化 | 迁入分割扩展后，用同一批输入核对现有指标、限降判断与证据链接。 |
| 工业螺钉漏检 | 异常热图、正常品与缺陷品的分数分布、阈值模拟 | 调整阈值时复用已有分数，联动显示漏检数和复检量。模拟结果与已冻结的验收结果分别标识。 |
| 图像分类与语言模型训练（后续走查） | 分类任务展示错分样本与混淆矩阵。nanoGPT 展示不同检查点的生成文本、验证集困惑度与每秒处理的 Token 数。 | 在没有分割掩码的项目中，工作台能按实际产物组织视图，保留核心交互和用户固定的布局。 |

首轮用建筑分割与工业质检检验同一套渲染器。记录新增组件、适配代码、人工配置时间和布局编排调用次数。若接入第二个课题仍需在首页按项目名称编写分支，回到组件与产物规范修订。以上动态编排和迁移验收均待实施。

## 2026-12-12 · 通用研究入口、参考实验与模型连接

首页改为问题输入和最近项目，原分割回放、街景诊断、合成故障及质检模板移入示例库。参考实验支持手动记录与任意表头 CSV。立项指标可带入实验，选择分组、配对、均值或逐条判定。研究和原始证据以版本保存。以前的本地草稿可在项目库主动导入。

增加本机研究与模型接口，连接可复用到六个对话阶段。默认在 Mac 上使用钥匙串，也可只在本次服务会话保管密钥。凭据只绑定已确认的服务地址。模型回复和用量按项目版本记录，研究者可选择附加证据与历史。通用实验执行器、外部仓库接入和训练尚未启动。

用两批订单服务数据复核均值与逐条验收。平均延迟从 102.5 ms 降到 98.5 ms，满足 100 ms 上限。吞吐量平均增加 3 r/s，但第二批只增加 1 r/s，未达到每批至少增加 2 r/s 的标准。桌面与窄屏走查覆盖项目恢复、配对明细、简报和连接设置。系统钥匙串使用无效占位文本验证写入与移除，四种在线协议通过模拟响应检查。没有向外部服务发送真实项目或使用付费密钥。

## 2026-12-14 · 研究工作台与 Agent 调度检查

本机 SQLite 环境中，旧大屏有 10 条采样。专用任务能显示曲线、图像和动作日志，普通研究缺少运行关联，直接查询返回 404。四条已有对话均按手选阶段发起。模拟主模型返回委派指令时，系统仅保存文本，未调用专家，预留委派接口返回 501。相关 35 项测试通过，说明原有功能正常，尚未覆盖目标工作流。

1. P0 先关联研究版本、运行和监控大屏，再统一主 Agent 对话，支持自主判断、编写委派任务和汇总意见，保留手动指定。
2. P1 建立分角色系统指令、专业 Skill 与任务约束，打通 GCE 运行和数据回传，登记调用用量并控制 GPU 预算。
3. P2 支持自主调参、消融和独立复验。开发集与封存集保持隔离，记录决策依据和可复查的结果。

## 2026-12-14 · 分阶段实施与验收

### P0　运行监控与主 Agent

通用研究和参考实验按版本关联运行。可选旧大屏采集库，保留任务决策、损失曲线、最佳验证步、mIoU、最新图像，支持放大、筛选和分栏。当前本机已单独建立「ZXing · 工业读码复验」，关联 ZXing-CPU-development-1214。旧采样 patch-example 可选，未改绑既有研究。

默认与主 Agent 对话。主模型判断直接答复或委派，编写子任务和目的。专家分别处理授权范围内的证据，主模型汇总冲突与下一步。手动角色可用于直接咨询。跨连接共享默认关闭，每轮可限制为一、三或四次模型调用，同一消息重发不会重复扣用调用次数。已接通 agent.message、agent.delegate、runtime.submit 和 costs.ledger。

### P1　角色、执行与预算

建立主 Agent 与九类专业角色的版本化指令。任务版本、调用上限、资料开关与路由摘要随本轮固定。记录模型、委派、耗时、报告用量和失败状态。使用合成工件划分问题进行小额测试，未发送真实研究资料。补齐 SOCKS 支持。DeepSeek Flash 两次在汇总环节因测试输出限制未返回正文，关闭该型号短对话的思考模式后，主模型、实验设计专家、主模型三次调用完整通过，共 1,175 Token。Astra 同流程通过，共 1,327 Token。各自用同一连接验证三个角色步骤，跨连接与双专家使用模拟测试。各次测试合计已报告 8,347 Token，含失败调用。使用独立临时库，测试对话不写入个人研究项目。

工作台可启动本地 ZXing，或向预先运行、无公网 IP、带指定标签的东京单卡 VM 提交两项工业质检实验。IAP 传输、单元和 GPU 状态回传、远端脚本时限、开发产物取回均已实现。远端部分只做模拟测试，没有创建或使用计费 VM。脚本时限不能停止实例计费。未接入实时金额账单。

### P2　开发集搜索、消融与独立复算

ZXing 在 264 张合成校准图上搜索八种组合，按误读数最少、正确数最多选出两倍放大且不拉伸。独立进程读取 PNG 并重做解码。以下同一批诊断数据来自 48 个编码，每个编码 11 张图，封存集保持关闭。

| 策略 | 正确 | 误读 | 拒读 |
|---|---:|---:|---:|
| 直接读 | 447 | 0 | 81 |
| 原方案，拉伸并放大三倍 | 490 | 0 | 38 |
| 仅拉伸 | 451 | 0 | 77 |
| 仅放大两倍 | 510 | 0 | 18 |
| 拉伸并放大两倍 | 492 | 0 | 36 |

PaDiM 和 PatchCore 支持开发分数层面的模型、阈值选择与消融，独立进程从分数表复算误报和漏检。仅用合成分数验证，尚未在真实螺钉数据或新工件上复验。调参入口由用户显式启用，模型不能自行启动云训练。

### 验证边界

72 项 Python 测试和 9 项 Node 测试通过。浏览器核对了主 Agent 默认入口、旧运行列表、放大大屏、预算页和消融结果。两张图、开发 ZIP、调参 JSON 均通过带令牌的接口读取。Cloud SQL 管理接口显示实例在运行，当前执行环境无法建立数据库连接，扩大权限的请求被环境策略拒绝。本机备用 MySQL 8.4 初始化崩溃，三项 MySQL 测试留待可连接的专用测试库验证。

## 2026-12-16 · 工业视觉实验迁往 GCE

工位 Mac 仅承担提交、传输、回传校验与展示。工作台和 CLI 的 ZXing 改用云端 CPU，PaDiM 与 PatchCore 使用同一张 T4 串行执行。搜索、消融和独立复算移到远端脚本内，未通过实例和环境检查时停止。新增运行中实例查询、远端锁、命令超时、作业编号与断线后取回成功结果的入口。实例创建方案只打印待审查的命令，工作台不会创建计费资源。

本次通过 17 项控制逻辑、参数、接口和模拟传输检查，以及前端脚本语法检查。未运行本机训练、图像解码、优化和复算。控制台查看时项目实例列表为空。尚待确认 T4 配额、网络、镜像和实际实例。首次云端验收优先核对 ZXing 开发包与独立复算，再验证真实 GPU 和断线恢复。详见 [GCE 运行手册](gce.md)。

### 2026-12-16 · T4 首次云端分配检查

已核对项目全局 GPU 配额 1、东京 T4 配额 1，提交前占用均为 0。通过 Google Cloud Shell 选定官方 PyTorch 2.9 / CUDA 12.9 / NVIDIA 580 镜像。实例设置为单 T4、无公网 IP、无服务账号、100 GB 标准持久盘、25 分钟后 STOP，低于首测 30 分钟的上限。无服务账号的创建命令须同时指定 --no-scopes，已修正计划生成器。

东京 asia-northeast1-a 与 asia-northeast1-c 的 n1-standard-4、n1-standard-2 及 n1-highmem-2 组合均收到 ZONE_RESOURCE_POOL_EXHAUSTED。最后核对实例与同名磁盘为空。配额审批与可用区即时库存应分别记录，创建过程中暂时出现的 STOPPING 不算启动成功。

启动检查脚本见 [t4_smoke.sh](../scripts/t4_smoke.sh)。以 12 张随机输入构造逐像素二分类目标，用小型卷积网络做 41 步更新，在另外 8 张合成图上核对正确率。通过条件为在 T4 上实际完成 CUDA 计算、损失下降、验证准确率超过 95%。脚本语法验证不能替代 GPU 运行结果。该测试只用于确认硬件和训练环境，不能作为真实分割效果或工业任务验收结果。


<a id="v03"></a>

## 2026-12-17 · v0.3 自主研究与云端读码复验

### 本次解决的问题

上一阶段通过放大两倍把开发集读对数提高到 510/528，仍有 18 张拒读。我们要验证工作台能否根据失败样本改换实验方向，并在新编码上独立复验。研究目标规定，候选必须增加读对数，误读和新增失败均为零。

第一轮在 GCP Cloud Shell CPU 上依次测试六项替换方案，全部出现新增失败。降噪方案挽回了 13 张，却让原本读对的 42 张失败，控制器保留原方案。开发者据此在两轮之间加入「仅拒读时降噪重试」动作。第二轮控制器观察到降噪同时带来挽回和退步，自动选择新动作、冻结配方并触发独立进程复算。两轮均采用证据规则，没有调用付费模型。

### 结果与取舍

| 数据分区 | 读对数 | 拒读数 | 误读与新增失败 |
|---|---:|---:|---|
| 既有开发集，48 个编码 | 510 → 523 / 528 | 18 → 5 | 均为 0 |
| 首次新编码复验，48 个编码 | 519 → 527 / 528 | 9 → 1 | 均为 0 |
| 冻结后追加五组，240 个编码 | 2,583 → 2,628 / 2,640 | 57 → 12 | 均为 0 |

追加五组的正确率由 97.84% 提升到 99.55%，拒读减少 78.95%。七组共 336 个不同编码，每个编码生成 11 张相关变体。第三次解码增加了最坏情况下的工作量，首次复验 P95 由 0.837 ms 增至 0.862 ms。上线前仍需用实拍批次验证误读率、拒读子集耗时与 P99。

### 工作台更新

- 项目内支持自动推进或逐步批准。研究记录保留假设、预测、反证条件、实际结果、挽回及新增失败样本。示例库可回放两次运行，导出 Markdown 和 JSON。
- 在委托中绑定项目版本、云端目标、候选动作、预算与停止条件。只有确认执行命令未发出时才允许续交。发出后失联只取回原结果。恢复时重新检查版本与回执。
- 可选主 Agent 直接规划或委派同连接内最多两位专家。每轮最多四跳，整个委托最多八次调用，逐跳记录用量与失败。越界计划会暂停，用户可以改用规则继续。
- CPU 与 GPU 独立探测解释器和依赖。读码仅使用云端 CPU，未在 Mac 上运行图像实验。SQLite 保持默认，未重建 Cloud SQL。

### 验证范围和未决项

云端中间版本通过 124 项 Python 测试和 9 项 JavaScript 测试。另用临时 MySQL 8.0.46 完成 4 项集成测试，已确认数据库进程关闭。MySQL 8.4 镜像拉取未完成。最新定向回归 102 项通过，与前述测试有重叠。页面交互用临时 FastAPI 服务和 jsdom 验证，模型委派与 IAP 传输使用模拟接口。

T4 创建请求配置 25 分钟自动停机并保留磁盘。前 13 次新增尝试明确返回容量不足，后续控制台连接中断，未确认最终分配、停机、磁盘或赠金抵扣情况。云端 CPU 复验不能证明专用实例的 GPU 或 IAP 链路已验证。

[完整验收记录](v0.3.md) · [首次运行](evidence/vl03-first-run.json) · [冻结复验](evidence/vl03-confirmed.json) · [追加五组](evidence/vl03-replicates.json) · [云端运行手册](gce.md)


<a id="v04"></a>

## 2026-12-17 · v0.4 开发预览

**本版目标**是让研究者从自己的问题和资料出发，走完一次有证据可核对的研究。建筑分割、工业读码和螺钉质检用于检验流程。代表案例只要能在约定容差内复现上游结果、验证不同方法达到相近或更好的质量，或在满足质量要求时降低开销，即可结束该案例。另行记录全过程是否需要人工干预。

### 工作台变化

- **新建研究**从研究问题开始。研究项目内新增「资料与计划」「实时大屏」「轮后分析」。原有 ZXing 委托与 GCP 接口收进「验证案例与保留接口」，暂停云端联调。
- **资料与计划**支持选择脱敏文本或授权只读检索公开 GitHub 仓库。按项目版本保存命中片段、文件名与行号，仓库资料保留提交号。用户可先检查片段，再授权模型生成计划。每一步列出预期、否决条件和引用，缺失的依据单独列出。
- **实时大屏**根据日志中的数值指标自动绘图，支持自动、单列、双列布局与展开查看。可以导入 JSONL 快照，支持文件访问的浏览器还可每两秒检查一次选定文件。跨机器使用时，日志需要先同步到浏览器可读的位置。
- **轮后分析与报告**按数据分区比较各轮结果，展示假设、参数、耗时、约束和相对基线的变化。实验报告只关联指纹匹配的计划。独立实验机的报告补充了研究问题、预期、否决条件、引用位置与待核实项。

### 执行与排障

独立 Linux 实验机可以根据开发结果选择已登记的候选，在允许范围内调整数值参数，再冻结配置并独立复验。若没有合格候选，仅复核原始基线。执行入口需预先审阅，当前不自动执行陌生仓库代码或模型新写的结构。

| 问题 | 调整与结果 |
|---|---|
| 复验从结果事件读到空配置 | 改用该轮开始时登记的配置，核对候选、参数和复验分区。中断日志不会产生通过结论 |
| 首次检索超分辨率项目时漏掉 PSNR 计算 | 增加指标缩写、源码标识符和命令参数检索。发现默认测试批量为 10，示例为 100，按批计算后再平均可能影响 PSNR。后续应先固定预测验证评测口径 |
| 部分采样缺少某项指标，折线仍跨过缺口 | 在缺失处断开该指标的曲线，保留其他指标与真实的零值 |

### 验证范围

| 证据 | 本轮结果 | 仍待验证 |
|---|---|---|
| 自动化检查 | 133 项 Python 定向检查、13 项 JavaScript 检查通过。另有 3 项涉及实验计算的测试未执行 | 真实模型驱动新实验，记录首次需要人工介入的位置 |
| 跨模块联调 | 用模拟模型与受控回执走通检索、计划、选型、增量日志导入、冻结复验和报告 | 新实验的复现精度、效率收益和全程自主性 |
| 陌生项目走查 | 从 GitHub 连接器取得 PyTorch 超分辨率项目 7 份真实资料，使用工作台检索，由开发助手推理。校验了引用编号 | 工作台直连公开仓库与真实模型的完整流程，以及引用是否充分支持结论 |
| 历史数据预览 | 脚本检查覆盖 6 组训练记录、5 种读码指标、5 轮对比。两个项目分别展示 | 真实浏览器排版、交互与首次使用体验 |

本轮未启动 GCP、未调用付费模型，也未在 Mac 上执行新训练。示例库展示已有记录。真实模型全自动运行新实验的验收仍然开放。

### 首次用户试用 · 待反馈

先让试用者自行完成一个研究任务，再核对其理解。重点记录首次卡住的位置、当时预期、界面实际反馈、是否需要帮助，以及能否分辨历史回放、研究建议和实际运行结果。因缺少授权、数据或实验机而未尝试的步骤单列为「未验证」。

[实现说明与待验收项](v0.4.md) · [陌生项目资料走查](../validation/super-resolution-review.json)


<a id="v041"></a>

## 2026-12-17 · v0.4.1 工作台重构、执行开关与统一额度机制

### 背景与驱动原因

基于 [首次用户体验测试报告（CV 研究者视角）](visionlab_ux_test_report.md) 的实测结果，v0.4 预览版存在三类核心阻断与体验断层：① Mac 端执行被硬拦截且缺少界面运行入口与 JSONL 协议示例；② 默认主模型触顶固定 `2400` 输出上限失败后触发 HTTP 409 重试死锁且隐藏报错原因；③ 新旧监控面板与 GCP 保留入口在同页堆叠，「资料与计划」「研究对话」「实验报告」上下文割裂且对话/报告未渲染 Markdown。本轮围绕三项产品决策完成后端机制升级与前端全面重构。

### 一、执行环境硬约束开关（Mac 本地轻量 / Google Colab GPU / 保留 GCP）

所有计算环境继续保持**服务端硬约束**，默认关闭防误触发，但统一收敛为持久化策略（SQLite `model_settings` 表 `id = "execution_policy"`），可在顶栏状态胶囊、「设置与模型」与研究页内直接开关：

| 环境策略 | 默认状态 | 硬约束与能力说明 |
|---|---|---|
| **Mac 本地轻量执行** (`allow_local_mac`) | 关闭（锁定） | 开启后允许在 macOS 运行轻量实验，服务端强制校验单次时限（`local_mac_max_minutes`，1–60 分钟，默认 10）与候选轮次上限（`local_mac_max_trials`，1–8 轮，默认 3）。UI 支持选择内置 `validation/digits.py` 或人工审阅过的本地 `.py` 适配器，勾选授权后直跑并实时回写 JSONL 至大屏。CLI 同步新增 `--allow-local-mac` 显式开关。 |
| **Google Colab GPU** (`colab_enabled` / `colab_gpu`) | 关闭（默认 `T4`） | 支持在 `T4` / `A100` / `CPU` 间切换。开启后可下载仓库内 3 份 `.ipynb` 模板（PaDiM / PatchCore / ZXing），并生成内嵌 `torch.cuda.get_device_name(0)` 硬件断言与 JSONL 自动下载的一键 Colab 执行单元。 |
| **GCP 云端计算** (`gcp_enabled`) | 关闭（暂缓保留） | 完整保留原有 GCE 实例查询、配额检查、PaDiM/PatchCore/ZXing 提交与 v0.3 自主读码闭环入口；策略显式锁定为关闭时，`/gce/quota`、`/runtime/instances` 与 `/items/{item}/run` 均返回 `403` 防误操作，后续成熟版可一键解锁恢复。 |

### 二、统一 `k tokens` 合并额度与权限隔离二次确认重试

- **推理与输出合并限额（单位 `k tokens`，范围 `1–32`）**：不再拆分推理额度与正文输出额度，单次调用统一以 `limit = limit_k * 1000` 传入模型服务（`max_output_tokens` / `max_completion_tokens` / `max_tokens` / `maxOutputTokens`）。
- **分阶段推荐预设**（可在「设置与模型」全局调整、一键「恢复推荐额度」或「全部跟随默认连接」，并支持在计划生成与对话发送前逐次微调）：

| 任务类型 | 阶段 | 推荐额度 |
|---|---|---:|
| 长文本推理 | `plan`（三阶段研究计划） | `8 k` |
| 长文本推理 | `strict` / `research` / `verify` / `write` / `implement` | `6 k` |
| 中等分析 / 主控协调 | `literature` / `training` / `review` / `main` | `4 k` |
| 短对话输出 | `clarify`（需求澄清） | `2 k` |

- **项目级常规预算**：`Study` 新增选填 `token_budget_k`（1–5000 k tokens），常规调用前校验是否超限，在「用量与预算」展示进度条与输入/输出细分。
- **失败调用显式二次确认重试（`RetryConfirmation`）**：
  - 未经二次确认的重复提交继续返回 `409`（保持幂等防重）；
  - 仅对**当前 `(item, revision)`**、匹配操作类型/证据包/阶段且 **`status == "失败"`** 的账本记录开放重试（`完成` / `调用中` 或跨项目/跨版本一律拦截返回 `403`/`404`/`409`）；
  - 请求必须携带与账本记录一致的 `confirmed_reason`（不匹配返回 `422`）以及显式风险确认 `ack_overage_risk: true`（未确认返回 `403`）；
  - 重试记录独立落账（`is_retry=true`、`retry_of=<failed_call_id>`、`excluded_from_quota=true`），**不计入本研究的常规 Token 额度限制**，在「用量与预算」与「实验报告」中单独列示为「重试超额 Token（不计入额度）」。

### 三、前端全面重构与上下文/体验打通

- **信息架构重组**：研究详情页收敛为「精简研究目标约束条 + 5 标签统一工作流（资料与计划 / 实验执行与实时大屏 / 轮后分析 / 参考实验 / 活动与账本）+ 右侧可展开阅读的研究对话」。旧版 SQLite 采集大屏收进「活动与账本 → 旧版采集监控」，GCP 保留入口收进「实验执行与实时大屏 → GCP 云端计算（保留）」。
- **零依赖安全 Markdown 渲染**：新增 [markdown.js](../web/assets/markdown.js)（纯 DOM 构造，零 `innerHTML`，完全符合现有 CSP），统一渲染「研究对话」与「实验报告」中的标题、加粗、行内代码、代码块、列表、引用与 GFM 表格；统一全站日期格式为 `YYYY/MM/DD HH:mm:ss` 与智能小数精度展示。
- **全链路上下文打通**：
  - 资料检索（[grounding.py](../visionlab/grounding.py)）补齐 `.json`/`.cfg`/`.ini`/`.sh` 扩展名，支持粘贴完整 GitHub URL 自动归一化为 `owner/repo[/subpath]`，并扩充训练/特征/损失关键词召回核心代码段；
  - 「研究对话」（[assistant.py](../visionlab/assistant.py) `Question`）新增 `include_studio_evidence`、`include_studio_plan`、`include_studio_trace`，前端检测到对应产物后自动勾选带入；
  - 「实验报告」纳入 v0.4 三阶段研究计划、待核实项、引用来源、轮后运行摘要、参考实验达标表格、Markdown 对话与常规/重试超额 Token 账本摘要。
- **全站体验与生命周期修复**：新增研究/参考实验删除接口（`DELETE /api/research/items/{item}`）及项目库搜索、达标徽章；编辑研究新增版本隔离预警；CSV 导入继承变化量指标时自动切至「对比两组结果」并智能预选分组/配对列；计划引用编号改为横向 pill；修复 `#models` 深链、顶栏返回工作台、示例库互斥切换及 `/favicon.ico` 404。

### 四、接口与文件维护清单

| 类型 | 路径 / 端点 | 用途 |
|---|---|---|
| 后端新增接口 | `GET/POST /api/research/execution-policy` | 读写 Mac 本地 / Colab GPU / GCP 硬约束开关 |
| 后端新增接口 | `POST /api/research/items/{item}/studio/run-local`、`GET .../run-local/status` | 受策略保护的 Mac 本地轻量实验执行与状态轮询 |
| 后端新增接口 | `GET /api/research/items/{item}/studio/colab`、`GET /api/research/notebooks/{file}` | Colab T4/A100 执行单元生成与内置 Notebook 下载 |
| 后端新增接口 | `GET .../studio/templates/jsonl`、`GET .../studio/templates/adapter` | 下载可导入的示例 JSONL 与最小 `adapter.py` 脚手架 |
| 后端新增接口 | `DELETE /api/research/items/{item}`（及 `POST .../delete`）、`GET /favicon.ico` | 删除研究/参考实验（自动解除子实验关联）与站点图标 |
| 后端扩展模块 | [assistant.py](../visionlab/assistant.py)、[studio.py](../visionlab/studio.py)、[research.py](../visionlab/research.py)、[grounding.py](../visionlab/grounding.py)、[pipeline.py](../visionlab/pipeline.py)、[monitor.py](../visionlab/monitor.py)、[jobs.py](../visionlab/jobs.py)、[api.py](../visionlab/api.py)、[run_study.py](../scripts/run_study.py) | 统一 `k tokens` 额度、二次确认重试权限隔离、上下文注入、策略硬校验与行号级 JSONL 报错 |
| 前端重构与新增 | [index.html](../web/index.html)、[markdown.js](../web/assets/markdown.js)、[models.js](../web/assets/models.js)、[fieldwork.js](../web/assets/fieldwork.js)、[research.js](../web/assets/research.js)、[dashboard.js](../web/assets/dashboard.js)、[intake.js](../web/assets/intake.js)、[tasks.js](../web/assets/tasks.js)、[workbench.js](../web/assets/workbench.js)、[base.css](../web/assets/base.css)、[research.css](../web/assets/research.css)、[fieldwork.css](../web/assets/fieldwork.css) | 视觉与布局全面重构、Markdown 渲染、策略开关、额度控制与二次确认重试弹窗 |
| 新增测试文件 | [test_v05_redesign.py](../tests/test_v05_redesign.py)、[markdown.test.cjs](../tests/markdown.test.cjs) | 覆盖执行开关硬约束、k-token 额度、重试权限隔离与超额不计入、上下文打通、删除与格式化 |

### 五、验证结果与未决项

| 验证项 | 本轮结果 | 说明与边界 |
|---|---|---|
| Python 自动化测试 | **173 passed, 4 skipped**（含新增 6 组端到端单测） | 原有全部 168 项测试零回归；4 项为缺少独立 MySQL/云端库跳过 |
| JavaScript 单元测试与语法检查 | **16 passed, 0 failed**，全量 `web/assets/*.js` 语法通过 | 覆盖 `endpoints`、`measurements`、`telemetry`、`markdown` |
| 真实 Chrome 浏览器端到端验收 | 在隔离 SQLite 副本上实测全部页面、弹窗、Mac 本地轻量 CV 训练直跑（实时 5 曲线 + 轮后分区对照）、Colab A100 单元、GCP 保留锁、Markdown 对话、统一报告与 390px 窄屏 | 全程 **0 控制台报错、0 HTTP 4xx/5xx 错误**；390px 移动端 `scrollWidth === clientWidth` |
| 仍待后续实测项 | 真实 Google Colab T4/A100 跑通并导回大屏；使用新 `8k` 额度对真实推理模型（如 `gpt-6.3-astra`）执行一次真实计划生成或二次确认重试 | 本轮验证未消耗额外付费 API，未操作 GCP |

<a id="v042"></a>
## 2026-12-17 · v0.4.2 成熟产品重构检查、示例库重塑与半自动踩坑任务书治理演示

以“项目无关、过程透明可追溯、可控治理的成熟个人研究工作台”为标准，对全库产品设计、前端页面、后端接口与仓库产物执行了系统性的重构审查，形成结构化审查表单[成熟产品重构检查表单](product-refactor-audit.md)，并在本轮落地前端去冗余与旗舰半自动治理案例。

### 一、系统性重构审查表单要点

详见 [docs/product-refactor-audit.md](product-refactor-audit.md)，按四类形成可追踪清单：

- **应立即删去（前端产品表面，8 项，本轮已全部落地）**：示例库「四类分割专用工具」及 4 个旧领域/重复案例按钮、项目库「工具运行记录」、整套旧版 `#run-view` 建筑分割双工作台与 `#editor`/`#details` 弹窗、无用图片 `web/assets/segmentation.jpg` 及约 120 行专用分割 CSS、旧报告下载分支与 README 中的四类分割专用工具入口。
- **应择期剥离 / 归档（后端遗留与仓库杂项，9 项，暂缓以保障 173 项测试零回归）**：v0.1/v0.2 建筑分割内核（`agent.py`/`datasets.py`/`diagnosis.py`/`metrics.py` 等及 `/api/tasks/*`）、早期街景数据与探针脚本、已停用 Cloud SQL 启动脚本、硬编码邻库 `VL_LEGACY_DB` 与包内 `visionlab/metrics.sqlite3`、根目录测试路由与 `artifacts/*.zip`（17+ MB）、`zxing`/`screw` 专用执行表单与 v0.3 ZXing 硬编码循环栈、早期设计文档归档。
- **应修改 / 优化（11 项）**：本轮完成示例库三案例重塑、面板严格互斥与文案统一（O-01–O-03）；下一阶段推进 v0.4 `Contract` 多指标护栏、AST 符号索引 + 手动钉选、Token 费用单价折算与缓存命中展示、Colab 签名结果包回填、GCP 通用 `adapter.py` Worker 化等。
- **当前仍缺失（9 项）**：运行时真实「任务书修正提案（Charter Amendment）」协议、三档策略（Copilot / Supervised / Autonomous）服务端硬治理、Web UI 驱动的通用 LLM 多轮自主闭环、陌生仓库 `adapter.py` 辅助生成与自检、确定性 CV 陷阱探针、长任务断点续跑与异步通知、真实多模型节费 Benchmark。

### 二、前端去冗余与示例库精简实操

- **删除与精简**：
  - [web/index.html](../web/index.html)：删去「四类分割专用工具」卡片、4 个旧示例按钮（`建筑分割回放`/`街景逐图诊断`/`类别映射诊断`/`工业质检任务书`）、项目库「工具运行记录」区块、整套旧 `#run-view` 视图、`#editor`/`#details` 弹窗及旧报告 `#downloads`/`#full-report` 分支（净减 135 行）；
  - [web/assets/tasks.js](../web/assets/tasks.js)（194 → 36 行）、[web/assets/studio.js](../web/assets/studio.js)（418 → 116 行）、[web/assets/workbench.js](../web/assets/workbench.js)（276 → 89 行）、[web/assets/workbench.css](../web/assets/workbench.css)（177 → 24 行）：剥离所有 `/api/tasks` 轮询、四类分割预览与旧规则聊天死代码，仅保留通用 DOM/路由、SVG 图标、曲线绘制与统一工作台控制；
  - 删除无用静态资源 `web/assets/segmentation.jpg`；同步清理 [web/assets/research.js](../web/assets/research.js) 与 [README.md](../README.md) 中的旧版“工具运行 / 四类分割专用工具”表述。
- **示例库收敛为 3 项代表性能力案例**（严格互斥展开，新增深链 `#examples/governance`）：
  1. **半自动治理 · 踩坑任务书纠错**（本轮新增旗舰案例）；
  2. **自主决策与闭环复验 · v0.3 实测**（保留，兼容 `tests/loop_ui.cjs`）；
  3. **通用遥测与分分区对照 · v0.4**（保留，兼容 `scripts/preview_studio.py` 离线预览构建）。

### 三、新增旗舰案例：半自动治理 · 踩坑任务书检出与修正请求

新增离线交互模块 [web/assets/governance_demo.js](../web/assets/governance_demo.js)（纯 DOM 构造，零 `innerHTML`，零 API 费用）及配套样式（[web/assets/fieldwork.css](../web/assets/fieldwork.css)）：

1. **刻意越过立项审查载入踩坑任务书 v1**：向研究者明确说明本例故意跳过 VisionLab 任务书编制阶段，直接载入含两处高频 CV 漏洞的工业表面缺陷 4 分类任务书 v1（① 先 4× 离线增广再随机划分 70/15/15；② 仅以单种子总 `val_acc ≥ +5.00 pp` 作为替换唯一门槛），并锁定 **半自动（Supervised）** 策略边界。
2. **表面达标 vs 独立审计检出双漏洞**：候选 `C1` 按 v1 口径取得 `val_acc 71.40% → 82.80% (+11.40 pp)` 表面达标；但 Agent 确定性探针触发独立审计后检出：① `source_image_id` 跨 split 泄漏 **82/240（34.2%）**（`audit_split_001`）；② 关键高危类「低对比度暗斑」在 3 个随机种子全部退步（`-10.20 / -13.80 / -8.90 pp`，均值 **`-10.97 pp`**，`diag_seed_002`），自动拦截 C1 替换。
3. **半自动暂停 · 请求研究者批复修正任务书（绝不代改或代执行）**：展示 4 项条款的 **v1 → v2 结构化修订 Diff 与证据 ID**，提供双分支人工决策按钮，并支持导出完整审计轨迹 JSON：
   - **批准修正为任务书 v2 并重新执行**：签发 `v2` → 重建零泄漏源图隔离划分 → 复测暴露 `C1` 真实增益仅 `+2.10 pp` 正式淘汰 → 转向 `C2`（局部限幅 CLAHE + 仅训练集在线增广 + 适度类别加权）并在 120 张独立源图封存集上通过全部护栏（`val_acc +7.60 pp`、`低对比度召回 +14.20 pp`、最差单类 `-0.80 pp`、泄漏 `0.0%`）；
   - **驳回修正 · 维持原 v1 并记录人工覆写**：严格尊重人类否决权，不改动任务书或划分并终止后续运行，同时写入不可篡改的风险留痕，禁止将结果标注为「通过独立复验」。

### 四、验证结果

| 验证项 | 本轮结果 | 说明 |
|---|---|---|
| Python 自动化测试 | **173 passed, 4 skipped**（7.85s） | 后端与既有契约零回归 |
| JavaScript 单元测试与语法检查 | **19 passed, 0 failed**，全量 `web/assets/*.js` 语法通过 | 新增 [tests/governance_demo.test.cjs](../tests/governance_demo.test.cjs) 覆盖半自动暂停不可绕过、批准升级 v2、驳回人工覆写留痕与重置 |
| 独立预览页构建回归 | `scripts/preview_studio.py` 构建烟测通过（57,218 bytes） | `validation.js` 对 `#gov-demo` 互斥做空安全保护 |
| 真实 Chrome 端到端实测 | 在隔离 SQLite 副本（端口 8766）验证项目库清理、示例库 3 案例精简、踩坑任务书 5 阶段交互（批准 v2 与驳回覆写双分支）、三案例互斥与 `#examples/governance` 深链 | 全程 **0 控制台报错、0 页面异常、0 HTTP 4xx/5xx 错误** |

### 五、文档体系建立与文件增删改清单（供多 Coding Agent 接力协作）

为明确“产品基线 / 迭代计划 / 实操日志 / 清理表单”的边界，本轮建立了独立开发计划文档并完成了全套文档互链：

#### 1. 文档增删改记录

| 动作 | 文件路径 | 定位与变更说明 |
|---|---|---|
| **新增** | [docs/roadmap.md](roadmap.md) | **持续维护的开发计划与版本路线图**（v0.4.3 运行时半自动治理与探针 → v0.4.4 Skills 目录化与标准 MCP 权限门控 → v0.5 通用自主闭环与节费 Benchmark → v0.6 通用云端 GPU 与通知 → v0.7–v1.0 记忆与策略学习），文末附计划变更记录表 |
| **新增** | [docs/product-refactor-audit.md](product-refactor-audit.md) | **成熟产品重构检查表单**，共 37 项（A1 本轮前端删除 8 项 / A2 后续后端与仓库清理 9 项 / B 修改优化 11 项 / C 缺失能力 9 项），明确每项文件路径、依赖原因与建议批次 |
| **新增（v0.4.1 前置）** | [docs/visionlab_ux_test_report.md](visionlab_ux_test_report.md) | 首次 CV 研究者端到端 UX 测试报告（v0.4.1 改造直接依据） |
| **修改** | [docs/development.md](development.md) | 追加 v0.4.1、v0.4.2 完整实操与验证记录，顶部新增 `roadmap.md` 与 `product-refactor-audit.md` 导航链接 |
| **修改** | [docs/product-plan.md](product-plan.md) | 保留作为**产品设计流大纲与长期需求基线**，顶部增加跳转至 `roadmap.md` 与 `product-refactor-audit.md` |
| **修改** | [README.md](../README.md) | 顶部升级至 v0.4.2 摘要并链接 `roadmap.md` / `product-refactor-audit.md`；移除已下线的「四类分割专用工具」章节，替换为 3 项代表性示例库说明 |
| **删除** | *（本轮无文档删除）* | 早期文档 `docs/design-v0.2.md`、`docs/design-v0.2.html`、`docs/street-diagnosis.md` 暂留原位，计划在 v0.4.3 统一归档至 `docs/archive/` |

#### 2. 本轮（v0.4.2）代码与静态资源增删改记录

| 动作 | 文件路径 | 说明 |
|---|---|---|
| **新增** | [web/assets/governance_demo.js](../web/assets/governance_demo.js)、[tests/governance_demo.test.cjs](../tests/governance_demo.test.cjs) | 半自动「踩坑任务书检出与修正请求」离线交互演示模块及 3 组 Node 状态机单元测试 |
| **删除** | `web/assets/segmentation.jpg` | 已下线的四类建筑分割预览图（全库代码已无引用） |
| **修改 / 精简** | [web/index.html](../web/index.html)、[tasks.js](../web/assets/tasks.js)、[studio.js](../web/assets/studio.js)、[workbench.js](../web/assets/workbench.js)、[workbench.css](../web/assets/workbench.css)、[research.js](../web/assets/research.js)、[validation.js](../web/assets/validation.js)、[loop.js](../web/assets/loop.js)、[fieldwork.css](../web/assets/fieldwork.css) | 去除四类分割专用工具、工具运行记录与旧 `#run-view` 双工作台遗留；三示例面板互斥并新增 `#examples/governance` 深链与治理演示样式 |

#### 3. 其他 Coding Agent 接力协作备忘

1. **接手阅读顺序**：① 本日志最新章节 → ② [docs/roadmap.md](roadmap.md)（确认下一个目标版本，当前推荐 `v0.4.3` 或 `v0.4.4`）→ ③ [docs/product-refactor-audit.md](product-refactor-audit.md)（确认已删项与暂缓项依赖）。
2. **Git 工作区状态**：截至 2026-12-17 15:25，v0.4–v0.4.2 的代码与文档改动仍处于未提交状态（`git status` 可见），开始新改动前建议先确认是否需要按阶段 `git commit`。
3. **核心技术不变量**：
   - 前端严守现有 CSP：禁止 `innerHTML` 与内联脚本，所有 DOM 均通过 `el()` 构造；
   - 保持 `GET /api/workbench/interfaces` 与 `scripts/preview_studio.py` 兼容（`validation.js` 需对非预览页 DOM 做空安全判断）；
   - 在 v0.5 正式迁移历史测试前，不要删除后端 `/api/tasks/*` 或 `visionlab/loop*.py`，以维持现有 173 项 Python 测试零回归；
   - 推荐验证命令：`.venv/bin/python -m pytest -q`（Python 3.12 虚拟环境）与 `/opt/homebrew/bin/node --test tests/*.test.cjs`；
   - 每完成一轮迭代后，请同步更新 [docs/development.md](development.md)（实操与测试结果）与 [docs/roadmap.md](roadmap.md)（状态变更与计划变更记录）。
