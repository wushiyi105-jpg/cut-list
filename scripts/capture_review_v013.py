"""用本机 Edge 截取 Cut List v0.1.3 复核页，并记录 DOM 检查结果。"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

from playwright.sync_api import Page, sync_playwright


def _png_size(path: Path) -> tuple[int, int]:
    data = path.read_bytes()[:24]
    return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")


def _overflow(page: Page) -> dict[str, Any]:
    return page.evaluate("""() => {
      const d = document.documentElement;
      const b = document.body;
      return {scrollWidth: d.scrollWidth, clientWidth: d.clientWidth,
              bodyScrollWidth: b.scrollWidth, innerWidth: window.innerWidth};
    }""")


def _shot(page: Page, path: Path, checks: list[dict[str, Any]], name: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(path), full_page=True)
    width, height = _png_size(path)
    overflow = _overflow(page)
    checks.append({
        "name": f"{name} 无横向溢出",
        "ok": overflow["scrollWidth"] <= overflow["clientWidth"] + 1 and overflow["bodyScrollWidth"] <= overflow["clientWidth"] + 1,
        "detail": overflow,
    })
    checks.append({"name": f"{name} 截图已生成", "ok": path.exists() and path.stat().st_size > 1000,
                   "detail": {"path": str(path), "width": width, "height": height, "bytes": path.stat().st_size}})


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:8000")
    parser.add_argument("--plan-id", required=True)
    parser.add_argument("--review-id", required=True)
    parser.add_argument("--shots", default="assets/shots")
    parser.add_argument("--evidence", default="assets/evidence/cut-list-v0.1.3-review-ui.json")
    parser.add_argument("--markdown", default="assets/evidence/cut-list-v0.1.3-review.md")
    args = parser.parse_args()
    base = args.base.rstrip("/")
    shots = Path(args.shots)
    checks: list[dict[str, Any]] = []
    screenshot_paths: list[str] = []

    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge", headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 900}, device_scale_factor=1)
        page = context.new_page()

        record_url = f"{base}/app/plans/{args.plan_id}"
        page.goto(record_url, wait_until="networkidle")
        checks.append({"name": "结果页有 AI 复核入口", "ok": page.get_by_role("link", name="AI 复核这张图").count() == 1,
                       "detail": record_url})
        shot = shots / "cut-list-v0.1.3-record-1280.png"
        _shot(page, shot, checks, "结果页 1280")
        screenshot_paths.append(str(shot))

        consent_url = f"{base}/app/plans/{args.plan_id}/review"
        page.goto(consent_url, wait_until="networkidle")
        checks.append({"name": "确认页含会发送", "ok": page.get_by_text("会发送", exact=True).count() >= 1, "detail": consent_url})
        checks.append({"name": "确认页含不会发送", "ok": page.get_by_text("不会发送", exact=True).count() >= 1, "detail": consent_url})
        shot = shots / "cut-list-v0.1.3-consent-1280.png"
        _shot(page, shot, checks, "确认页 1280")
        screenshot_paths.append(str(shot))

        page.check('input[name="confirm_send"]')
        page.get_by_role("button", name="开始复核").click()
        page.wait_for_load_state("networkidle")
        review_url = page.url
        actual_review_id = review_url.split("?")[0].rstrip("/").rsplit("/", 1)[-1]
        checks.append({"name": "已生成新的复核记录", "ok": actual_review_id.startswith("review-"),
                       "detail": actual_review_id})
        checks.append({"name": "复核页 5 步轨迹", "ok": page.locator(".trace-table tbody tr").count() == 5,
                       "detail": f"rows={page.locator('.trace-table tbody tr').count()}"})
        checks.append({"name": "复核页高风险判断", "ok": page.locator(".review-chip.high").count() == 1,
                       "detail": page.locator(".review-chip.high").inner_text() if page.locator(".review-chip.high").count() else ""})
        checks.append({"name": "复核页含不可直接开料", "ok": "不可直接开料" in page.locator(".review-verdict").inner_text(),
                       "detail": page.locator(".review-verdict").inner_text()[:200]})
        checks.append({"name": "复核页含 P5-01", "ok": "P5-01" in page.locator("body").inner_text(), "detail": "P5-01"})
        checks.append({"name": "复核页有可编辑正文", "ok": page.locator('textarea[name="memo_body"]').count() == 1,
                       "detail": "textarea[name=memo_body]"})
        shot = shots / "cut-list-v0.1.3-review-1280.png"
        _shot(page, shot, checks, "复核页 1280")
        screenshot_paths.append(str(shot))

        page.fill('input[name="memo_title"]', "交接版开料复核单")
        body = page.input_value('textarea[name="memo_body"]')
        page.fill('textarea[name="memo_body"]', body + "\n\n交接备注：P5-01 超板件换板后重排。")
        with page.expect_response(lambda r: r.url.endswith("/memo") and r.request.method == "POST") as info:
            page.get_by_role("button", name="保存复核单").click()
        checks.append({"name": "首次保存返回 303", "ok": info.value.status == 303, "detail": info.value.status})
        page.wait_for_load_state("networkidle")
        checks.append({"name": "保存后提示", "ok": "复核单已保存" in page.locator("body").inner_text(), "detail": page.url})
        checks.append({"name": "保存后标题保留", "ok": page.input_value('input[name="memo_title"]') == "交接版开料复核单",
                       "detail": page.input_value('input[name="memo_title"]')})
        shot = shots / "cut-list-v0.1.3-review-saved-1280.png"
        _shot(page, shot, checks, "保存后 1280")
        screenshot_paths.append(str(shot))

        old_revision = page.input_value('input[name="expected_revision"]')
        bump = context.request.post(
            f"{base}/app/reviews/{actual_review_id}/memo",
            form={"memo_title": "后台并发更新", "memo_body": "## 当前排布\n后台更新。", "expected_revision": old_revision},
            max_redirects=0,
        )
        checks.append({"name": "后台更新返回 303", "ok": bump.status == 303, "detail": bump.status})
        page.fill('input[name="memo_title"]', "旧页面这次编辑不能丢")
        with page.expect_response(lambda r: r.url.endswith("/memo") and r.request.method == "POST") as info:
            page.get_by_role("button", name="保存复核单").click()
        checks.append({"name": "旧页面保存返回 409", "ok": info.value.status == 409, "detail": info.value.status})
        page.wait_for_load_state("networkidle")
        checks.append({"name": "409 保留旧页面标题", "ok": page.input_value('input[name="memo_title"]') == "旧页面这次编辑不能丢",
                       "detail": page.input_value('input[name="memo_title"]')})
        checks.append({"name": "409 回填当前 revision", "ok": page.locator("text=revision 3").count() >= 1,
                       "detail": page.input_value('input[name="expected_revision"]')})
        shot = shots / "cut-list-v0.1.3-review-conflict-409-1280.png"
        _shot(page, shot, checks, "409 冲突 1280")
        screenshot_paths.append(str(shot))

        page.fill('input[name="memo_title"]', "冲突恢复后的复核单")
        page.fill('textarea[name="memo_body"]', "## 当前排布\n12 件已排，1 件未排。\n\n## 需要先处理\nP5-01 超板件换板后重排。")
        with page.expect_response(lambda r: r.url.endswith("/memo") and r.request.method == "POST") as info:
            page.get_by_role("button", name="保存复核单").click()
        checks.append({"name": "恢复后保存返回 303", "ok": info.value.status == 303, "detail": info.value.status})
        page.wait_for_load_state("networkidle")
        checks.append({"name": "恢复后标题保留", "ok": page.input_value('input[name="memo_title"]') == "冲突恢复后的复核单",
                       "detail": page.input_value('input[name="memo_title"]')})
        shot = shots / "cut-list-v0.1.3-review-recovered-1280.png"
        _shot(page, shot, checks, "恢复后 1280")
        screenshot_paths.append(str(shot))

        export_url = f"{base}/app/reviews/{actual_review_id}/export.md"
        markdown = page.request.get(export_url)
        text = markdown.text()
        MarkdownPath = Path(args.markdown)
        MarkdownPath.parent.mkdir(parents=True, exist_ok=True)
        MarkdownPath.write_text(text, encoding="utf-8")
        checks.append({"name": "Markdown 含正文", "ok": "## 当前排布" in text and "工具轨迹" in text,
                       "detail": hashlib.sha256(text.encode("utf-8")).hexdigest()})
        context.close()

        mobile = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=1)
        mpage = mobile.new_page()
        mpage.goto(review_url, wait_until="networkidle")
        checks.append({"name": "手机 390 可见高风险", "ok": mpage.locator(".review-chip.high").count() == 1, "detail": "high"})
        checks.append({"name": "手机 390 可见正文", "ok": mpage.locator('textarea[name="memo_body"]').count() == 1, "detail": "textarea"})
        shot = shots / "cut-list-v0.1.3-review-390.png"
        _shot(mpage, shot, checks, "复核页 390")
        screenshot_paths.append(str(shot))
        mobile.close()
        browser.close()

    evidence = {
        "version": "v0.1.3",
        "plan_id": args.plan_id,
        "review_id": actual_review_id,
        "screenshots": screenshot_paths,
        "checks": checks,
        "all_true": all(item["ok"] for item in checks),
    }
    path = Path(args.evidence)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"checks": len(checks), "all_true": evidence["all_true"], "evidence": str(path)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
