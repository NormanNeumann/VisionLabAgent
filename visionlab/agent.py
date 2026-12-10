"""Evidence-driven state transitions. A planner may choose among eligible actions only."""

from decimal import Decimal
from sqlalchemy import select
from .store import runs
from .actlog import act_attempt
from .policy import skill
from .harness import execute, StaleTask

CHECKS = {
    "screen": ("总体上涨可能掩盖单图退步", "在完整配对的图像中检索所有种子退步的样本"),
    "pixels": (
        "天空误分建筑增加，或其他在场类别退步",
        "若天空误分是跨种子现象，三个种子天空→建筑计数应均上升；逐类 IoU 可检验其他类别解释",
    ),
    "compare": ("配对评测的关键类可能退步", "如果任一指定判据超限，保留原配置"),
    "factorial": (
        "两个聚类改动可能产生稳定正协同",
        "若配对交互项跨种子变号，无法声称稳定正协同",
    ),
    "verify": ("存储或汇总口径可能影响结果", "若独立复算不一致，停止交付并调查"),
    "inspect": ("类别映射可能互换", "若完全错位，混淆计数集中在副对角线"),
    "repair": ("恢复恒等映射可能消除错误", "修正后准确率应恢复到 100%"),
    "reverse": ("错误来自映射变更", "恢复错误映射后应再次复现原始错误"),
}


def reflect(action, out):
    if action == "screen":
        return f"检查 {out['images']} 张，{out['negatives']} 张在全部种子下降，最弱样本为 {out.get('image','无')}。"
    if action == "pixels":
        return out["summary"]
    if action == "compare":
        diff = out["metrics"]["sky"]["delta"]
        return f"天空 IoU 变化 {diff*100:+.2f} pp。聚合值无法证明退步原因。"
    if action == "factorial":
        m = out["metrics"]["miou"]
        return f"选型集交互项 {100*m['interaction']:+.2f} pp。" + (
            "跨种子变号，未证实稳定协同。" if m["sign_change"] else "需要更多独立样本。"
        )
    if action == "verify":
        return (
            "独立进程复算与存储结果一致。"
            if out["consistent"]
            else "复算冲突，停止交付。"
        )
    return f"合成样例准确率 {out['accuracy']:.0%}，映射 {out['mapping']}。"


def snapshot(engine, task):
    with engine.connect() as db:
        s = skill(db, task)
        records = sorted(
            db.scalars(
                select(runs.c.payload).where(
                    runs.c.task == task, runs.c.version == s["version"]
                )
            ),
            key=lambda x: x["ordinal"],
        )
    timeline = []
    for rec in records:
        a = rec["action"]
        timeline.append(
            dict(
                **rec,
                hypothesis=(rec.get("plan") or {}).get("hypothesis", CHECKS[a][0]),
                prediction=(rec.get("plan") or {}).get("prediction", CHECKS[a][1]),
                reflection=reflect(a, rec["result"]),
            )
        )
    done = {r["action"]: r["result"] for r in timeline}
    spec = s["limits"]
    state = "running"
    decision = "继续检查"
    options = []
    if spec["mode"] == "diagnosis":
        if "screen" not in done:
            options = ["screen"]
        elif not done["screen"]["negatives"]:
            state, decision = "complete", "未发现跨种子稳定退步样本"
        elif "pixels" not in done:
            options = ["pixels"]
        else:
            state = "localized" if done["pixels"]["available"] else "paused"
            decision = done["pixels"]["summary"]
    elif spec["mode"] == "fixture":
        if "inspect" not in done:
            options = ["inspect"]
        elif done["inspect"]["accuracy"] != 0:
            state, decision = "paused", "不符合已知映射故障，停止自动修正"
        elif "repair" not in done:
            options = ["repair"]
        elif done["repair"]["accuracy"] != 1:
            state, decision = "paused", "修复无效，保留反例"
        elif "reverse" not in done:
            options = ["reverse"]
        elif done["reverse"]["confusion"] == done["inspect"]["confusion"]:
            state, decision = (
                "confirmed",
                "合成样例已通过修复与反向复现，确认类别映射错位",
            )
        else:
            state, decision = "paused", "故障未复现"
    else:
        imported = spec["mode"] == "paired"
        if "compare" not in done:
            options = ["compare"]
            if not imported and "factorial" not in done and s["remaining"] >= 3:
                options.append("factorial")
        elif "verify" not in done:
            options = ["verify"]
            if not imported and "factorial" not in done and s["remaining"] >= 2:
                options.insert(0, "factorial")
        elif not done["verify"]["consistent"]:
            state, decision = "paused", "两次指标复算冲突"
        else:
            m = done["compare"]["metrics"]
            sky = (
                m["sky"]["delta"]
                if spec["criterion"] == "mean"
                else min(m["sky"]["by_seed"])
            )
            if imported:
                verified = done["verify"]
                sky = (
                    verified["delta"]["sky"]
                    if spec["criterion"] == "mean"
                    else min(verified["paired"]["sky"])
                )
                guard_passed = Decimal(str(sky)) * 100 >= -Decimal(
                    str(spec["max_drop_pp"])
                )
                gain = verified["delta"][spec["objective"]]
                reasons = []
                if not guard_passed:
                    if spec["criterion"] == "each":
                        seed = done["compare"]["seeds"][
                            verified["paired"]["sky"].index(sky)
                        ]
                        scope = f"种子 {seed} "
                    else:
                        scope = "配对均值"
                    reasons.append(
                        f"{scope}的天空 IoU 下降 {abs(sky)*100:.2f} 个百分点，超过限降 {spec['max_drop_pp']:g} 个百分点"
                    )
                if gain <= 0:
                    reasons.append("目标指标均值未提升")
                decision = (
                    "暂缓替换基线，" + "，".join(reasons)
                    if reasons
                    else "导入结果满足筛选条件，等待独立新样本复验"
                )
                state = "hold" if reasons else "candidate"
            else:
                passed = (
                    sky * 100 >= -spec["max_drop_pp"]
                    and m[spec["objective"]]["delta"] > 0
                )
                state = "candidate" if passed else "hold"
                decision = (
                    "历史数据满足筛选条件，等待新样本复验"
                    if passed
                    else "暂缓替换 4/4 基线，需核对样本构成、计分与映射"
                )
    if options and s["remaining"] == 0:
        state, decision, options = "paused", "实验额度已用尽", []
    return dict(
        skill=s,
        timeline=timeline,
        state=state,
        decision=decision,
        options=options,
        next_checks={a: CHECKS[a] for a in options},
    )


def run(engine, task, steps=50, planner=None, *, checkpoint=None):
    for _ in range(steps):
        view = snapshot(engine, task)
        if checkpoint is not None and checkpoint != (
            view["skill"]["version"],
            len(view["timeline"]),
        ):
            raise StaleTask("任务进度或版本已更新，请重新打开任务")
        if not view["options"]:
            return view
        choice = planner(view) if planner else view["options"][0]
        plan = choice if isinstance(choice, dict) else None
        if plan:
            choice = plan["action"]
        if choice not in view["options"]:
            raise PermissionError("ineligible action")
        if plan is None:
            hypothesis, prediction = view["next_checks"][choice]
            plan = dict(
                action=choice,
                hypothesis=hypothesis,
                prediction=prediction,
                model="offline-policy",
            )
        with act_attempt(engine, task, view, plan):
            execute(
                engine,
                task,
                view["skill"]["version"],
                choice,
                plan=plan,
                expected_completed=checkpoint[1] if checkpoint else None,
            )
        checkpoint = None
    return snapshot(engine, task)
