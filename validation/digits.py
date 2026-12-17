"""Independent workflow validation case. No digits-specific branches in the workbench."""

from visionlab.pipeline import Contract, Variant

SOURCE = "https://scikit-learn.org/stable/auto_examples/classification/plot_digits_classification.html"
QUESTION = "能否改变手写数字分类的预处理或分类器，保持准确率并降低推理时间？"
CRITERIA = (
    "复现公开示例的 0.97（仅保留两位小数），容许低 0.005。额外比较同机同批次推理时间。"
)


def materials():
    from pathlib import Path

    return (
        QUESTION,
        CRITERIA,
        [
            dict(
                name="protocol.md",
                text=QUESTION
                + "\n"
                + CRITERIA
                + "\n"
                + SOURCE
                + "\n原实验数据 load_digits。测试后 50%，不洗牌。独立开发时只使用前半段。",
            ),
            dict(name="digits.py", text=Path(__file__).read_text()),
        ],
    )


def setup(project, revision):
    return (
        Contract(
            project=project,
            revision=revision,
            metric="accuracy",
            direction="max",
            tolerance=0.005,
            cost="batch_ms",
            min_saving=0.1,
            reference=0.97,
            reference_source=SOURCE,
            max_trials=2,
        ),
        Variant(
            key="original",
            change="原项目 SVC",
            hypothesis="保持原切分与超参数能够复现",
            config={"gamma": 0.001},
        ),
        [
            Variant(
                key="scaled",
                change="把像素线性缩放至 0 到 1，使用自适应核宽度",
                hypothesis="缩放可能减少尺度敏感性",
                config={"gamma": "scale"},
            ),
            Variant(
                key="linear",
                change="用线性分类器替换核方法",
                hypothesis="减少推理开销，检验准确率损失",
                config={"C": 1.0},
                bounds={"C": [0.01, 10.0]},
            ),
        ],
        ("digits-development-within-first-half", "digits-official-last-half"),
    )


def evaluate(variant, split, emit):
    from statistics import median
    from time import perf_counter
    from sklearn.datasets import load_digits
    from sklearn.svm import SVC, LinearSVC
    from sklearn.model_selection import train_test_split

    x, y = load_digits(return_X_y=True)
    a, b, c, d = train_test_split(x, y, shuffle=False, test_size=0.5)
    if split == "digits-development-within-first-half":
        a, b, c, d = train_test_split(a, c, shuffle=False, test_size=0.25)
    elif split != "digits-official-last-half":
        raise ValueError("未知分区")
    if variant.key == "scaled":
        a, b = a / 16.0, b / 16.0
    model = (
        LinearSVC(random_state=42, max_iter=20000, **variant.config)
        if variant.key == "linear"
        else SVC(**variant.config)
    )
    start = perf_counter()
    model.fit(a, c)
    elapsed = 1000 * (perf_counter() - start)
    model.predict(b)
    times = []
    for step in range(1, 8):
        start = perf_counter()
        pred = model.predict(b)
        times.append(1000 * (perf_counter() - start))
        emit(step, 7, {"batch_ms": times[-1]})
    return dict(
        accuracy=float((pred == d).mean()),
        batch_ms=median(times),
        fit_ms=elapsed,
        samples=len(b),
        errors=int((pred != d).sum()),
    )
