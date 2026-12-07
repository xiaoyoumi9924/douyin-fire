"""一键脱敏诊断包测试：验证隐私红线（零 Cookie/密钥/好友真实姓名）与导出接口。"""
from __future__ import annotations

import json
from urllib.parse import urlsplit

import pytest
from playwright.async_api import expect

from app import alerts
from app.main import _append_run_history
from test_contacts_api import http_request, page, server
from ui_test_utils import fulfill_ui_asset


def test_diagnostics_api_redacts_secrets_and_real_friend_names(server, http_request):
    # 写入包含真实好友姓名、稳定会话 ID、Cookie、Webhook 密钥、日志敏感字段的模拟数据
    cfg = server.load_config()
    cfg["friends"] = ["绝密好友张三", "绝密好友李四"]
    cfg["friend_identities"] = {"绝密好友张三": "conv-secret-id-888"}
    server.save_task_config(server.account_paths_for("main"), cfg)

    (server.DATA_ROOT / "storage-state.json").write_text(
        json.dumps({"cookies": [{"name": "sessionid", "value": "TOP_SECRET_COOKIE_999"}]}),
        encoding="utf-8",
    )
    alerts.save_settings(
        server.ARTIFACTS,
        {
            "enabled": True,
            "channel": "webhook",
            "events": list(alerts.KINDS),
            "delayMinutes": 60,
            "url": "https://hooks.example.com/notify?token=WEBHOOK_SECRET_TOKEN_777",
            "secret": "SIGNING_SECRET_666",
        },
    )
    _append_run_history(
        server.ARTIFACTS,
        {
            "task_id": "daily-fire",
            "finished_at": "2026-11-15T07:05:00+08:00",
            "dry_run": False,
            "results": [
                {"target": "绝密好友张三", "status": "failed", "sent": 0, "error": "打开 绝密好友张三 失败"},
                {"target": "绝密好友李四", "status": "success", "sent": 1},
            ],
        },
    )
    (server.ARTIFACTS / "run.log").write_text(
        "INFO 发送给 绝密好友张三 失败\n"
        "WARN cookie=TOP_SECRET_COOKIE_999 url=https://oapi.dingtalk.com/robot/send?access_token=DING_SECRET_555\n",
        encoding="utf-8",
    )

    assert http_request("/api/diagnostics")[0] == 400
    assert http_request("/api/diagnostics?accountId=missing")[0] == 400

    status, bundle = http_request("/api/diagnostics?accountId=main")
    assert status == 200
    assert bundle["schemaVersion"] == 1
    assert bundle["account"]["friendCount"] == 2
    assert bundle["account"]["boundFriendCount"] == 1
    assert bundle["credential"]["present"] is True
    assert bundle["notifications"]["urlConfigured"] is True
    assert bundle["notifications"]["secretConfigured"] is True
    assert bundle["holidayCalendar"]["validUntil"] == "2030-12-31"
    assert bundle["selectors"]["CONVERSATION_ITEMS"] >= 1
    assert len(bundle["recentRuns"]) == 1
    assert bundle["recentRuns"][0]["results"][0]["target"] == "好友01"
    assert "好友01" in bundle["recentRuns"][0]["results"][0]["error"]

    dumped = json.dumps(bundle, ensure_ascii=False)
    for forbidden in (
        "绝密好友张三",
        "绝密好友李四",
        "conv-secret-id-888",
        "TOP_SECRET_COOKIE_999",
        "WEBHOOK_SECRET_TOKEN_777",
        "SIGNING_SECRET_666",
        "DING_SECRET_555",
        "hooks.example.com",
    ):
        assert forbidden not in dumped, f"诊断包意外泄露敏感信息: {forbidden}"


async def test_system_page_export_diagnostics_button(page, server, http_request):
    requested = []
    errors = []
    page.on("pageerror", lambda err: errors.append(str(err)))

    async def route(r):
        parsed = urlsplit(r.request.url)
        if parsed.path == "/api/stream":
            return await r.fulfill(content_type="text/event-stream", body="\n")
        if parsed.path.startswith("/api/"):
            if parsed.path == "/api/diagnostics":
                requested.append(parsed.query)
            status, body = http_request(
                parsed.path + ("?" + parsed.query if parsed.query else ""),
                r.request.post_data_json if r.request.method == "POST" else None,
            )
            return await r.fulfill(status=status, json=body)
        return await fulfill_ui_asset(r, server.ROOT)

    await page.set_viewport_size({"width": 1552, "height": 1013})
    await page.add_init_script("sessionStorage.setItem('douyin-fire:login-welcome-dismissed','1')")
    await page.route("http://diag.test/**", route)
    await page.goto("http://diag.test/#/accounts/main/system")
    await expect(page.locator("#exportDiagnosticsBtn")).to_be_visible()
    await page.locator("#exportDiagnosticsBtn").click()
    await expect(page.locator("#flash")).to_contain_text("已导出脱敏诊断文件")
    assert requested == ["accountId=main"]
    assert not errors
