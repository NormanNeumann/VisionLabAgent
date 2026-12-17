# VisionLab 工业视觉实验 · GCP 云端执行

工作台使用已有的 Google Compute Engine 专用实例。Mac 负责控制界面、准备上传包、事件显示、结果接收与文件完整性校验。工作台和 `gce` 命令都不会在 Mac 上运行工业训练、读码、调参、消融或独立复算。实例不可用时停止。手动打开原始 Notebook 和直接运行独立研究脚本不受工作台控制。

| 作业 | 实例 | 传输范围 |
|---|---|---|
| ZXing | 已有纯 CPU 实例或 T4 实例的 CPU | 仅实验脚本和所选复算模块。合成图在云端生成 |
| PaDiM、PatchCore | 一张 NVIDIA T4，顺序运行 | 实验脚本、开发图片与掩码、模型权重及所选复算模块 |

## 实例和费用

默认项目为 `visionlab-agent`，可通过 `VL_GCE_PROJECT` 显式指定。工作台默认支持东京 `asia-northeast1-a` 和 `asia-northeast1-c`。将实际实例的可用区写入项目根目录的 `gce.zone.local`，或设置优先级更高的 `VL_GCE_ZONE`。重启后该区排在首位，配额按该区对应的区域查询。切换区域不会改动数据库、密钥或网络配置。实例须在运行中，无公网 IP，标签为 `visionlab=industrial-dev`，并支持通过 IAP 使用 SSH 与 SCP。请使用专用账号和专用实例。配置 Google Cloud CLI 时可使用本机应用默认凭据。运行包不含云端登录文件、模型 API 密钥或数据库。

工作台不会创建、启动、关停或删除实例。提交前核对费用及自动停机时间。建议在 GCE 设置独立的[实例运行时限与 STOP 动作](https://docs.cloud.google.com/compute/docs/instances/limit-vm-runtime)，为打包、回传和检查留余量。旧版单次作业的远端命令时限不含传输。v0.3 自主委托的总时限包含传输和审批等待，超时后不再发起新动作。使用 T4 实例的 CPU 仍可能产生 GPU 费用。停机后核对磁盘和留存数据。

## 就绪检查

在「新建研究」检查配额。在项目内展开「运行工业视觉实验 · 仅限 GCP」，通过「查找已运行的实例」选择机器，或填写专用 VM 名称和可用区。配额和实例单独检查，已有实例也会占用配额。列表会筛选机器属性，无法保证库存、驱动、依赖或登录成功。命令行等价查询如下。

```sh
.venv/bin/python -m visionlab gce
.venv/bin/python -m visionlab gce --instances
```

云端 Linux 需有 Bash、GNU tar、timeout、tail、nohup 和 flock。推荐在镜像中预装 Python 3.11 或 3.12。CPU 优先检查 `/opt/visionlab-cpu/bin/python`，兼容旧目录和 Conda。GPU 优先检查 `/opt/visionlab-gpu/bin/python` 和镜像自带的 Conda 环境。依赖探测失败会尝试下一个解释器，找不到合适环境即退出。云端依赖见 requirements-gce.txt，仅在构建云端环境时安装。训练还需匹配 T4 的 NVIDIA 驱动、CUDA 版 PyTorch、torchvision 和 nvidia-smi。运行时禁用在线包索引。ZXing 只使用 CPU，启动前检查 zxing-cpp 2.3.0。训练检查 CUDA 和 T4，检查失败即退出。

## 没有现成实例时

以下命令只在终端打印创建方案，不会调用 gcloud。所列镜像和子网为示例名。需要核实项目内预装依赖的镜像、目标子网的 IAP 路由和防火墙、OS Login 权限、GPU 配额与预算。程序不会自动开通网络权限。未准备好镜像时不要直接开机。

```sh
.venv/bin/python -m scripts.gce_plan --mode t4 --name vl-t4-trial --image vl-t4-image --subnet vl-tokyo
.venv/bin/python -m scripts.gce_plan --mode cpu --name vl-cpu-trial --image vl-cpu-image --subnet vl-tokyo
```

第一项拟用 n1-standard-4 和单张 T4，30 分钟后停止。第二项拟用 e2-standard-2，15 分钟后停止。两项为备选方案，均无公网地址，停机保留磁盘。每次重新开机都会重新计算实例时限。时限从实例运行开始计算，首次脚本需预留环境检查及结果回传的时间。

## 首次验收

下列提交会使用云资源。先选择实例，再按需要提交。以实际 VM 名称替换 VM_NAME。仅检查脚本包可将 `--run-on VM_NAME` 改为 `--prepare`，此操作不提交作业。

```sh
.venv/bin/python -m visionlab gce --zxing --run-on VM_NAME --zone asia-northeast1-a --minutes 10 --optimize
```

ZXing 按 264 张校准图选择配置，冻结后在 528 张合成诊断图上消融并由独立进程重新解码。核对云端开发包、诊断图和经复算的结果 JSON。记录环境差异，历史读对 510 张、拒读 18 张、误读 0 张仅供比对。封存集不参与开发。

螺钉任务使用有权上传的 [MVTec AD](https://www.mvtec.com/research-teaching/datasets/mvtec-ad) screw 目录，保留原始 train、test、ground_truth 结构。准备 [ResNet-18](https://download.pytorch.org/models/resnet18-f37072fd.pth) 和 [Wide ResNet-50-2](https://download.pytorch.org/models/wide_resnet50_2-95faca4d.pth) 权重。默认目录为 ~/.cache/torch/hub/checkpoints。打包时检查文件指纹和稳定划分，封存图片与掩码只留空占位。复算从开发分数表开始，不重新训练。

```sh
.venv/bin/python -m visionlab gce --run-on VM_NAME --zone asia-northeast1-a --minutes 30 --data /path/to/screw --weights /path/to/checkpoints --optimize
```

## 断线与恢复

远端脚本启动后在后台限时运行。同一远端账号用文件锁防止重复并发执行。监控中保留以 vl 开头的作业编号，命令行作业可在 artifacts/industrial/ 下按 cloud.json 找到目标。上传或启动过程中断时先确认远端状态。连接丢失不表示作业失败，请勿重复提交。

检查 VM 家目录下对应作业目录的 job.log 和 exit.code。退出码 0 表示成功，124 通常表示超时，75 表示已有作业占用锁。原实例运行时可用以下命令重新下载成功作业。它会检查项目、实例和完成标记，不启动实验。

```sh
.venv/bin/python -m visionlab gce --collect JOB_ID
```

回传文件为指定的开发 ZIP 和可选分析 JSON。工作台核对复算状态、算法名称及 ZIP 的 SHA-256 后显示比较结果。监控库的 local 表示记录保存在工作台。断线时的实时采样不会自动补齐。若实例已关闭，需先确认原磁盘仍在、费用与授权，再恢复连接。运行目录与下载的开发数据保留供复验。


## v0.3 专用工作环境

使用仓库内的 `scripts/vl-bootstrap.sh` 准备云端 CPU 依赖。脚本仅允许在 GCE 的 Linux 镜像构建环境以 root 运行，使用独立 venv。默认不联网安装。可设置 `VL_WHEELHOUSE` 为依赖齐全的离线 wheel 目录，或仅在可联网的镜像构建机上明确设置 `VL_ALLOW_PYPI=1`。不覆盖 GPU 环境。

进入项目内「自主研究 → 新建委托」。首次执行上传白名单脚本，其余动作只提交已注册配方。远端目录按任务编号隔离，每一步独占一个标记目录。断线后通过原任务取回 JSON，不再提交命令。查看[运行边界与实测证据](v0.3.md)。

`python -m scripts.gce_trial_status` 只读查询本次 T4 申请的实例、磁盘和操作记录。资源状态为空、查询失败、分配失败及停机完成有不同含义。保留磁盘按 Google Cloud 实际计费规则核对，不能从配额或机器型号推算实际应付金额。
