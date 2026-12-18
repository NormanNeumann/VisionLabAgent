"""Exercise the real workbench in Chromium against a disposable local database."""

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
    assert not errors, errors


def main():
    with tempfile.TemporaryDirectory() as folder, socket.socket() as sock:
        os.environ.pop("VL_CLOUD_SQL_INSTANCE", None)
        os.environ["VL_DATABASE_URL"] = f"sqlite:///{folder}/app.db"
        os.environ["VL_DB"] = str(Path(folder) / "monitor.db")
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(
            uvicorn.Config(
                "visionlab.api:create_app", factory=True, log_level="warning"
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
            with sync_playwright() as p:
                browser = p.chromium.launch()
                try:
                    check(browser.new_page(), f"http://127.0.0.1:{port}/")
                finally:
                    browser.close()
        finally:
            server.should_exit = True
            task.join(5)


if __name__ == "__main__":
    main()
