"""Make a self-contained read-only preview from the project's archived observations."""

import csv
import json
from pathlib import Path

from visionlab.loop import example
from visionlab.store import ROOT


def build(destination):
    assets = ROOT / "web/assets"
    with (ROOT / "data/training.csv").open() as f:
        samples = [
            [int(r["seed"]), r["arm"], int(r["step"]), float(r["mean_l1"])]
            for r in csv.DictReader(f)
        ]
    records = example("confirmed")
    data = json.dumps(
        {"training": samples, "steps": records["steps"], "message": records["message"]},
        ensure_ascii=False,
    ).replace("<", "\\u003c")
    style = "\n".join(
        (assets / x).read_text() for x in ("base.css", "research.css", "fieldwork.css")
    )
    code = "\n".join(
        (assets / x).read_text() for x in ("telemetry.js", "validation.js")
    )
    html = (
        """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'">
<title>VisionLab · v0.4 监控与轮后分析</title><style>"""
        + style
        + """
main{max-width:1240px;margin:auto;padding:30px 22px}
header{display:flex;align-items:center;justify-content:space-between;gap:12px}
header b{color:#3459ec;font-size:19px}
h1{margin:14px 0 4px}
footer{font-size:12px;color:#61728d}
</style><main><header><b>VisionLab　/　v0.4</b><span class="tag">只读 · 历史记录</span></header>
<h1>监控与轮后分析</h1>
<p class="muted">两个独立项目的实测存档。拖动滑块浏览采样，切换读码指标查看同分区的变化。</p>
<button id="v4-case" hidden></button><div id="v4-records" class="v4" hidden></div>
<footer>训练曲线取自建筑分割历史记录。读码结果取自 v0.3 云端 CPU 运行。此页面不连接模型或启动实验。</footer>
</main><script>
const $=id=>document.getElementById(id);
function el(tag,text,cls){const n=document.createElement(tag);n.textContent=text;if(cls)n.className=cls;return n;}
const archive="""
        + data
        + """;
const workspaceAPI={read:async()=>archive},researchAPI=async()=>archive;
"""
        + code
        + """
$('v4-case').click();
</script></html>"""
    )
    destination.parent.mkdir(exist_ok=True, parents=True)
    destination.write_text(html, encoding="utf-8")


if __name__ == "__main__":
    build(ROOT / "artifacts/VisionLab-v0.4-preview.html")
