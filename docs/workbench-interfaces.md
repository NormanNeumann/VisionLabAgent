# 本地研究工作台接口

双击仓库根目录的 `start.command`，浏览器将打开 `http://127.0.0.1:8765/`。设置 `VL_PORT` 可指定其他端口，`VL_NO_BROWSER=1` 可只启动服务。通用项目任务书、模型连接草案和阶段映射保存在当前浏览器的本站存储中。参考实验、执行记录和报告使用本机任务数据库。

## 前后端接入

| 入口 | 使用方式 |
| --- | --- |
| 任务、证据与报告 | 沿用 `/api/tasks` 的创建、任务快照、推进、源文件与报告接口。报告读取可携带 `version`、`completed` 锁定检查点。 |
| 决策日志 | `GET /api/tasks/{task}/decisions?version=1&after=0` 按 ID 递增返回本任务本版本的事件。使用最后一个 ID 继续查询。 |
| 训练视图 | `GET /api/tasks/{task}/visuals?version=1` 返回可并列展示的视图。曲线含标题和按步排列的训练损失、验证损失，图像含标题、步数和取帧 URL。 |
| 预留能力目录 | `GET /api/workbench/interfaces` 返回操作名、用途、输入输出字段、可用性、方法和路径。对应界面在「模型与工具 → 查看预留接口」。 |
| 调用预留操作 | 前端通过 `workspaceAPI.invoke(operation, payload)` 向目录公布的同源路径发送 JSON，并附工作台会话的 `X-VisionLab` 请求头。未实现的操作返回 HTTP 501。 |

## 监控数据

训练进程和工作台通过 `VL_DB` 指向同一个监控 SQLite 文件。写入器使用 `<task>.v<version>` 作为 run。工作台只读 `observations` 的最近 500 个采样和 `visual_frames` 中每个名称的最新一帧，页面可勾选组合并切换列数。分类点图、重建图或预测叠图均可登记为单独命名的 PNG 或 JPEG 视图。训练代码可调用仓库内的 `visionlab.tracker.log_epoch(run, epoch, epochs, train_loss, val_loss)` 和 `log_visual(run, name, step, image_bytes)`。任务版本过期返回 409，帧已经替换时返回 404。

## 授权及阶段配置

接入授权服务时，`tools.requests` 接受任务和版本，返回 `requests` 数组。每项提供 `id`、`operation`、`purpose`、`scope`，注册请求另带 `source` 和 `revision`。面板仅在有待处理请求时显示。检索与注册分别使用 `tools.search` 和 `tools.register`，用户决定与请求 ID 绑定。提供方应校验请求归属、范围、有效期并按请求 ID 幂等处理。

模型连接草案包含连接名称、API 协议和凭据环境变量名，每个预设阶段可以选择不同连接与模型标识。运行时能力检查、授权检索、子 Agent 委派、算力调度和策略评估等接入后，再将相应操作的可用性置为真。
