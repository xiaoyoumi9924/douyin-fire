import importlib
import plistlib
import subprocess

import pytest


@pytest.fixture
def server(tmp_path, monkeypatch):
    """在临时数据目录下加载一次 ui.server，避免污染真实配置。"""
    monkeypatch.setenv("DOUYIN_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("DOUYIN_DESKTOP_MODE", raising=False)
    monkeypatch.delenv("DOUYIN_SCHEDULE_LAUNCHER", raising=False)

    import ui.server

    return importlib.reload(ui.server)


def test_scheduled_command_carries_catch_up_flags(server) -> None:
    command = server.scheduled_run_command(7, 5)

    assert command[-3:] == ["--catch-up", "--not-before", "07:05"]


def test_plist_runs_on_schedule_and_every_thirty_minutes(server) -> None:
    body = server.plist_body(7, 5)

    assert "<key>StartCalendarInterval</key>" in body
    assert "<key>Hour</key><integer>7</integer>" in body
    assert "<key>Minute</key><integer>5</integer>" in body
    assert "<key>StartInterval</key>\n  <integer>1800</integer>" in body
    # 保存/修复计划任务不应立刻触发一次补跑。
    assert "RunAtLoad" not in body
    assert "<key>DOUYIN_SCHEDULE_SAVED_AT</key>" in body
    assert "<string>--catch-up</string>" in body
    assert "<string>--not-before</string>" in body
    assert "<string>07:05</string>" in body


def test_plist_keeps_the_env_from_the_configured_data_dir(server, tmp_path) -> None:
    body = server.plist_body(8, 0)

    assert f"<string>{tmp_path}</string>" in body
    assert "DOUYIN_DATA_DIR" in body


@pytest.mark.parametrize("hour,minute", [(8, 5), (8, 0), (8, 30), (23, 59)])
def test_linux_schedule_runs_on_time_and_keeps_catch_up(server, monkeypatch, hour, minute) -> None:
    installed = []
    unrelated = "15 3 * * * /usr/bin/backup"
    old_task = "*/30 * * * * old-command # douyin-fire-local-schedule"

    def fake_run(command, **kwargs):
        if command == ["/usr/bin/crontab", "-l"]:
            return subprocess.CompletedProcess(command, 0, stdout=f"{unrelated}\n{old_task}\n")
        assert command == ["/usr/bin/crontab", "-"]
        installed.append(kwargs["input"])
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(server.shutil, "which", lambda name: "/usr/bin/crontab")
    monkeypatch.setattr(server.subprocess, "run", fake_run)
    monkeypatch.setattr(server, "scheduled_run_command", lambda h, m: ["/app/run", "--catch-up", "--not-before", f"{h:02d}:{m:02d}"])

    server._apply_linux_schedule(hour, minute)

    lines = installed[0].splitlines()
    assert unrelated in lines
    assert "old-command" not in installed[0]
    tasks = [line for line in lines if "# douyin-fire-local-schedule" in line]
    assert any(line.startswith("*/30 * * * * ") for line in tasks)
    for line in tasks:
        assert f"--catch-up --not-before {hour:02d}:{minute:02d}" in line

    # Exactly one launch at the chosen minute, including :00/:30 overlaps.
    matching = [line for line in tasks if line.startswith(f"{minute} {hour} * * * ")
                or (minute in (0, 30) and line.startswith("*/30 * * * * "))]
    assert len(matching) == 1
    assert len(tasks) == (1 if minute in (0, 30) else 2)


def _prepare_repair(server, tmp_path, monkeypatch, schedule_data_dir, calls) -> None:
    plist = tmp_path / "schedule.plist"
    plist.write_bytes(
        plistlib.dumps({"EnvironmentVariables": {"DOUYIN_DATA_DIR": schedule_data_dir}})
    )
    monkeypatch.setattr(server, "PACKAGED", True)
    monkeypatch.setattr(server.sys, "platform", "darwin")
    monkeypatch.setattr(server, "PLIST", plist)
    monkeypatch.setattr(server, "DATA_ROOT", tmp_path / "data")
    monkeypatch.setattr(server, "ARTIFACTS", tmp_path / "artifacts")
    monkeypatch.setattr(server, "current_schedule", lambda: {"present": True, "hour": 7, "minute": 0})
    monkeypatch.setattr(server, "schedule_command_matches", lambda hour, minute: False)
    monkeypatch.setattr(server, "apply_schedule", lambda hour, minute: calls.append((hour, minute)))


def test_repair_schedule_keeps_another_installs_task(server, tmp_path, monkeypatch) -> None:
    """另一套安装（不同数据目录）的定时任务不能被顺手改写。"""
    calls = []
    _prepare_repair(server, tmp_path, monkeypatch, str(tmp_path / "other-data"), calls)

    server.repair_schedule_once()

    assert calls == []


def test_repair_schedule_repoints_its_own_task(server, tmp_path, monkeypatch) -> None:
    calls = []
    _prepare_repair(server, tmp_path, monkeypatch, str(tmp_path / "data"), calls)

    server.repair_schedule_once()

    assert calls == [(7, 0)]


def test_windows_schedule_escapes_single_quotes_in_data_dir(server, tmp_path, monkeypatch) -> None:
    data_dir = tmp_path / "O'Brien"
    data_dir.mkdir()
    monkeypatch.setattr(server, "DATA_ROOT", data_dir)
    monkeypatch.setattr(server, "scheduled_run_command", lambda h, m: ["C:\\app\\run.exe", "--catch-up", "--not-before", f"{h:02d}:{m:02d}"])

    captured = []

    def fake_run(command, **kwargs):
        captured.append(command)
        return subprocess.CompletedProcess(command, 0, stdout="")

    monkeypatch.setattr(server.subprocess, "run", fake_run)

    server._apply_windows_schedule(8, 30)

    assert len(captured) == 1
    ps_script = captured[0][-1]
    assert f"-Execute '{str(data_dir / 'run-scheduled.cmd').replace(chr(39), chr(39) * 2)}'" in ps_script


def test_account_runner_reads_per_account_not_before(tmp_path) -> None:
    import json
    from app.account_runner import _account_schedule_not_before

    cfg = tmp_path / "config.json"
    cfg.write_text(json.dumps({"friends": ["甲"], "schedule": {"hour": 9, "minute": 5}}), encoding="utf-8")
    assert _account_schedule_not_before(cfg) == "09:05"

    cfg.write_text(json.dumps({"friends": ["甲"]}), encoding="utf-8")
    assert _account_schedule_not_before(cfg) is None


def test_per_account_schedule_persists_independently_and_picks_earliest_system_time(monkeypatch) -> None:
    from test_contacts_api import server as isolated_server
    import json
    from http.client import HTTPConnection
    from http.server import ThreadingHTTPServer
    import threading
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw)
        monkeypatch.setenv("DOUYIN_DATA_DIR", str(root))
        import ui.server as srv_mod
        srv = importlib.reload(srv_mod)
        srv.write_json(srv.CONFIG, {"friends": ["甲"], "messages": [{"type": "text", "value": "早"}]})
        applied = []
        monkeypatch.setattr(srv, "apply_schedule", lambda h, m: applied.append((h, m)))
        monkeypatch.setattr(srv, "current_schedule", lambda: {"present": bool(applied), "hour": applied[-1][0] if applied else 8, "minute": applied[-1][1] if applied else 0, "savedAt": None})

        httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.Handler)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            def req(path, payload=None):
                conn = HTTPConnection("127.0.0.1", httpd.server_address[1], timeout=10)
                if payload is None:
                    conn.request("GET", path)
                else:
                    body = json.dumps(payload).encode("utf-8")
                    conn.request("POST", path, body=body, headers={"Content-Type": "application/json"})
                resp = conn.getresponse()
                data = json.loads(resp.read().decode("utf-8"))
                conn.close()
                return resp.status, data

            assert req("/api/accounts", {"name": "second"})[0] == 200
            status, main_state = req("/api/schedule", {"accountId": "main", "hour": 9, "minute": 30})
            assert status == 200
            assert main_state["schedule"]["hour"] == 9 and main_state["schedule"]["minute"] == 30
            assert main_state["schedule"]["scope"] == "account"
            assert applied[-1] == (9, 30)

            status, second_state = req("/api/schedule", {"accountId": "second", "hour": 7, "minute": 15})
            assert status == 200
            assert second_state["schedule"]["hour"] == 7 and second_state["schedule"]["minute"] == 15
            # 系统级任务取两账户中最早的 07:15
            assert applied[-1] == (7, 15)

            # 主账号仍然保留自己独立的 09:30
            _, main_after = req("/api/state?accountId=main")
            assert main_after["schedule"]["hour"] == 9 and main_after["schedule"]["minute"] == 30
        finally:
            httpd.shutdown()
            httpd.server_close()
