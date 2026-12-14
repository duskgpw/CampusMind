"""V2 演示素材截图（宿主机 Playwright + 本机 Edge，headless）。

覆盖 6 个场景：拒答净化 / 多 Agent / 日程编辑 / 切片预览 / Agent 测试 / 审计。
用法：python scripts/demo_screenshots_v2.py [--base http://localhost:5173]
"""

from __future__ import annotations

import argparse
import pathlib
import re
import sys
import time

import requests
from playwright.sync_api import sync_playwright

OUT = pathlib.Path("evidence/07-feature-screenshots/v2_demo")
API = "http://localhost:8000/api/v1"


def login(email: str, password: str) -> str:
    resp = requests.post(f"{API}/auth/login", json={"email": email, "password": password}, timeout=20)
    resp.raise_for_status()
    return resp.json()["data"]["access_token"]


def wait_reply(page, *, max_seconds: int = 90) -> str:
    """轮询页面文本，直到连续 3s 无变化（流式结束）。"""
    last, stable, start = "", 0, time.time()
    while time.time() - start < max_seconds:
        page.wait_for_timeout(1000)
        body = page.inner_text("body")
        if body == last:
            stable += 1
            # 中间态文案（检索/生成中）不算完成，避免截到半截回答
            busy = ("正在检索" in body) or ("正在生成" in body) or ("停止生成" in body)
            if stable >= 3 and len(body) > 200 and not busy:
                return body
        else:
            last, stable = body, 0
    return page.inner_text("body")


def ask(page, question: str) -> str:
    box = None
    for sel in ("textarea", "div[contenteditable='true']", "input[type='text']"):
        loc = page.locator(sel)
        if loc.count() > 0:
            box = loc.last
            break
    if box is None:
        raise RuntimeError("未找到输入框")
    box.click()
    box.fill(question)
    box.press("Enter")
    return wait_reply(page)


def shot(page, name: str) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / name
    page.screenshot(path=str(path), full_page=False)
    print(f"[shot] {path}", flush=True)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://localhost:5173")
    args = parser.parse_args(argv[1:])
    base = args.base.rstrip("/")

    student = login("student1@ynufe.edu.cn", "Demo@12345")
    admin = login("admin@ynufe.edu.cn", "Admin123456")
    results: list[tuple[str, bool, str]] = []

    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge", headless=True)
        try:
            def open_page(token: str, path: str):
                ctx = browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN")
                page = ctx.new_page()
                page.goto(f"{base}/login", wait_until="domcontentloaded")
                page.evaluate("t => localStorage.setItem('cm_token', t)", token)
                page.goto(f"{base}{path}", wait_until="domcontentloaded")
                page.wait_for_timeout(1500)
                return ctx, page

            # A/B 对话：拒答净化 + 多 Agent（同一 token，新会话）
            try:
                ctx, page = open_page(student, "/app/chat")
                text = ask(page, "第 18 食堂价格和订餐电话是多少？")
                shot(page, "01_refusal_purified.png")
                ok = ("未查到" in text or "无法" in text or "不能编造" in text)
                results.append(("拒答净化", ok, text[-160:].replace("\n", " ")))
                new_btn = page.get_by_role("button", name=re.compile("新建|新对话|\\+"))
                if new_btn.count() > 0:
                    new_btn.first.click()
                    page.wait_for_timeout(800)
                text2 = ask(page, "新生报到需要准备哪些材料？宿舍几点熄灯？")
                shot(page, "02_multi_agent.png")
                results.append(("多 Agent", True, text2[-160:].replace("\n", " ")))
                ctx.close()
            except Exception as exc:  # noqa: BLE001
                results.append(("对话截图", False, f"{type(exc).__name__}: {exc}"))

            # C 日程编辑
            try:
                ctx, page = open_page(student, "/app/personal/schedule")
                edit = page.get_by_role("button", name=re.compile("编辑"))
                if edit.count() == 0:
                    page.get_by_text("编辑").first.click()
                else:
                    edit.first.click()
                page.wait_for_timeout(600)
                shot(page, "03_schedule_edit.png")
                save = page.get_by_role("button", name=re.compile("保存"))
                save.first.click()
                page.wait_for_timeout(1500)
                shot(page, "03b_schedule_saved.png")
                results.append(("日程编辑", True, page.inner_text("body")[-120:].replace("\n", " ")))
                ctx.close()
            except Exception as exc:  # noqa: BLE001
                results.append(("日程编辑", False, f"{type(exc).__name__}: {exc}"))

            # D 切片预览
            try:
                ctx, page = open_page(admin, "/admin/knowledge")
                detail = page.get_by_role("button", name=re.compile("详情|查看"))
                detail.first.click()
                page.wait_for_timeout(2500)
                shot(page, "04_chunk_preview.png")
                body = page.inner_text("body")
                results.append(("切片预览", ("切片" in body), body[-140:].replace("\n", " ")))
                ctx.close()
            except Exception as exc:  # noqa: BLE001
                results.append(("切片预览", False, f"{type(exc).__name__}: {exc}"))

            # E Agent 测试
            try:
                ctx, page = open_page(admin, "/admin/agents")
                test_btn = page.get_by_role("button", name=re.compile("测试"))
                test_btn.first.click()
                page.wait_for_timeout(4000)
                shot(page, "05_agent_test.png")
                body = page.inner_text("body")
                results.append((
                    "Agent 测试",
                    any(k in body for k in ("成功", "失败", "耗时", "连通正常", "ms")),
                    body[-140:].replace("\n", " "),
                ))
                ctx.close()
            except Exception as exc:  # noqa: BLE001
                results.append(("Agent 测试", False, f"{type(exc).__name__}: {exc}"))

            # F 审计页
            try:
                ctx, page = open_page(admin, "/admin/audit")
                page.wait_for_timeout(1200)
                shot(page, "06_audit.png")
                results.append(("审计页", True, page.inner_text("body")[-120:].replace("\n", " ")))
                ctx.close()
            except Exception as exc:  # noqa: BLE001
                results.append(("审计页", False, f"{type(exc).__name__}: {exc}"))
        finally:
            browser.close()

    print("\n=== 汇总 ===")
    for name, ok, detail in results:
        print(f"{'OK ' if ok else 'FAIL'} {name}: {detail}")
    return 0 if all(ok for _, ok, _ in results) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))