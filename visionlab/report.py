"""A readable record derived solely from a persisted task snapshot."""


def report(view):
    skill = view["skill"]
    spec = skill["limits"]
    sources = {
        "paired": "用户导入 CSV",
        "replay": "内置历史确认集",
        "diagnosis": "冻结预测与逐图记录",
        "fixture": "合成故障样例",
    }
    lines = [
        "VisionLab 实验记录",
        spec["request"],
        f"任务 {skill['task']} · 版本 {skill['version']}",
        f"数据来源：{sources[spec['mode']]}",
        f"研究状态：{view['state']}　{view['decision']}",
        f"已用动作：{spec['max_actions'] - skill['remaining']} / {spec['max_actions']}",
    ]
    if spec["mode"] in ("paired", "replay"):
        criterion = "每个配对种子" if spec["criterion"] == "each" else "配对种子均值"
        objective = "建筑 IoU" if spec["objective"] == "building" else "四类 mIoU"
        lines.append(
            f"筛选条件：{objective} 均值提升，天空 IoU 限降 {spec['max_drop_pp']:g} 个百分点，按{criterion}判断。"
        )
    if spec.get("source_sha256"):
        lines.append(f"原始 CSV SHA-256：{spec['source_sha256']}")
    for event in view["timeline"]:
        lines.extend(
            [
                "",
                f"第 {event['ordinal']} 步 · {event['action']}",
                event["hypothesis"],
                event["prediction"],
                event["reflection"],
                f"证据记录：{event['id']}",
            ]
        )
        if event["action"] == "compare":
            metrics = event["result"]["metrics"]
            seeds = event["result"]["seeds"]
            lines.append("种子 / 建筑 IoU / 天空 IoU / 四类 mIoU（变化，单位为百分点）")
            for i, seed in enumerate(seeds):
                values = [
                    f"{100 * metrics[key]['by_seed'][i]:+.2f}"
                    for key in ("building", "sky", "miou")
                ]
                lines.append(f"{seed} / " + " / ".join(values))
    if view["options"]:
        lines.append("待执行检查：" + "、".join(view["options"]))
    if spec["mode"] == "paired":
        lines.append("解释范围：复核同一份输入的配对指标。新样本上的效果仍待独立检验。")
    return "\n".join(lines) + "\n"
