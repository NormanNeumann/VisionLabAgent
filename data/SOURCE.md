# 历史分割实验

[来源与实验版本](https://github.com/NormanNeumann/single-image-segmentation-showcase/tree/44b976c68dbad504c02f9370a6618092a13ca75d/experiments) · [监控数据说明](https://github.com/NormanNeumann/normanneumann.github.io/tree/main/projects/visionlab/monitor)

训练 24 行、选型 90 行、评测 24 行。指标存储为比例，展示差值时乘 100 得到百分点。使用种子 0、1、42 配对，不混合 single 和 multi。两个历史评测分区均已公开，只能用于回放。这里没有原始预测、模型权重或新留出集。

## 逐图诊断

diagnosis/manifest.csv 与 confirmation_images.csv 来自上述提交的 experiments/k_results。逐图分数为该图实际出现的四个目标类别中的平均 IoU。pixels.json 与 pets.json 是[冻结推理与迁移检查产物](https://github.com/NormanNeumann/VisionLabAgent/actions/runs/48463929285)。混淆矩阵的行为真值、列为预测，类别依次为建筑、天空、窗、楼梯。仅计四类真值像素，SegFormer 另有“其他”预测列。归档包校验、输入与标签摘要、模型版本见工作流及产物。
