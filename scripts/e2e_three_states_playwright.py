"""阶段 5 三态真实浏览器取证（Playwright, 容器内运行）。

登录演示账号 → 依次发送三态消息 → 分阶段 DOM 断言 → 截图落盘。
- state1 normal：完整回答，无错误。
- state2 fail  ：显式错误帧 → 错误提示，无正文。
- state3 error ：上游一帧正文后提前 EOF → 流式阶段应可见部分正文；终态必须出现「中断/失败」提示，且禁止出现「手动停止/回答完成」误显。
输出机器可复核的断言日志；任一硬断言失败则 exit 1。
"""
import pathlib
import re
import sys
import traceback

from playwright.sync_api import sync_playwright

BASE = "http://campusmind-e2e-web:5173"
SHOTS = pathlib.Path("/app/evidence/07-feature-screenshots/stage5_three_states")
SHOTS.mkdir(parents=True, exist_ok=True)
LOG = []


def note(msg: str) -> None:
    print(msg, flush=True)
    LOG.append(msg)


def find_box(page):
    for sel in ("textarea", "div[contenteditable='true']", "input[type='text']"):
        loc = page.locator(sel)
        if loc.count() > 0:
            return loc.last
    raise RuntimeError("no input box found")


def main() -> int:
    ok = True
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        ctx = browser.new_context(viewport={"width": 1366, "height": 900}, locale="zh-CN")
        page = ctx.new_page()
        try:
            page.goto(BASE + "/login", wait_until="networkidle", timeout=30000)
            page.screenshot(path=str(SHOTS / "state0_login.png"), full_page=True)
            page.locator('input[type="email"]').first.fill("demo@ynufe.edu.cn")
            page.locator('input[type="password"]').first.fill("Demo123456")
            page.get_by_role("button", name=re.compile("登录|登 录")).first.click()
            page.wait_for_url(re.compile(r"/app"), timeout=20000)
            note("LOGIN_OK url=" + page.url)

            page.goto(BASE + "/app/chat", wait_until="networkidle", timeout=30000)
            page.wait_for_timeout(1000)
            page.screenshot(path=str(SHOTS / "state0_chat.png"), full_page=True)

            # state1: normal
            box = find_box(page)
            box.click()
            box.fill("请演示正常完成回答 [[mode:normal]]")
            box.press("Enter")
            page.wait_for_timeout(8000)
            page.screenshot(path=str(SHOTS / "state1_normal.png"), full_page=True)
            body = page.locator("body").inner_text()
            c1 = {"演示助手": "演示助手" in body, "normal 模式": "normal 模式" in body}
            note(f"CASE state1_normal checks={c1}")
            ok = ok and all(c1.values())

            # state2: fail
            box = find_box(page)
            box.click()
            box.fill("请演示显式错误帧 [[mode:fail]]")
            box.press("Enter")
            page.wait_for_timeout(6000)
            page.screenshot(path=str(SHOTS / "state2_fail.png"), full_page=True)
            body = page.locator("body").inner_text()
            c2 = {
                "AI 回答失败": "AI 回答失败" in body,
                "AI_PROVIDER_UNAVAILABLE": "AI_PROVIDER_UNAVAILABLE" in body,
                "不误显手动停止": "手动停止" not in body,
            }
            note(f"CASE state2_fail checks={c2}")
            ok = ok and all(c2.values())

            # state3: error —— 轮询捕获流式部分正文窗口（mock delta 后延迟 3s 再断开）
            box = find_box(page)
            box.click()
            box.fill("请演示上游提前关闭 [[mode:error]]")
            box.press("Enter")
            partial_visible = False
            for _ in range(60):  # ≤12s
                page.wait_for_timeout(200)
                if "即将被中断" in page.locator("body").inner_text():
                    partial_visible = True
                    break
            if partial_visible:
                page.screenshot(path=str(SHOTS / "state3_streaming_partial.png"), full_page=True)
            note(f"CASE state3_streaming checks={{'部分正文流式可见': {partial_visible}}}")
            ok = ok and partial_visible
            page.wait_for_timeout(6000)
            page.screenshot(path=str(SHOTS / "state3_error.png"), full_page=True)
            body = page.locator("body").inner_text()
            c3 = {
                "中断提示": ("AI 流式响应中断" in body) or ("AI 回答失败" in body),
                "不误显成功": "回答已完成" not in body,
                "不误显手动停止": "手动停止" not in body,
            }
            note(f"CASE state3_error checks={c3}")
            ok = ok and all(c3.values())
            note("ALL_STATES_DONE ok=" + str(ok))
        except Exception:
            ok = False
            note("EXCEPTION\n" + traceback.format_exc())
            try:
                page.screenshot(path=str(SHOTS / "stateX_exception.png"), full_page=True)
            except Exception:
                pass
        finally:
            browser.close()
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())