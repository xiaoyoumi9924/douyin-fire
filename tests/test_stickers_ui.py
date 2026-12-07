"""原生表情（stickers）API 与界面管理测试。"""
from __future__ import annotations

from urllib.parse import urlsplit

import pytest
from playwright.async_api import expect

from test_contacts_api import http_request, page, server
from ui_test_utils import fulfill_ui_asset


def test_stickers_api_crud_and_reference_guard(server, http_request):
    status, data = http_request("/api/stickers?accountId=main")
    assert status == 200 and isinstance(data["stickers"], dict)

    # 新增原生表情
    status, state = http_request(
        "/api/stickers",
        {
            "accountId": "main",
            "stickers": {
                "比心": {"category": "常用", "accessible_name": "比心", "fallback_index": 3},
                "开心": {"category": "常用", "accessible_name": "开心", "fallback_index": 5},
            },
        },
    )
    assert status == 200
    assert set(state["stickers"]) == {"比心", "开心"}
    assert state["stickers"]["比心"]["fallback_index"] == 3

    # 非法回退序号应被拒绝
    bad_status, _ = http_request(
        "/api/stickers",
        {"accountId": "main", "stickers": {"比心": {"fallback_index": -1}}},
    )
    assert bad_status == 400

    # 如果某表情正被消息引用，删除时应被拒绝以防配置损坏
    cfg = server.load_config()
    cfg["messages"] = [{"type": "douyin_sticker", "sticker": "比心"}]
    server.save_task_config(server.account_paths_for("main"), cfg)

    guard_status, guard_body = http_request(
        "/api/stickers",
        {"accountId": "main", "stickers": {"开心": {"category": "常用"}}},
    )
    assert guard_status == 400
    assert "比心" in guard_body["error"]


async def test_stickers_panel_add_and_delete_ui(page, server, http_request):
    errors = []
    page.on("pageerror", lambda err: errors.append(str(err)))

    async def route(r):
        parsed = urlsplit(r.request.url)
        if parsed.path == "/api/stream":
            return await r.fulfill(content_type="text/event-stream", body="\n")
        if parsed.path.startswith("/api/"):
            status, body = http_request(
                parsed.path + ("?" + parsed.query if parsed.query else ""),
                r.request.post_data_json if r.request.method == "POST" else None,
            )
            return await r.fulfill(status=status, json=body)
        return await fulfill_ui_asset(r, server.ROOT)

    await page.set_viewport_size({"width": 1440, "height": 900})
    await page.add_init_script("sessionStorage.setItem('douyin-fire:login-welcome-dismissed','1')")
    await page.route("http://stickers.test/**", route)
    await page.goto("http://stickers.test/#/accounts/main/messages")

    await page.locator("#stickersPanel summary").click()
    await page.locator("#stickerName").fill("比心")
    await page.locator("#stickerCategory").fill("常用")
    await page.locator("#stickerAccessible").fill("比心")
    await page.locator("#stickerIndex").fill("3")
    await page.locator("#addStickerBtn").click()

    await expect(page.locator("#stickerCount")).to_have_text("1 个")
    await expect(page.locator("#stickerList")).to_contain_text("比心")

    await page.locator("#stickerList button[data-delete-sticker='比心']").click()
    await expect(page.locator("#stickerCount")).to_have_text("0 个")
    assert not errors
