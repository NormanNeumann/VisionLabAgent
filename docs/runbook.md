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

## 导入研究者自己的结果

工作台可直接读取不超过 512 KiB 的 UTF-8 CSV。使用实际种子，每个种子须有 baseline 和 candidate 两行，包含 building、sky、window、stairs 四列 IoU，单位为 0–1。工作台从四类重算 mIoU。指标前提为同一分区、类定义和计分方式，研究者应在任务原文中记下实验与数据版本。可在命令行完成同一流程。

```sh
python -m visionlab confirm my-study --request '复核候选配置' --csv data/paired-template.csv --drop 2 --criterion each --actions 2
python -m visionlab run my-study
python -m visionlab report my-study
```

导入时一次性保存任务、版本和原始 CSV，以 SHA-256 绑定输入。首步计算配对差值，第二步从原始 CSV 独立复算。已有任务修订时用 `--expected` 指定当前版本并再次提供该版本的输入。浏览器可下载当前任务版本的原始 CSV。动作配额耗尽会产生暂停记录。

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
