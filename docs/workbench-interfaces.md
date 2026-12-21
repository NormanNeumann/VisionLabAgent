# 本地研究工作台接口

双击仓库根目录的 `start.command`，浏览器将打开 `http://127.0.0.1:8765/`。设置 `VL_PORT` 可指定其他端口，`VL_NO_BROWSER=1` 可只启动服务。通用任务书、参考实验、原始 CSV、对话、连接元数据和阶段映射保存在所选的 SQLite 或 MySQL 主库。云数据库版使用 `start-cloud-sql.command`，默认端口为 8766。macOS 钥匙串或服务进程负责保管密钥。

## 研究与模型服务

以下路径均以 `/api/research` 开头。读取和写入都需要当前工作台的 `X-VisionLab` 头。服务仅供单用户在回环地址运行。本机其他进程也可能访问该服务，工作台令牌不能替代操作系统的用户隔离。

| 方法与路径 | 行为 |
|---|---|
| `GET /`（省略尾部斜杠） | 返回当前研究和实验，按更新时间降序排列，排除原始 CSV。 |
| `POST /studies`、`POST /experiments` | 新记录传入唯一 ID 和版本 0。编辑时传入当前版本，过期时返回 409。后端按原始输入重算，保留快照和原文摘要。 |
| `GET /items/{id}/history` | 返回当前记录、版本快照和相应对话。 |
| `GET /items/{id}/{version}/source` | 按版本读取原始 CSV，包括 BOM 与换行。 |
| `GET /models`、`POST /models` | 查询或更新连接配置。新密钥只用单独的 `X-Model-Key` 请求头提交，接口不返回密钥。 |
| `POST /models/routes` | 选择默认连接与各阶段覆盖项。 |
| `POST /models/{id}/test`、`POST /models/{id}/remove` | 前者发送固定短消息，不附研究内容。后者移除本机连接与密钥，不会撤销供应商的密钥。 |
| `POST /items/{id}/messages` | 请求包含消息 ID、文本、阶段、记录版本、路由摘要和附带内容选项。成功后保存回复、模型及供应商返回的用量。相同消息 ID 的同一次成功请求返回已存结果。 |

### 凭据与传输

新建连接时，前端根据 Base URL 和协议生成完整地址并显示预览。Chat Completions 和 Responses 分别追加 `/chat/completions` 和 `/responses`，Anthropic 和 Gemini 分别使用 `/v1/messages` 和 `/v1beta/models/{model}:generateContent`，已有版本前缀会保留。手动模式直接使用完整地址。两种方式向 `POST /models` 提交的 `url` 都是最终地址。已有连接的地址只读，不重新拼接。

macOS 使用 `keyring.backends.macOS.Keyring`，服务名为 `VisionLab · Model API`，账户标识由连接 ID、协议和完整地址计算。钥匙串不可用或用户拒绝时给出错误，不回退到文件。临时密钥只在当前进程内保留。切换保存方式时需要重新输入密钥。连接配置内不可放置密钥。重新安装或迁移前先确认可以从供应商处管理原密钥。系统可能对当前 Python 解释器提示访问授权。

测试和发消息才会调用服务商。后端使用 HTTPS，不跟随转向。消息默认带本条问题、记录名、问题描述、指标定义与验收说明。选中附带证据时，发送实验实测结果、分组信息与观察，研究项目最多带最近三份关联实验。选中历史时发送本版本最近四轮对话。原始 CSV、文档路径和凭据不会被附到提示词。自由文本和记录名称按原文发送，请避免写入敏感信息。预算字段目前只做登记。

### 通用验收

服务端采用十进制数计算算术均值和原单位差值。整表按所有记录求均值。两组对比只纳入选择的两组，按各自样本量计算均值。变化量为对照减基线，逐条检查变化量必须配对。绝对值判据作用于对照组。上下限包含边界，未设阈值的指标只记录。无数值列时仍可保存原始证据。对话与原始数据版本关联，模型回复不会直接调用工具、启动训练或改写判据。

## 专用工具与预留接口

| 入口 | 使用方式 |
| --- | --- |
| 任务、证据与报告 | 沿用 `/api/tasks` 的创建、任务快照、推进、源文件与报告接口。报告读取可携带 `version`、`completed` 锁定检查点。 |
| 决策日志 | `GET /api/tasks/{task}/decisions?version=1&after=0` 按 ID 递增返回本任务本版本的事件。使用最后一个 ID 继续查询。 |
| 训练视图 | `GET /api/tasks/{task}/visuals?version=1` 返回可并列展示的视图。曲线含标题和按步排列的训练损失、验证损失，图像含标题、步数和取帧 URL。 |
| 预留能力目录 | `GET /api/workbench/interfaces` 返回操作名、用途、输入输出字段、可用性、方法和路径。对应界面在「模型与密钥 → 查看预留接口」。 |
| 调用预留操作 | 前端通过 `workspaceAPI.invoke(operation, payload)` 向目录公布的同源路径发送 JSON，并附工作台会话的 `X-VisionLab` 请求头。未实现的操作返回 HTTP 501。 |

## 监控数据

训练进程和工作台通过 `VL_DB` 指向同一个监控 SQLite 文件。写入器使用 `<task>.v<version>` 作为 run。工作台只读 `observations` 的最近 500 个采样和 `visual_frames` 中每个名称的最新一帧，页面可勾选组合并切换列数。分类点图、重建图或预测叠图均可登记为单独命名的 PNG 或 JPEG 视图。训练代码可调用仓库内的 `visionlab.tracker.log_epoch(run, epoch, epochs, train_loss, val_loss)` 和 `log_visual(run, name, step, image_bytes)`。任务版本过期返回 409，帧已经替换时返回 404。

## 授权及阶段配置

接入授权服务时，`tools.requests` 接受任务和版本，返回 `requests` 数组。每项提供 `id`、`operation`、`purpose`、`scope`，注册请求另带 `source` 和 `revision`。面板仅在有待处理请求时显示。检索与注册分别使用 `tools.search` 和 `tools.register`，用户决定与请求 ID 绑定。提供方应校验请求归属、范围、有效期并按请求 ID 幂等处理。

通用研究服务已通过独立路径支持按阶段对话。预留操作仍用于后续的自主执行、工具授权和模型能力检查，须在实际提供方接入后才标为可用。

## 通用研究项目的运行与主 Agent

所有接口都使用工作台令牌。研究版本变化会使旧关联失效。默认运行编号为 `<item>.v<revision>`。手动关联会保留原始数据。采集器默认库为 `visionlab/metrics.sqlite3`，由 `VL_DB` 覆盖。可用 `VL_LEGACY_DB` 指向旧版大屏数据库，默认查找相邻作品集中的 `projects/visionlab/monitor/metrics.sqlite3`。旧库只读。Cloud SQL 保存关联和对话，实时采样及开发包仍在运行工作台的机器上。

| 接口 | 约定 |
|---|---|
| `GET /items/{id}/monitor?revision=N` | 已选运行、可选运行、曲线、最佳验证步、帧索引、最近 80 条运行事件、专用任务决策和本版模型账本 |
| `POST /items/{id}/monitor` | 传入 revision、source、run。允许当前版本默认编号和已存在的运行 |
| `GET /items/{id}/monitor/frame` | 校验 revision、source、run、name、step 后取图 |
| `GET /items/{id}/monitor/artifact` | 按 revision 与 artifact 下载当前运行登记的开发包或调参报告 |
| `GET /runtime` 和 `POST /runtime/instances` | 前者返回运行策略与区域，后者只读列出匹配的运行中实例。列表不验证 IAP 和依赖 |
| `POST /items/{id}/run` | 两种模式均需 revision、mode、project、vm、zone、authorize_upload。minutes 默认 30，可选 optimize。zxing 使用云端 CPU 且不接收数据路径。screw 使用单 T4，另需 data，可选 weights。zxing 登记后返回 run。screw 的 202 只返回待审申请，批准前不会执行 |
| `POST /items/{id}/messages` | stage 选 main 时由主模型决定答复或生成委派。max_calls 可为 1、3、4。跨连接需显式 share_routes。include_monitor 附带最近十条采样、最佳验证步、近期进度与开发对照，不含图像 |

委派只允许已登记的专家。每个任务带具体问题和分派理由。专家独立接收上下文，主 Agent 汇总，不会执行生成的代码。角色技能、输出约束和版本在 `visionlab/team.py` 中维护。服务端每次调用前复核项目版本和路由摘要，调用开始即登记，失败也保留已返回的用量。不自动重试。主路由摘要覆盖全部阶段，专家角色可共用同一个连接。DeepSeek 官方 Flash 对话使用关闭思考的短回复设置，避免短任务耗尽输出额度。其他已配置连接需在发送前明确允许共享。

操作目录中 `agent.delegate`、`agent.message`、`runtime.submit`、`costs.ledger` 已接通。请求使用上述对应接口的字段并额外传入 item，委派入口仅接受 main。调用次数和远端命令时长为硬限制。自然语言预算、实时云账单金额以及闲置实例计费不会由系统强制控制。

## v0.3 自主研究接口

以下路径均相对于 `/api/research`，需工作台会话请求头 `X-VisionLab`。当前执行器只支持 ZXing 合成读码。示例属于只读记录，不能提交控制命令。

| 请求 | 行为 |
|---|---|
| `GET /loop-examples/{name}` | 用 `first-run` 或 `confirmed` 读取失败运行或冻结复验，后者包含五组复验汇总。路径尾部追加 `/report` 获取 Markdown |
| `POST /items/{item}/loops` | 提交版本化委托，返回 202。使用 32 位小写十六进制 id 和明确授权的 project、zone、vm、revision、authorize_upload。相同项目与参数重发同一 id 只返回原运行 |
| `GET /items/{item}/loops` | 按创建时间倒序列出项目运行 |
| `GET /items/{item}/loops/{job}` | 获取状态、序列号、预算、待执行计划、逐步证据和提交记录。路径尾部追加 `/report` 获取 Markdown |
| `POST /items/{item}/loops/{job}/control` | 提交当前 seq 和 action，可选 approve、pause、resume、recover、rules、cancel。过期序列或不兼容状态返回 409 |

`mode` 可选 auto、step。默认 `planner=rules` 禁止携带模型权限。选择 main 或 team 时必须提交当前主路由摘要 route、授权 share_summary 和 1 至 8 次调用预算 max_calls。team 仅允许同连接专家，不能沿用一般对话中的跨连接授权。每次研究决策最多四跳。

总时限 minutes 为 1 至 30 分钟，动作上限 max_steps 为 3 至 8，包含基线和复验。gain、max_lost、max_p95_ms 分别约束净增读对数、新增失败数及可选延迟上限。patience 控制连续未安全改善时的停止点。模型不能修改这些门槛。已发出但结果未知的步骤仅允许取回证据或取消后续动作。详见[验收记录](v0.3.md)。


## v0.4 研究项目接口

所有路径相对于 `/api/research/items/{item}/studio`，使用工作台会话头。当前研究版本必填。以下接口不访问 GCP。

| 请求 | 用途 |
|---|---|
| `POST /retrieve` | 提交 revision 和脱敏 docs 数组，可选 github 及 allow_public_read。返回分组查询结果、命中片段、来源与文件摘要 |
| `POST /plan` | 提交 revision、packet、route 与 share。绑定主路由、校验引用、持久化调用账本 |
| `GET ?revision=N` | 当前研究版本的检索与计划历史、运行索引 |
| `POST /trace` | 提交 revision 和 text，内容为从首行开始的 JSONL 快照。只接受追加或同一记录的幂等重放 |
| `GET /trace/{key}?revision=N` | 按项目与版本读取已验证结构的轨迹，返回逐轮指标和复验结论 |

参见[执行协议、授权和证据范围](v0.4.md)。

<a id="approvals-046"></a>
## v0.4.6 审批与封存分类复算

以下路径均以 `/api/research/items/{id}` 为前缀。审批传 `revision`、`action`（approve 或 reject）及非空 `reason`。预算与训练还需提交对应的 `fingerprint`。旧版本、重复决策及指纹错配返回 409。

| 接口 | 约定 |
|---|---|
| `GET /amendments` | 探针提案的 source 为 probe，evidence_id 指向本机作业。finding 为拦截摘要，diff 为字段变更。setup 阶段失败时 trace_id 为空。 |
| `POST /amendments/{key}/budget-decision` | 使用 budget_review.fingerprint。批准只更新待审提案，需再通过原 decision 接口签发。驳回终止整份提案。 |
| `GET /training?revision=N` | 返回 idle 或待审 T4 申请。申请包含 id、fingerprint 和冻结的 spec，原 run 及工作台 runtime.submit 共用此流程。 |
| `POST /training/{token}/decision` | token 为待审申请 ID。批准后返回 run，执行结果以监控和审计为准。GCP 关闭仍可驳回。 |
| `POST /studio/trace/{key}/labels` | 提交 revision、seq 和 text（UTF-8 CSV 内容，表头 id,label）。成功返回指纹和基线、候选各自的封存复算结果。仅复核基线时只有一组。重新读取 trace 时见 label_check，模拟、未完成、缺清单、样本或标签错配均拒绝。 |

<a id="recovery-047"></a>
## v0.4.7 中断恢复与计费核对

以下路径以 `/api/research/items/{id}` 为前缀。所有核对写入仍要求工作台请求头，共享同一研究库。核对动作只更新数据库。过期版本、已处理记录、仍活跃的执行者或指纹不匹配返回 409。

| 接口 | 约定 |
|---|---|
| `GET /studio/run-local/status?revision=N` | 有有效心跳返回 running，无心跳且未结束返回 uncertain。另一服务进程可以使用原作业 ID、版本与 review.fingerprint 提交原 decision。 |
| `POST /studio/run-local/{token}/reconcile?revision=N&confirmed_stopped=true` | 原时限到期并失去心跳后才可核对。返回 completed 或 failed，待审复验置为 expired，已批准记录保留。 |
| `GET /monitor?revision=N` | calls 仍为本版。outstanding 包含该条目跨版本待核对的调用 ID、原 revision、fingerprint、开始时间、模型、预留量与额外重试标记。costs.ledger 同步返回。 |
| `POST /monitor/calls/{key}/reconcile` | JSON 含当前 revision、原 call_revision、fingerprint、confirmed_stopped=true、非空 reason 和整数 tokens（0 至 10¹²，不能低于已有回执）。正值标为已核账，0 标为已核实未计费的失败。后者仍需原版本和二次确认才能走重试接口。 |
| `POST /run` | runtime.submit 共用。可传 request_id（1～64 位字母、数字、下划线或连字符）。相同版本、编号与参数的 ZXing 重发返回原 run。T4 同一申请只审批一次，已处理的编号不能再次申请。兼容未传编号的旧客户端，不能对其已结束后的新请求去重。 |
| `GET /training?revision=N` | 原 idle 或 pending 之外，优先返回工业作业 running 或 uncertain，含 run、远端 job、vm、zone、mode、minutes、started 与 fingerprint。 |
| `POST /run/{run}/reconcile` | JSON 含 revision、fingerprint、confirmed_stopped=true 和非空 reason。确认远端已结束后解除占用，允许 GCP 开关关闭时操作。不改写原审批或伪造成功回执。 |

对话客户端应在响应丢失时复用原消息 id 和相同输入。本机作业也应复用原 request_id。网页在当前标签页保存未确认请求的摘要和随机编号。已结算的对话步骤只有在请求、输入和额度都匹配时才能复用。模型预留记录与计划结果写入使用同一研究库，监控接口不返回内部回复缓存。共享执行权每 5 秒续期，20 秒失效。未登记心跳的旧版「调用中」记录从开始时间起保留 180 秒等待期。升级时停止旧版服务，避免新旧执行器混用。

<a id="design-048"></a>
## v0.4.8 实验设计与决策回放

以下接口以 `/api/research/items/{id}` 为前缀。使用工作台会话头。未绑定设计的旧任务和 JSONL 仍按原协议处理。

- `GET /amendments` 返回按本版研究意图筛选的 questions。缺项用于引导澄清，不阻止开放课题立项。
- `POST /amendments/design` 传 revision、gain（正数，主指标原单位）、trials（1～8）、minutes（1～60）。省略 source 使用仓库内的 Wine 示例，自定义时传 UTF-8 脚本文本。前端限制 200 KB。首次调用仅返回 fingerprint 和 diff。重复提交相同参数并附 fingerprint 与非空 reason 才产生待审提案。步骤变化、旧版及重复待审返回 409，声明和资源冲突返回 422。
- 依次调用现有 budget-decision 和 decision。任务书的 design 由服务端生成，直接创建或通过普通修订写入设计会被拒绝。普通修订可提交 `{"design":null}` 申请解绑。修改问题、数据、环境、规则等会在差异中列出解除旧设计的变更。
- `POST /studio/run-local` 保持原授权要求。示例传 `adapter="validation/wine.py"`，自定义传同一脚本的路径。轮数和分钟数可收紧，不能超出已签发上限和当前策略。预览、审批、执行和封存复验各自独立。

### 声明式本机适配器

参见 [validation/wine.py](../validation/wine.py)。在顶层用单一 `DESIGN = {...}` 字面量声明 data、split、baseline、metric、direction（max 或 min）、unit、config 和 factors。每个 factor 给出 parameter、替换值 value 和可检验的 mechanism。按声明顺序给 2～8 项分配 h1、h2 等编号。值须与原参数同类型且不同，重复配置会被拒绝。可选 guards 声明其他验收指标，supports_seeds 表示支持逐种子回执，device 当前只允许 cpu。

`setup(project, revision)` 仍返回 Contract、基线 Variant、候选列表和两种分区名。签发模式使用设计生成的候选替代原列表，要求实际基线配置、主指标与方向匹配，清单完整，支持已批轮数。最小增益针对单个主指标，其他约束由原有 checks 处理。带独立 cost 目标的旧协议仍使用原入口。每个候选只相对原配置替换一个参数，不累积上一轮的改动。适配器仍负责真实实现和数据隔离。

### 决策与停止

开发结果先按指标方向归一化，越低越好时使用基线减候选。达到 gain 且不触发约束才可复验。否则优先选择 targets 命中未达标约束的候选，再按 responds_to 匹配 regression（退步或约束越界）或 shortfall（增益不足），同级按声明顺序。默认 general。选择依据仅使用开发阶段已完成的回执，解析日志时复核顺序和冻结配置。

运行记录含 contract.design、轮次 prediction_met、整次 stop_reason 和 conclusion。confirmed 表示冻结候选达到预测，falsified 表示全体开发候选均被否决或冻结候选未通过复验。两者由阶段和结论区分。trial_limit 表示预算不足以检验剩余候选。time_limit、insufficient_evidence 分别标记作业超时与其他中断，baseline_gap 和 human_override 保留原含义。仅在开发阶段结束的记录没有复验 outcome。导入日志仍标为用户导入，设计和约束必须与项目版本一致。

<a id="discovery-049"></a>
## v0.4.9 开放假设与数值实验

以下接口以 `/api/research/items/{id}` 为前缀，使用原工作台会话头。已有计划、修订、执行和旧任务接口保留。

1. `POST /studio/hypotheses` 传当前 revision、检索所得 packet、主模型 route、limit_k（1～32）和 mode。ideas 只提出思路，builtin 使用 [像素重建适配器](../validation/restoration.py)，custom 需要 source 脚本文本。后两种可传 gain（正数）、trials（1～5）、minutes（1～60），默认分别为 0.01、2、2，受本机策略限制。实际开发上限取申请值与候选数的较小值。
2. 默认只返回 system、prompt、adapter_sha256 和 fingerprint。预览会读取脚本声明，不执行脚本。确认请求时重传原参数并附 `share=true` 和 fingerprint。仅发送预览内容。输入含疑似凭据、脚本不合规或证据缺失返回 422。指纹变化、过期版本或预算不足返回 409。相同请求成功后重复获取原记录，单改额度不会触发重发。超时待核对，无自动重试。
3. `GET /studio?revision=N` 增加 hypothesis 数组。每条含 id、packet、revision、model、usage 和三种结果之一。pause 为补证条件，ideas 为带引用的假设、干预、预测和反证，design 为可申请审批的结构化实验。可执行模式可附 idea_id，要求同一证据包、相同反例且保留选用机制原文。若不足两项可执行机制，模型应请求补证。
4. trace 列表中 can_pivot 为真时可以传对应 trace ID。服务端重解析同版真实本机日志，只接纳开发阶段全部被证伪且未开启封存的设计。每项引用至少一个 S 片段，有反例时还须引用 D 编号。传输内容包括声明指标的开发基线、候选实测、差值和违约指标，不附原日志、清单或逐样本预测。只对该回执排除相同参数值和规范化后完全相同的机制。
5. `POST /amendments/hypotheses` 传 revision、evidence_id（服务端返回的设计记录 id）、reason。服务端取回设计并补充缺失的数据和环境字段，返回待审提案。原 budget-decision、decision、run-local 和复验审批流程不变。内置示例使用 `validation/restoration.py`。

### CAPABILITIES 声明

沿用 DESIGN 的 data、split、baseline、metric、direction、unit、config 和可选 guards、supports_seeds、device。用 domains 代替 factors，每个可调数值参数给出 lower、upper、step 和 meaning。步长从下限起算，必须覆盖基线。声明不含候选值列表或预写机制。setup 返回原始基线、可为空的候选列表和开发、封存分区名。evaluate 只接收签发后由服务端生成的配置。脚本和依赖仍由研究者审阅。

design.discovery 记录证据包、可选开放假设和反例、模型以及逐候选预测。每个预测包含引用、排序依据、混杂控制和不低于任务门槛的改善量。低于该项预测或违反任一约束即否决。回归回执可用 Evidence 的 estimates、targets 与 ids 一一配对，提供 rmse 及可选 mae 和 bias（估计减目标的均值）。复算结果 regression_recomputed 仅说明回执内部一致。

<a id="review-0410"></a>
## v0.4.10 联合审查、论文证据和研究 Skill

以下路径以 `/api/research/items/{id}` 为前缀。沿用工作台会话头、当前研究版本和已有授权流程。

### 本地审查与执行要求

- `GET /amendments` 保留 questions，增加 assessment。status 取 clarify、blocked 或 ready。conflicts 列出 field、code 和 detail。ready 只表示本次检查没有发现缺口，仍须签发及运行授权。
- `POST /amendments/review` 传 revision 与 requirements，返回候选 diff、assessment 和当前快照 evidence_id。此接口不提交或执行。用原 `POST /amendments` 提交相同要求、当前快照和理由，沿用两步审批。requirements 为 null 时申请解除。存在冲突可登记实际需求，但不能绕过后续本机校验。
- requirements 含 metric、direction（min/max）、unit、gain（正数）、trials（1～8）、minutes（1～60），另有 device（cpu/gpu）、partition（ids/sources/batches）、isolation（trusted/sandbox）。设备默认 cpu，分区依据默认 ids，隔离默认 trusted。执行条件属于任务书，改变条件会使已签发设计失效。其他执行器不支持这些条件时拒绝启动。
- 设计预览、提案、签发和本机启动分别检查相应约束。基线评测前校验清单字段与历史重叠。清单只能核对所声明的样本，无法限制普通 Python 适配器读取文件。未绑定 requirements 的旧任务继续兼容原协议。

### 阅读与引用

- `POST /studio/papers` 传 revision、title、reference、locator、excerpt。只保存选中的 6～2400 字原文与出处，按研究、版本和内容去重。reference 作为文本展示，不发起网络访问。资料为用户提供，未经出版方认证。
- `GET /studio?revision=N` 增加 paper 数组。context 可带 review_questions，内含来源编号、追问和对实验的影响。只做有限的 Python 调用识别，不导入目标模块。
- `POST /studio/hypotheses` 新增 review 模式。可用 review_fields 显式附加 data、environment、budget、scope、repo 中的字段。默认不发送这些文本。问题、验收说明、规则、已登记结构化条件、选定证据与本机审查结果会出现在预览中。模型只能返回最多五个 findings，含 field、kind、source、quote、question、impact。每条引文须为对应 S 或 P 原文的连续子串。结果可用作修订依据，不能直接签发。
- 各模式可传 paper_ids 数组，按选择顺序生成 P1～P3。每个假设都必须关联项目片段 S。选择论文时还须引用 P，并用 paper_links 逐项给出 candidate、source、quote、limit。服务端校验编号、原文及对应关系。审批记录的 review_basis 保存指令版本、证据定位、相关引句与适用限制。沿用开放假设须匹配相同摘录及顺序。
- 系统指令由 [内置研究 Skill](../skills/visionlab-research/SKILL.md) 的固定阶段文件组成。响应包含名称、版本、阶段和摘要，预览指纹绑定指令与输入。旧预览失效后需重新授权。复用现有预留、去重和失联核对机制。
- 实验建议可附 interaction（first、second、reason），序号从 1 起且必须对应两个不同参数。服务器从原始基线生成 base、A、B、AB 四组配置供审阅。相同开发分区下的交互效应为 AB − A − B + base，符号需结合指标方向解释。组合项不进入签发的候选。
- 转向时仍需当前 D 反例。只沿已签发设计中的 trace 反向追溯同研究、同脚本且版本递减的本机开发失败记录。previous_rejections 仅含版本、机制和参数改动。缺失或超长的链停止并要求复核。重复机制按忽略大小写和空白的文本比较，语义等价仍需人工核对。

<a id="sandbox-0411"></a>
## v0.4.11 · WebAssembly 预测核与盲评

工作台接口目录保持兼容。通用 `experiments.sandbox` 仍为预留能力。以下路径沿用 `/api/research/items/{id}` 前缀。

- `POST /amendments/design` 的 `backend` 默认为 `python`。`wasm` 仅支持离线 Digits 像素重建。省略 `source` 选用 [pixel.wat](../validation/pixel.wat)，也可提交 UTF-8 WAT 文本。最多两轮。预览编译并检查签名，不实例化、不调用模块。提交时携带相同参数、fingerprint 和 reason。签发的 `design.wasm_runtime` 绑定引擎版本、宿主适配层、工作进程入口与分区代码，`adapter_sha256` 绑定原始文件字节。
- `POST /studio/run-local` 沿用 revision、request_id、authorize_local 等字段。adapter 取 `validation/pixel.wat` 或同摘要的本机 .wat 路径。job.backend 取 `wasmtime` 或 `trusted-python`。签发后不能切换执行器。要求 `isolation=sandbox` 时须匹配 CPU、ids、rmse、min 和灰度级。按既有流程校验预算、执行权、历史分区冲突与冻结复验审批。缺少运行时、模块变化、越界、陷阱或超时均停止。
- 模块唯一导出 `predict(f64, f64, f64, f64, f64, f64) -> f64`。输入依次为左右均值、上下均值、训练集中心像素均值、vertical、prior、offset。输出须为 0～16 的有限灰度值。禁止所有外部导入。每样本新建 Store 和实例，最多 20,000 fuel、一个 64 KiB 线性内存、零表。每批最多 512 行，工作进程限制为 CPU 软限 6 秒、硬限 7 秒、墙钟 10 秒。Linux 另设地址空间上限 512 MiB，未在本机验证。宿主控制样本和标签并复算 rmse、mae、bias。限制不涵盖原生运行时漏洞、侧信道或任意 Python 代码。
- `scripts.blind_eval` 是独立离线评测工具。prepare 写入请求、随机分组与冻结摘要。grade 核验顺序与完整性，输出 `anonymous.json` 和 `scores.json`，截断或异常计为失败。reveal 重算分数、核对响应摘要和配对后写入 `result.json`。推理入口只需请求文件与本地权重。分组文件与评分代码由操作者保管，匿名评阅时不分发。摘要用于发现修改，不提供防篡改签名。
- `POST /studio/hypotheses` 在可执行实验模式（`builtin` / `custom`）生成的预览 `prompt` 中新增确定性 `parameter_options` 字段，按参数分别列出 `meaning`、`baseline_value`、`forbidden_values`（基线值与同链已否决反例取值）及经步长网格校验的 `decrease_candidates`、`increase_candidates`（每侧至多 10 个合法浮点候选），服务端 `compile_answer` 仍独立校验参数域与历史反例。
