"""Exercise the real workbench in Chromium against a disposable local database."""

import json
import os
import socket
import tempfile
import threading
import time
from pathlib import Path

import uvicorn
from playwright.sync_api import expect, sync_playwright


def check(page, url):
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on(
        "console", lambda msg: errors.append(msg.text) if msg.type == "error" else None
    )
    page.on(
        "response",
        lambda r: errors.append(f"{r.status} {r.url}") if r.status >= 400 else None,
    )
    page.set_default_timeout(10000)
    page.goto(url)
    projects = page.locator('[data-page="projects"]').first
    projects.click()
    page.locator('[data-panel="projects"] [data-start]').click()
    question = page.locator('#brief-form [name="question"]')
    question.fill("能否保持准确率？")
    page.locator('#brief-form [name="name"]').fill("复验测试")
    page.locator('#brief-form [name="token_budget_k"]').fill("20")
    page.locator("#save-brief").click()
    current = page.locator("#overview .charter-card > .question-text")
    expect(current).to_have_text("能否保持准确率？")
    address = page.url

    for action, proposal in [
        ("批准并签发新版本", "提高准确率？"),
        ("驳回并记录人工覆写", "放宽阈值？"),
    ]:
        page.get_by_role("button", name="编辑研究", exact=True).click()
        question.fill(proposal)
        page.locator("#revision-reason").fill("复核开发集表现")
        page.locator("#save-brief").click()
        review = page.locator(".charter-card")
        expect(review.locator("dd")).to_contain_text(proposal)
        page.reload()
        reason = page.get_by_label("审批理由")
        button = page.get_by_role("button", name=action)
        button.click()
        expect(reason).to_be_focused()
        reason.fill("已复核判据")
        button.click()
        expect(reason).to_have_count(0)
        expect(current).to_have_text("提高准确率？")
        expect(page.locator("#overview .title-row .pill-info")).to_have_text("v2")
    override = page.locator(".charter-card").get_by_text(
        "该版本含人工覆写", exact=False
    )
    expect(override).to_be_visible()
    print("PASS: submit, reload, approve v2, reject and retain v2")

    for action in ("归档", "移入回收站"):
        projects.click()
        active = page.locator("#brief-list .item-row")
        page.locator("#brief-list").get_by_role("button", name=action).click()
        page.locator("#delete-item-confirm").click()
        expect(page.locator("#delete-item-dialog")).not_to_be_visible()
        expect(page.locator('[data-panel="projects"]')).to_be_visible()
        expect(page).to_have_url(url + "#projects")
        expect(active).to_have_count(0)
        page.reload()
        page.locator('[data-panel="projects"] summary').click()
        inactive = page.locator("#inactive-items")
        expect(inactive).to_contain_text("复验测试 · v2")
        inactive.get_by_role("button", name="恢复").click()
        active.click()
        expect(current).to_have_text("提高准确率？")
        expect(override).to_be_visible()
        expect(page).to_have_url(address)
        print("PASS:", action, "and restore same study with revision and override")
    page.get_by_text("实验执行与实时大屏", exact=True).click()
    page.get_by_label("Mac 本地轻量执行：硬约束锁定").check()
    for decision in ("驳回并停止", "批准本次复验"):
        page.get_by_label("我已审阅此脚本").check()
        page.get_by_role("button", name="在 Mac 本地运行轻量实验").click()
        reason = page.get_by_label("复验审批理由")
        expect(reason).to_be_visible(timeout=45000)
        expect(page.get_by_text("封存集 899 个样本", exact=False)).to_be_visible()
        page.reload()
        page.get_by_text("实验执行与实时大屏", exact=True).click()
        reason.fill("核对复验范围")
        page.get_by_role("button", name=decision).click()
        result = "已驳回复验" if decision.startswith("驳回") else "最近本地运行已完成"
        expect(page.get_by_text(result, exact=False)).to_be_visible(timeout=30000)
        print("PASS: digits", decision)
    from hashlib import sha256
    from sklearn.datasets import load_digits

    images, targets = load_digits(return_X_y=True)
    labels = "id,label\n" + "".join(
        f"{sha256(x.tobytes()).hexdigest()},{y}\n"
        for x, y in list(zip(images, targets))[len(images) // 2 :]
    )
    page.get_by_role("button", name="轮后分析", exact=True).click()
    with page.expect_file_chooser() as selection:
        page.get_by_role("button", name="选择封存标签表复算").click()
    selection.value.set_files(
        dict(name="labels.csv", mimeType="text/csv", buffer=labels.encode())
    )
    expect(
        page.get_by_text("已用外部标签表复算封存分类指标", exact=False).last
    ).to_be_visible()
    page.reload()
    page.get_by_text("实验执行与实时大屏", exact=True).click()
    expect(
        page.get_by_text("已用外部标签表复算封存分类指标", exact=False).first
    ).to_be_visible()
    print("PASS: external labels, sealed accuracy and macro recall after reload")
    page.get_by_label("我已审阅此脚本").check()
    page.get_by_role("button", name="在 Mac 本地运行轻量实验").click()
    expect(page.get_by_text("查看探针证据")).to_be_visible(timeout=30000)
    page.reload()
    expect(page.locator(".charter-card dd")).to_contain_text("已用封存数据不得复用")
    page.get_by_label("审批理由", exact=True).fill("保留原始数据说明")
    page.get_by_role("button", name="驳回并记录人工覆写").click()
    expect(page.get_by_text("查看探针证据")).to_have_count(0)
    print("PASS: reuse blocked, automatic proposal, reload and reject")

    page.get_by_role("button", name="编辑研究", exact=True).click()
    page.locator('#brief-form [name="token_budget_k"]').fill("40")
    page.locator("#revision-reason").fill("增加对照实验")
    page.locator("#save-brief").click()
    page.get_by_label("预算审批理由").fill("允许 40k")
    page.get_by_role("button", name="批准预算，继续审阅").click()
    expect(page.get_by_text("预算已批准", exact=False)).to_be_visible()
    expect(page.locator("#overview .title-row .pill-info")).to_have_text("v2")
    page.reload()
    page.get_by_label("审批理由", exact=True).fill("确认预算与任务书")
    page.get_by_role("button", name="批准并签发新版本").click()
    expect(page.locator("#overview .title-row .pill-info")).to_have_text("v3")
    print("PASS: separate budget approval and issue v3")

    cloud = page.get_by_role("button", name="GCP 云端计算（保留）", exact=True)
    page.get_by_text("实验执行与实时大屏", exact=True).click()
    cloud.click()
    page.get_by_label("GCP 云端计算：本阶段暂缓").check()
    page.get_by_label("实验环境", exact=True).select_option("screw")
    page.get_by_label("现有专用 VM 名称").fill("vl-test")
    page.get_by_label("screw 目录绝对路径").fill("/tmp/test-only")
    page.get_by_label("同意上传开发图片").check()
    page.get_by_role("button", name="申请 T4 训练审批").click()
    expect(page.get_by_text("T4 训练待审批", exact=False)).to_be_visible()
    page.reload()
    page.get_by_text("实验执行与实时大屏", exact=True).click()
    cloud.click()
    page.get_by_label("GCP 云端计算：已解锁").uncheck()
    expect(page.get_by_role("button", name="批准并提交本次训练")).to_be_disabled()
    page.get_by_label("训练审批理由").fill("仅验证审批，不执行")
    page.get_by_role("button", name="驳回训练").click()
    expect(page.get_by_text("已驳回，未提交云端训练。")).to_be_visible()
    print("PASS: training request, reload, disable cloud and reject")
    # Simulate a v2 worker killed after reserving a call, seen from v3.
    from sqlalchemy import select
    from visionlab.research import items, ledger, cloud_runs
    from visionlab.store import connect

    engine = connect()
    try:
        with engine.begin() as db:
            item = db.scalar(select(items.c.id))
            run = "GCE-" + "a" * 32
            db.execute(
                cloud_runs.insert().values(
                    id=run,
                    active=item,
                    item=item,
                    target="mock",
                    payload=dict(
                        run=run,
                        job="vl" + "b" * 32,
                        revision=3,
                        vm="vl-test",
                        zone="test",
                        mode="zxing",
                        state="running",
                        fingerprint="c" * 64,
                    ),
                )
            )
            db.execute(
                ledger.insert().values(
                    id="d" * 64,
                    item=item,
                    revision=2,
                    payload=dict(
                        started=1,
                        tracked=True,
                        model="mock",
                        role="main",
                        status="调用中",
                        reserved_tokens=2000,
                    ),
                )
            )
    finally:
        engine.dispose()
    page.reload()
    page.get_by_role("button", name="活动与账本", exact=True).click()
    expect(page.get_by_text("模型计费待核对 · v2")).to_be_visible()
    page.get_by_label("账单总 Token 数").fill("321")
    page.get_by_label("核对依据（请勿填写密钥）").fill("模拟供应商账单")
    page.get_by_label("已确认调用结束并核对供应商账单").check()
    page.get_by_role("button", name="确认用量并记账").click()
    expect(page.get_by_text("模型计费待核对 · v2")).to_have_count(0)
    page.get_by_role("button", name="用量与预算", exact=True).click()
    expect(page.get_by_text("跨版本常规用量 321 · 预留 0", exact=False)).to_be_visible()
    print("PASS: reconcile prior revision and replace reservation with usage")
    page.get_by_text("实验执行与实时大屏", exact=True).click()
    cloud.click()
    expect(page.get_by_text("云作业待核对", exact=True)).to_be_visible()
    page.get_by_label("远端核对依据").fill("模拟远端已结束")
    page.get_by_label("已在云端确认原作业停止").check()
    page.get_by_role("button", name="核对并解除占用").click()
    expect(page.get_by_text("已核对，未再提交。", exact=False)).to_be_visible()
    print("PASS: reconcile lost cloud worker with GCP disabled")
    projects.click()
    page.locator('[data-panel="projects"] [data-start]').click()
    question.fill("Wine 分类能否通过改变邻域或归一化提高准确率？")
    page.locator('#brief-form [name="name"]').fill("Wine 单因素对照")
    page.locator("#save-brief").click()
    page.locator(".charter-card summary").filter(has_text="任务书审查").click()
    page.get_by_text("从适配器生成单因素实验设计", exact=True).click()
    page.get_by_label("设计来源").select_option("wine")
    page.get_by_role("button", name="生成实验设计预览").click()
    expect(page.get_by_text("待核对的单因素实验", exact=True)).to_be_visible()
    page.get_by_label("实验设计依据").fill("固定样本与投票方式，先检验邻域大小")
    page.get_by_role("button", name="提交设计与预算审批").click()
    page.get_by_label("预算审批理由").fill("允许两轮和两分钟")
    page.get_by_role("button", name="批准预算，继续审阅").click()
    expect(page.get_by_text("预算已批准", exact=False)).to_be_visible()
    page.get_by_label("审批理由", exact=True).fill("核对指标和设计")
    page.get_by_role("button", name="批准并签发新版本").click()
    expect(page.locator("#overview .title-row .pill-info")).to_have_text("v2")
    page.reload()
    page.get_by_text("实验执行与实时大屏", exact=True).click()
    page.get_by_label("我已审阅此脚本").check()
    page.get_by_role("button", name="在 Mac 本地运行轻量实验").click()
    expect(page.get_by_text("冻结候选 h3", exact=False)).to_be_visible(timeout=30000)
    page.get_by_label("复验审批理由").fill("检查开发反例与冻结候选")
    page.get_by_role("button", name="批准本次复验").click()
    expect(page.get_by_text("最近本地运行已完成", exact=False)).to_be_visible(
        timeout=30000
    )
    page.get_by_role("button", name="轮后分析", exact=True).click()
    expect(page.get_by_text("出现退步，转向 h3", exact=False).first).to_be_visible()
    expect(page.get_by_text("独立分区达到事前预测", exact=False).last).to_be_visible()
    print("PASS: Wine design, budget, issue, reload, pivot and frozen evaluation")
    token = page.locator('meta[name="visionlab-session"]').get_attribute("data-token")
    model = page.request.post(
        url + "api/research/models",
        headers={
            "X-VisionLab": token,
            "X-Model-Key": "mock-local-only",
        },
        data=dict(
            name="mock",
            protocol="chat",
            url="https://example.invalid/v1/chat/completions",
            model="mock",
            storage="session",
        ),
    )
    assert model.ok, model.text()
    page.reload()
    projects.click()
    page.locator('[data-panel="projects"] [data-start]').click()
    question.fill("如何降低 Digits 遮挡像素的重建误差？")
    page.locator('#brief-form [name="name"]').fill("像素重建")
    page.locator('#brief-form [name="token_budget_k"]').fill("60")
    page.locator("#save-brief").click()
    expect(current).to_have_text("如何降低 Digits 遮挡像素的重建误差？")
    page.locator(".charter-card summary").filter(has_text="任务书审查").click()
    page.get_by_text("澄清目标与执行条件", exact=True).click()
    page.get_by_label("主指标名称", exact=True).fill("mae")
    page.get_by_label("主指标单位", exact=True).fill("灰度级")
    page.get_by_label("最低改善量", exact=True).fill("0.1")
    page.get_by_label("执行环境", exact=True).select_option("sandbox")
    page.get_by_role("button", name="检查执行条件").click()
    expect(page.get_by_text("当前本机执行器无法隔离", exact=False)).to_be_visible()
    page.get_by_label("执行环境", exact=True).select_option("trusted")
    expect(page.get_by_text("当前本机执行器无法隔离", exact=False)).to_have_count(0)
    print("PASS: local charter review, blocked sandbox and stale feedback reset")
    page.get_by_text("论文阅读与摘录", exact=True).click()
    page.get_by_label("论文标题").fill("本地测试材料")
    page.get_by_label("DOI、arXiv 编号或来源").fill("fixture")
    page.get_by_label("页码或章节").fill("方法")
    reader = page.get_by_label("论文阅读区")
    reader.fill("private prefix. directional pixel estimate")
    reader.evaluate("(field) => field.setSelectionRange(16,field.value.length)")
    page.get_by_role("button", name="仅保存选中摘录").click()
    expect(page.get_by_text("本地测试材料 · 方法", exact=True)).to_be_visible()
    page.get_by_label("选择项目文本").set_input_files(
        dict(
            name="README.md",
            mimeType="text/plain",
            buffer=b"Digits pixel reconstruction data and evaluation",
        )
    )
    page.get_by_role("button", name="检索项目证据").click()
    page.get_by_text("提出新假设与实验设计", exact=True).click()
    page.get_by_label("假设设计模式").select_option("review")
    page.get_by_label("本地测试材料 · 方法", exact=False).check()
    page.get_by_role("button", name="预览任务书审查请求").click()
    expect(
        page.locator(".design-review pre").filter(has_text="directional pixel estimate")
    ).to_be_visible()
    expect(
        page.locator(".design-review pre").filter(has_text="private prefix")
    ).to_have_count(0)
    page.get_by_label("允许向 mock / mock（example.invalid）发送上述内容一次").check()
    page.get_by_role("button", name="生成任务书审查建议").click()
    expect(page.get_by_text("任务书审查建议", exact=True)).to_be_visible()
    expect(page.get_by_text("待澄清 · 如何划分独立样本？")).to_be_visible()
    print("PASS: paper selection, scoped disclosure and evidence-backed review")
    page.get_by_label("假设设计模式").select_option("builtin")
    preview = page.get_by_role("button", name="预览假设生成请求")
    preview.click()
    send = page.get_by_role("button", name="生成竞争假设")
    expect(send).to_be_disabled()
    page.get_by_label("主指标最小改善量").fill("0.1")
    expect(send).to_have_count(0)
    preview.click()
    page.get_by_label("允许向 mock / mock（example.invalid）发送上述内容一次").check()
    send.click()
    expect(page.get_by_text("待核对的竞争假设", exact=True)).to_be_visible()
    page.reload()
    page.get_by_label("假设审阅依据").fill("核对基线和两个单因素干预")
    page.get_by_role("button", name="提交假设与实验预算审批").click()
    expect(page.get_by_label("预算审批理由")).to_be_visible()
    changes = page.locator(".charter-card dd")
    expect(changes.filter(has_text="灰度先验")).to_be_visible()
    expect(changes.filter(has_text="Digits 原始灰度图")).to_have_count(2)
    expect(changes.filter(has_text="本机 CPU")).to_have_count(2)
    print(
        "PASS: hypothesis preview, consent reset, mocked model, reload and budget gate"
    )
    projects.click()
    page.locator('[data-panel="projects"] [data-start]').click()
    question.fill("能否用隔离预测核降低 Digits 像素误差？")
    page.locator('#brief-form [name="name"]').fill("WebAssembly 重建")
    page.locator("#save-brief").click()
    expect(current).to_have_text("能否用隔离预测核降低 Digits 像素误差？")
    page.locator(".charter-card summary").filter(has_text="任务书审查").click()
    page.get_by_text("从适配器生成单因素实验设计", exact=True).click()
    page.get_by_label("设计来源").select_option("wasm")
    page.get_by_role("button", name="生成实验设计预览").click()
    expect(page.get_by_text("运行环境指纹", exact=False).first).to_be_visible()
    page.get_by_label("实验设计依据").fill("独立实例，只允许传入邻域特征和参数")
    page.get_by_role("button", name="提交设计与预算审批").click()
    page.get_by_label("预算审批理由").fill("允许两轮和两分钟")
    page.get_by_role("button", name="批准预算，继续审阅").click()
    expect(page.get_by_text("预算已批准", exact=False)).to_be_visible()
    page.get_by_label("审批理由", exact=True).fill("核对预测核指纹")
    page.get_by_role("button", name="批准并签发新版本").click()
    expect(page.locator("#overview .title-row .pill-info")).to_have_text("v2")
    page.reload()
    page.get_by_text("实验执行与实时大屏", exact=True).click()
    page.get_by_label("我已核对并授权本次沙箱预测").check()
    page.get_by_role("button", name="在 Mac 本地运行轻量实验").click()
    expect(page.get_by_text("冻结候选 h2", exact=False)).to_be_visible(timeout=30000)
    page.get_by_label("复验审批理由").fill("冻结 h2，宿主对照真值")
    page.get_by_role("button", name="批准本次复验").click()
    expect(page.get_by_text("最近本地运行已完成", exact=False)).to_be_visible(
        timeout=30000
    )
    print("PASS: Wasmtime preview, approval, isolated execution and frozen h2")
    assert not errors, errors


def main():
    with tempfile.TemporaryDirectory() as folder, socket.socket() as sock:
        os.environ.pop("VL_CLOUD_SQL_INSTANCE", None)
        os.environ["VL_DATABASE_URL"] = f"sqlite:///{folder}/app.db"
        os.environ["VL_DB"] = str(Path(folder) / "monitor.db")
        from unittest.mock import patch

        # Never allow a browser regression to invoke cloud tools.
        import httpx
        from visionlab import gce
        from visionlab.api import create_app
        from visionlab.credentials import Secrets

        def mock_provider(request):
            assert request.url.host == "example.invalid"
            first = dict(
                mechanism="灰度先验可降低噪声",
                rationale="检验先验收缩",
                confound="保持分区不变",
                evidence=["S1"],
                gain=0.15,
                parameter="prior",
                value=0.4,
            )
            second = dict(
                first, mechanism="垂直邻域可纠偏", parameter="vertical", value=0.5
            )
            answer = json.dumps(dict(experiments=[first, second]))
            if "directional pixel estimate" in request.content.decode():
                answer = json.dumps(
                    dict(
                        findings=[
                            dict(
                                field="data",
                                kind="missing",
                                source="P1",
                                quote="directional pixel estimate",
                                question="如何划分独立样本？",
                                impact="决定样本分区",
                            )
                        ]
                    )
                )
            return httpx.Response(
                200,
                json=dict(
                    model="mock",
                    usage=dict(total_tokens=100),
                    choices=[dict(message=dict(content=answer))],
                ),
            )

        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(
            uvicorn.Config(
                create_app(
                    model_transport=httpx.MockTransport(mock_provider),
                    secret_store=Secrets(None),
                ),
                log_level="warning",
            )
        )
        task = threading.Thread(
            target=server.run, kwargs={"sockets": [sock]}, daemon=True
        )
        task.start()
        try:
            for _ in range(200):
                if server.started:
                    break
                if not task.is_alive():
                    raise RuntimeError("workbench exited during startup")
                time.sleep(0.05)
            assert server.started
            with (
                patch.object(gce, "command", side_effect=AssertionError) as command,
                patch.object(gce, "gcloud", side_effect=AssertionError) as cloud,
                sync_playwright() as p,
            ):
                browser = p.chromium.launch()
                try:
                    check(browser.new_page(), f"http://127.0.0.1:{port}/")
                    command.assert_not_called()
                    cloud.assert_not_called()
                finally:
                    browser.close()
        finally:
            server.should_exit = True
            task.join(5)


if __name__ == "__main__":
    main()
