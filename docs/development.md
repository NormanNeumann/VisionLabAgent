# VisionLab Agent · 开发记录

2026-12-09　｜　[设计基线 v0.2](design-v0.2.md) · [HTML 阅读版](design-v0.2.html) · [启动与复现](runbook.md)

本页按实施顺序追加，保留当时能验证的范围。设计版本号标识方案迭代，工程进度由可运行能力和测试界定。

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
