# VisionLab Agent · 运行手册

[设计日志 v0.2](design-v0.2.md) · [阶段记录](development.md) · [数据来源](../data/SOURCE.md)

使用 Python 3.11–3.13，在仓库根目录执行。离线分析只需要 SQLAlchemy、Pydantic 与 httpx。Web 服务和 MySQL 使用完整依赖。

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m visionlab import
python -m visionlab confirm sky-demo --request '提高建筑 IoU，冻结编码器，天空限降 2 个百分点' --drop 2 --actions 3
python -m visionlab run sky-demo --steps 1
python -m visionlab show sky-demo
python -m visionlab run sky-demo
```

首次导入应写入 138 行，再次导入写入 0 行。默认 SQLite 文件在当前目录。任务 ID 首次使用时新建，重复执行 confirm 需给出已有版本号，例如 `--expected 1`。新版本重新授权动作额度，旧版记录保留。任务原文只供查证，离线判定依据显式参数。默认均值，`--criterion each` 开启逐种子限制。当前工具只读历史数据或运行微型故障测试。

## 本地工作台

```sh
python -m uvicorn visionlab.api:create_app --factory --host 127.0.0.1 --port 8765
```

打开 http://127.0.0.1:8765/ ，从保存的任务列表恢复，或确认新任务后逐步运行。支持带任务 ID 的链接，结果可导出文本报告和 JSON。服务只用于本机单用户，勿公开部署。事件接口以 SSE 回放已有动作。独立 HTML 设计稿在 docs/design-v0.2.html，直接用浏览器打开即可。改动 Markdown 后执行 `python scripts/render.py`。

## 通用研究和模型对话

从首页按自然语言立项，或单独导入已有结果。使用「模型与密钥」添加连接并指定各阶段模型。网页通过系统钥匙串或进程内存管理密钥，CLI 仍使用显式配置的环境变量。操作步骤见[项目首页](../README.md)，接口与发送范围见[工作台说明](workbench-interfaces.md)。

## 导入四类分割专用结果

在「示例库 → 导入四类分割 CSV」可读取不超过 512 KiB 的 UTF-8 CSV。使用实际种子，每个种子须有 baseline 和 candidate 两行，包含 building、sky、window、stairs 四列 IoU，单位为 0–1。工作台从四类重算 mIoU。指标前提为同一分区、类定义和计分方式，研究者应在任务原文中记下实验与数据版本。可在命令行完成同一流程。

```sh
python -m visionlab confirm my-study --request '复核候选配置' --csv data/paired-template.csv --drop 2 --criterion each --actions 2
python -m visionlab run my-study
python -m visionlab report my-study
```

导入时一次性保存任务、版本和原始 CSV，以 SHA-256 绑定输入。首步计算配对差值，第二步从原始 CSV 独立复算。已有任务修订时用 `--expected` 指定当前版本并再次提供该版本的输入。浏览器可下载当前任务版本的原始 CSV。动作配额耗尽会产生暂停记录。

## Cloud SQL for MySQL

工作台仍只监听本机回环地址。云模式通过 Google Cloud SQL Python Connector 和 PyMySQL 访问 MySQL 8.4。连接器使用应用默认凭据（ADC）和加密通道，应用账号另行鉴权。无须添加授权网段或在本机监听数据库端口。云端连接失败时启动会中止，避免把写入转到另一套数据库。

1. 确保目标实例可运行、已启用 Cloud SQL Admin API，登录账号有 Cloud SQL Client 所需权限。Mac 首次启动会在虚拟环境中安装 `requirements-cloudsql.txt`，如未配置 ADC，会提示安装 Google Cloud CLI 并打开浏览器授权。存在其他项目的 ADC 时请确认登录身份。
2. 将控制台的实例连接名（`项目ID:区域:实例ID`）单独写入项目根目录 `cloudsql.instance.local`。此文件不受 Git 跟踪。也可以设置环境变量 `VL_CLOUD_SQL_INSTANCE`。请清除此前设置的 `VL_DATABASE_URL`，以免目标冲突。

   若 Google Cloud CLI 报 `cloud-platform scope is required but not consented`，重新运行启动脚本，在 Google 授权页核对应用和账号，并选择 Google Cloud 数据权限。此 OAuth 范围覆盖该账号有权访问的云资源，不局限于当前项目。工作台另用 MySQL 用户名和密码登录数据库，启动脚本不额外申请 `sqlservice.login`。授权失败时不会进入数据库初始化。
3. 双击 `start-cloud-sql.command`。首次使用内置初始化时，仅在本机终端中输入刚创建实例的 root 密码。脚本创建或复用 `visionlab`、`visionlab_test` 两个库，为其分别建立 `visionlab_app`、`visionlab_ci` 两个数据库用户。两个密码分别随机生成，保存于 macOS 钥匙串。root 密码仅供当次初始化。遇到同名用户且无本机凭据时停止。初始化中断后可执行 `./start-cloud-sql.command setup` 重新检查授权。
4. 使用默认账号首次启动时，脚本会在独立测试库验证重复导入和并发控制，测试通过后默认打开 http://127.0.0.1:8766/ 。核对顶部显示的数据库类型。原 `start.command` 默认在 8765 端口打开 SQLite 版。只有本地版可离线工作。两者均保持训练采集器 `VL_DB` 在本地，数据采集不依赖云端连接。

| 命令 | 行为 |
|---|---|
| `./start-cloud-sql.command check` | 以应用账号建缺失表，核对主库名和 MySQL 版本 |
| `./start-cloud-sql.command test` | 以独立测试账号在 `visionlab_test` 写入测试数据并验证重复导入和并发配额 |
| `./start-cloud-sql.command import` | 将当前目录下的 `visionlab.sqlite3` 只读快照复制到云端，使用 `--source 路径` 可选择其他来源 |

导入包含任务、研究记录、CSV、历史对话、模型连接配置及阶段映射。模型 API Key 留在钥匙串或本机内存，其他设备需自行提供。请先确认数据允许上传并保留源库。导入时相同主键且内容一致的记录跳过，发现冲突会回滚本次记录写入。建议在首次向云库写入业务数据前迁移。试用实例不提供常规备份，需在试用到期前另行导出要保留的新增数据。

其他平台可安装云版依赖、配置 ADC 及专用数据库账号，以环境变量传入 `VL_CLOUD_SQL_INSTANCE`、`VL_CLOUD_SQL_DB`、`VL_CLOUD_SQL_USER`、`VL_CLOUD_SQL_PASSWORD` 后运行 `python -m visionlab serve`。默认选择公共 IP 上的认证连接，具有私网路由的环境可设置 `VL_CLOUD_SQL_IP_TYPE=PRIVATE`。切勿将凭据写入源码、命令历史或提交到 Git。

## 数据接入和回归

指定已有专用空数据库的连接串到环境变量 VL_DATABASE_URL，例如 mysql+pymysql://user:password@127.0.0.1:3306/visionlab?charset=utf8mb4。数据库名和用户需预先创建。服务使用 SQLAlchemy 建表。勿提交密钥。

```sh
python -m visionlab monitor /path/to/metrics.sqlite3 colab-01
python -m visionlab confirm swap-demo --request '检查类别映射' --mode fixture --drop 2 --actions 3
python -m visionlab run swap-demo
python -m pytest -q -rs
python -m scripts.benchmark
```

Monitor 导入源名称标识独立运行环境，同名同键不同值会拒绝。MySQL 集成测试使用独立的 VL_TEST_MYSQL 测试库，未配置时跳过。五个回归探针只检查预设行为，不能替代用户研究。

## 可选在线模型

复制 routes.example.json 为 routes.local.json，在可信本地文件中配置实际完整 HTTPS 端点、协议、实际 API 型号和凭据环境变量名。产品预设保留 DeepSeek 澄清、Gemini 写作。仅测试时可复制 routes.astra-sol.test.json 作为本地配置，clarify、research、write 映射到 Sol，review、strict、verify 映射到 Astra。首次在线测试前按账户可用型号核对配置。无 API Key 也能执行前文全部离线操作。以下命令会向你配置的提供方发送输入，可能计费。仅用于允许外发的任务，先核对地址和预算。

```sh
python -m visionlab draft '希望建筑更准，天空别降太多' --online-routes routes.local.json
python -m visionlab run sky-demo --steps 1 --online-routes routes.local.json
python -m visionlab sources sky-demo
```

请在有剩余动作的任务上使用在线规划。draft 生成待确认字段，不能自动授权。run 仅发送任务、剩余动作、候选检查与已完成检查摘要。每步最多一次规划调用，禁止直接运行模型生成代码。缺少可选提供方、返回结构错误或动作不在允许列表时停止。当前可执行在线角色为 clarify 和 research，其余映射为预留。模型费用未实现美元硬上限，建议先以单步方式试运行。sources 查看提议和实际返回模型，reported 为 false 表示仅有请求型号。人工判定接口见 visionlab.routing.adjudicate，单项命中须附 isolated: 或 ground_truth: 证据引用，证据真实性由复核者确认。

## 复现街景反例

```sh
python -m visionlab confirm street-case --request '在确认集中发现稳定退步的样本并定位类别' --mode diagnosis --drop 2 --actions 2
python -m visionlab run street-case
python -m scripts.diagnostic_benchmark
```

诊断路径按全体样本筛选，读取对应的冻结推理证据，并将逐类差值与原始 CSV 对齐。像素推理可在 Actions 的 Frozen vision evidence 工作流中手动重建。工作台的数据与场景列表也提供逐图诊断。诊断任务按跨种子负差选取反例，限降阈值用于原有配置验收。
