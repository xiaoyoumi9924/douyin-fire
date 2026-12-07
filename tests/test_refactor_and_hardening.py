"""重构拆分、产物治理、日志轮转、结构化事件与安全加固测试。"""
from __future__ import annotations

import http.client
import io
import json
import logging
import logging.handlers
import os
import threading
import time
from datetime import datetime
from http.server import ThreadingHTTPServer
from types import SimpleNamespace
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from playwright.async_api import expect

from app.artifacts import emit_panel_event, prune_artifacts
from app.main import _append_run_history, _configure_logging
from app.models import TargetResult
from app.streaks import load_progress, record_success, remember_baselines
from test_contacts_api import page, server


def test_prune_artifacts_cleans_old_and_excess_but_preserves_data(tmp_path) -> None:
    screenshots = tmp_path / "screenshots"
    traces = tmp_path / "traces"
    screenshots.mkdir()
    traces.mkdir()

    # 创建需要永久保留的核心数据文件
    protected = {
        tmp_path / "run-history.jsonl": '{"task_id":"t","results":[]}\n',
        tmp_path / "history.json": "{}",
        tmp_path / "result.json": "{}",
    }
    for path, content in protected.items():
        path.write_text(content, encoding="utf-8")

    now = time.time()
    # 写入 5 张截图：1 张超龄(40天前)，其余 4 张按时间顺序，限制最多留 2 张
    for idx in range(5):
        img = screenshots / f"s{idx}.png"
        img.write_bytes(b"png")
        mtime = now - 40 * 86400 if idx == 0 else now - (5 - idx) * 60
        os.utime(img, (mtime, mtime))

    # 写入 4 个 trace：限制最多留 2 个
    for idx in range(4):
        tr = traces / f"t{idx}.zip"
        tr.write_bytes(b"zip")
        mtime = now - (4 - idx) * 60
        os.utime(tr, (mtime, mtime))

    removed = prune_artifacts(tmp_path, max_screenshots=2, max_traces=2, max_age_days=30)

    assert removed == 5
    assert sorted(p.name for p in screenshots.iterdir()) == ["s3.png", "s4.png"]
    assert sorted(p.name for p in traces.iterdir()) == ["t2.zip", "t3.zip"]
    for path, content in protected.items():
        assert path.read_text(encoding="utf-8") == content


def test_configure_logging_uses_rotating_file_handler(tmp_path) -> None:
    logger = logging.getLogger("douyin_sender")
    original_handlers = list(logger.handlers)
    try:
        _configure_logging(tmp_path, aliases={"张三": "好友01"}, reset=True)
        rotating = [h for h in logger.handlers if isinstance(h, logging.handlers.RotatingFileHandler)]
        assert len(rotating) == 1
        assert rotating[0].maxBytes == 5 * 1024 * 1024
        assert rotating[0].backupCount == 3
    finally:
        for h in list(logger.handlers):
            logger.removeHandler(h)
            if isinstance(h, logging.FileHandler):
                h.close()
        for h in original_handlers:
            logger.addHandler(h)


def test_emit_panel_event_respects_env(monkeypatch, capsys) -> None:
    monkeypatch.delenv("DOUYIN_PANEL_EVENTS", raising=False)
    emit_panel_event("target", alias="好友01")
    assert capsys.readouterr().out == ""

    monkeypatch.setenv("DOUYIN_PANEL_EVENTS", "1")
    emit_panel_event("target", alias="好友01")
    out = capsys.readouterr().out.strip()
    assert out.startswith("@@DOUYIN_EVENT ")
    assert json.loads(out.removeprefix("@@DOUYIN_EVENT ")) == {"type": "target", "alias": "好友01"}


def test_streaks_and_history_respect_custom_timezone(server, tmp_path) -> None:
    # UTC+14 与 Asia/Shanghai 在特定时刻跨天不同；直接传入 fixed now 验证时区参数生效
    zone = ZoneInfo("America/Los_Angeles")
    # 写 config.json 使用 America/Los_Angeles
    (server.DATA_ROOT / "config.json").write_text(
        json.dumps({"task_id": "daily-streak", "timezone": "America/Los_Angeles", "friends": ["好友A"], "messages": [{"type": "text", "value": "hi"}]}),
        encoding="utf-8",
    )
    # 2026-10-10T01:00:00+08:00 在 America/Los_Angeles (-07:00) 是 2026-10-09 10:00
    _append_run_history(
        server.ARTIFACTS,
        {
            "task_id": "daily-streak",
            "finished_at": "2026-10-10T01:00:00+08:00",
            "dry_run": False,
            "results": [{"target": "好友01", "status": "success", "sent": 1}],
        },
    )

    page_la = server.query_history("main", start="2026-10-09", end="2026-10-09")
    assert page_la["total"] == 1
    page_sh = server.query_history("main", start="2026-10-10", end="2026-10-10")
    assert page_sh["total"] == 0

    # 验证 streaks 使用传入时区而不报错
    art = tmp_path / "streak_art"
    art.mkdir()
    remember_baselines(art, {"syncedAt": "2026-10-09T12:00:00-07:00", "contacts": [{"name": "好友A", "selectable": True, "streakSource": "chat-list-dom-v1", "streakDays": 5}]}, timezone="America/Los_Angeles")
    record_success(art, [TargetResult(target="好友A", status="success", sent=1)], dry_run=False, timezone="America/Los_Angeles")
    progress = load_progress(art)
    assert progress["baselines"]["好友A"]["days"] == 5
    today_la = datetime.now(zone).date().isoformat()
    assert today_la in progress["successDays"]["好友A"]


def test_handler_host_origin_static_and_image_security(server) -> None:
    images_dir = server.DATA_ROOT / "images" / "main"
    images_dir.mkdir(parents=True)
    (images_dir / "note.txt").write_text("secret", encoding="utf-8")
    (images_dir / ".hidden.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    (images_dir / "ok.png").write_bytes(b"\x89PNG\r\n\x1a\n")

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    httpd.daemon_threads = True
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        port = httpd.server_address[1]

        def req(method: str, path: str, headers: dict[str, str] | None = None, body: bytes | None = None):
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
            conn.request(method, path, body=body, headers=headers or {})
            resp = conn.getresponse()
            data = resp.read()
            ctype = resp.getheader("Content-Type")
            conn.close()
            return resp.status, ctype, data

        # 1. Host 校验防 DNS Rebinding
        assert req("GET", "/api/state", {"Host": "evil.example"})[0] == 403
        assert req("GET", "/api/state", {"Host": "127.0.0.1.evil.com"})[0] == 403
        assert req("GET", "/api/state", {"Host": f"127.0.0.1:{port}"})[0] == 200
        assert req("GET", "/api/state", {"Host": f"localhost:{port}"})[0] == 200

        # 2. Origin 校验兼容动态端口并拦截外部站点
        assert req("POST", "/api/action/stop", {"Host": f"127.0.0.1:{port}", "Origin": "https://evil.example", "Content-Length": "2"}, b"{}")[0] == 403
        assert req("POST", "/api/action/stop", {"Host": f"127.0.0.1:{port}", "Origin": f"http://127.0.0.1:{port}", "Content-Length": "2"}, b"{}")[0] == 200

        # 3. 静态资源 MIME 类型与路径穿越防护
        st_css, ct_css, _ = req("GET", "/static/styles/base.css")
        assert st_css == 200 and ct_css.startswith("text/css")
        st_js, ct_js, _ = req("GET", "/static/js/app.js")
        assert st_js == 200 and ct_js.startswith("application/javascript")
        assert req("GET", "/static/../server.py")[0] == 404

        # 4. 图片访问限制：非图片扩展名、隐藏文件、越权账号均拒绝
        assert req("GET", "/api/images/images/main/note.txt")[0] == 404
        assert req("GET", "/api/images/images/main/.hidden.png")[0] == 404
        assert req("GET", "/api/images/images/main/ok.png")[0] == 200
        assert req("GET", "/api/images/images/main/ok.png?accountId=main")[0] == 200
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join()


def test_runner_pump_structured_events_and_fallback(server, monkeypatch) -> None:
    monkeypatch.setattr(server, "build_state", lambda *_: {"ok": True})
    monkeypatch.setattr(server, "account_overview", lambda: {"accounts": []})
    runner = server.Runner(server)
    channel = runner.subscribe()

    # 场景1：结构化事件（不入 buffer，不与中文日志重复 emit）
    lines_structured = [
        '@@DOUYIN_EVENT {"type": "target", "alias": "好友01"}\n',
        "2026-12-07 12:00:00 INFO 处理好友: 好友01\n",
        '@@DOUYIN_EVENT {"type": "stamp", "alias": "好友01", "ok": true}\n',
        '@@DOUYIN_EVENT {"type": "summary", "ok": 1, "failed": 0, "unknown": 0}\n',
        "2026-12-07 12:00:01 INFO 执行结束: 成功 1，失败 0，待核对 0\n",
    ]
    fake_proc = SimpleNamespace(pid=999999, stdout=io.StringIO("".join(lines_structured)), wait=lambda: 0)
    runner._pump(fake_proc, "send", "main")

    events = []
    while not channel.empty():
        events.append(channel.get_nowait())

    assert [e for e in events if e["type"] == "target"] == [{"type": "target", "alias": "好友01", "accountId": "main"}]
    assert [e for e in events if e["type"] == "stamp"] == [{"type": "stamp", "alias": "好友01", "ok": True, "accountId": "main"}]
    assert all(not line.startswith("@@DOUYIN_EVENT") for line in runner.buffer)
    done_event = next(e for e in events if e["type"] == "done")
    assert done_event["summary"] == {"ok": 1, "failed": 0, "unknown": 0}

    # 场景2：无结构化事件时自动回退中文日志正则
    runner.buffer.clear()
    lines_legacy = [
        "2026-12-07 12:00:00 INFO 处理好友: 好友01\n",
        "2026-12-07 12:00:01 INFO 执行结束: 成功 1，失败 0，待核对 0\n",
    ]
    fake_proc2 = SimpleNamespace(pid=999999, stdout=io.StringIO("".join(lines_legacy)), wait=lambda: 0)
    runner._pump(fake_proc2, "send", "main")
    events2 = []
    while not channel.empty():
        events2.append(channel.get_nowait())
    assert any(e == {"type": "target", "alias": "好友01", "accountId": "main"} for e in events2)
    assert any(e == {"type": "stamp", "alias": "好友01", "ok": True, "accountId": "main"} for e in events2)


async def test_real_http_server_six_workspaces_smoke(page, server) -> None:
    (server.DATA_ROOT / "config.json").write_text(
        json.dumps(
            {
                "task_id": "daily-streak",
                "timezone": "Asia/Shanghai",
                "friends": ["测试好友甲", "测试好友乙"],
                "messages": [{"type": "text", "value": "早安"}],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    httpd.daemon_threads = True
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()

    page_errors: list[str] = []
    console_errors: list[str] = []
    bad_responses: list[tuple[int, str]] = []
    loaded_static: set[str] = set()

    page.on("pageerror", lambda exc: page_errors.append(str(exc)))
    page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)

    def on_response(resp) -> None:
        path = urlsplit(resp.url).path
        if resp.status >= 400:
            bad_responses.append((resp.status, path))
        if path.startswith("/static/") and resp.status == 200:
            loaded_static.add(path)

    page.on("response", on_response)

    try:
        port = httpd.server_address[1]
        await page.add_init_script("sessionStorage.setItem('douyin-fire:login-welcome-dismissed', '1')")
        tabs = [
            ("home", "首页"),
            ("friends", "好友管理"),
            ("tasks", "自动任务"),
            ("messages", "消息管理"),
            ("system", "登录与记录"),
            ("accounts", "多账户管理"),
        ]
        for tab, title in tabs:
            await page.goto(f"http://127.0.0.1:{port}/#/accounts/main/{tab}")
            await expect(page.locator("#pageTitle")).to_have_text(title)
            await expect(page).to_have_title(f"{title} · 续火花")
            await expect(page.locator(f'[data-page-view="{tab}"]')).to_be_visible()

        await expect(page.locator("#accountsGrid .account-card")).to_have_count(1)
        assert page_errors == []
        assert console_errors == []
        assert bad_responses == []
        for expected_asset in (
            "/static/styles/base.css",
            "/static/styles/workspaces.css",
            "/static/styles/refinements.css",
            "/static/js/app.js",
            "/static/js/store.js",
            "/static/js/home.js",
            "/static/js/friends.js",
            "/static/js/review.js",
            "/static/js/messages.js",
            "/static/js/tasks.js",
            "/static/js/system.js",
            "/static/js/accounts.js",
        ):
            assert expected_asset in loaded_static
    finally:
        await page.close()
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)
