#!/usr/bin/env python3
"""抖音自动续火花 · 本地控制面板。

开发模式可运行 `.venv/bin/python ui/server.py` 并访问 127.0.0.1:8765；桌面版
由 Electron 启动同一个面板，服务只绑定 127.0.0.1 的临时端口。项目开发时
数据默认保存在项目根目录，安装版通过 DOUYIN_DATA_DIR 使用系统用户数据目录。
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Development keeps using the checkout as before. Packaged builds set this to
# the platform's per-user application-data directory so credentials and task
# data never live inside the read-only app bundle.
DATA_ROOT = Path(os.environ.get("DOUYIN_DATA_DIR", ROOT)).expanduser().resolve()
DATA_ROOT.mkdir(parents=True, exist_ok=True)
os.environ.setdefault("DOUYIN_DATA_DIR", str(DATA_ROOT))
os.environ.setdefault("DOUYIN_ENV_FILE", str(DATA_ROOT / ".env"))

from app import alerts
from app.accounts import Account, AccountPaths, account_paths
from app.review import review_state
from ui import config_store as _config_store
from ui import history_view as _history_view
from ui import routes as _routes
from ui import runner as _runner
from ui import schedule as _schedule

PYTHON = Path(sys.executable) if getattr(sys, "frozen", False) else ROOT / ".venv" / "bin" / "python"
PACKAGED = bool(getattr(sys, "frozen", False))
DESKTOP_MODE = PACKAGED or os.getenv("DOUYIN_DESKTOP_MODE") == "1"
BACKEND_PREFIX = [str(PYTHON)] if PACKAGED else ([sys.executable, str(ROOT / "desktop_backend.py")] if DESKTOP_MODE else [str(PYTHON)])
REGISTRY = DATA_ROOT / "config" / "accounts.json"
CONFIG = DATA_ROOT / "config.json"
ARTIFACTS = DATA_ROOT / "artifacts"
RESULT = ARTIFACTS / "result.json"
RUN_HISTORY = ARTIFACTS / "run-history.jsonl"
STATE_FILE = DATA_ROOT / "storage-state.json"
PLIST = Path.home() / "Library/LaunchAgents" / "com.meiyh.douyin-auto-fire.plist"
SCHEDULE_FILE = DATA_ROOT / ".schedule.json"
LABEL = "com.meiyh.douyin-auto-fire"
PORT = int(os.getenv("UI_PORT", "8765"))
HOST = "127.0.0.1"
MAX_POST_BODY_BYTES = 12 * 1024 * 1024
MAX_IMAGE_BYTES = 8 * 1024 * 1024
IMAGE_SUFFIXES = _config_store.IMAGE_SUFFIXES

TARGET_RE = _runner.TARGET_RE
TARGET_FAIL_RE = _runner.TARGET_FAIL_RE
SUMMARY_RE = _runner.SUMMARY_RE
ERROR_RE = _runner.ERROR_RE

_CTX = sys.modules[__name__]

# ---------------------------------------------------------------- 兼容门面导出

read_json = _config_store.read_json
write_json = _config_store.write_json
_write_private = _config_store._write_private
_message_state = _config_store._message_state
image_suffix_from_bytes = _config_store.image_suffix_from_bytes
normalize_imported_cookie_state = _config_store.normalize_imported_cookie_state
review_context = _config_store.review_context
next_run_text = _schedule.next_run_text
log_duration_for = _history_view.log_duration_for
_release_lock = _runner._release_lock


def load_config(path: Path | None = None) -> dict:
    return _config_store.load_config(_CTX, path)


def message_state(config: dict) -> dict:
    return _config_store.message_state(_CTX, config)


def default_message_state(config: dict) -> dict:
    return _config_store.default_message_state(_CTX, config)


def account_records() -> list[Account] | None:
    return _config_store.account_records(_CTX)


def account_for(account_id: str | None, *, allow_legacy: bool = True) -> Account:
    return _config_store.account_for(_CTX, account_id, allow_legacy=allow_legacy)


def account_paths_for(account_id: str | None) -> AccountPaths:
    return _config_store.account_paths_for(_CTX, account_id)


def dispatch_message_state(task, target, history, run_date):
    return _config_store.dispatch_message_state(_CTX, task, target, history, run_date)


def public_rule(config, name, task=None):
    return _config_store.public_rule(_CTX, config, name, task)


def save_task_config(paths, config):
    return _config_store.save_task_config(_CTX, paths, config)


def configured_messages(body, account_id=None):
    return _config_store.configured_messages(_CTX, body, account_id)


def write_registry(records: list[dict]) -> None:
    return _config_store.write_registry(_CTX, records)


def ensure_registry_for_add() -> list[Account]:
    return _config_store.ensure_registry_for_add(_CTX)


def plist_schedule() -> dict:
    return _schedule.plist_schedule(_CTX)


def run_command(mode: str, *args: str) -> list[str]:
    return _schedule.run_command(_CTX, mode, *args)


def scheduled_run_command(hour: int, minute: int) -> list[str]:
    return _schedule.scheduled_run_command(_CTX, hour, minute)


def plist_body(hour: int, minute: int) -> str:
    return _schedule.plist_body(_CTX, hour, minute)


def launchd(command: list[str]) -> tuple[int, str]:
    return _schedule.launchd(_CTX, command)


def current_schedule() -> dict:
    return _schedule.current_schedule(_CTX)


def _save_schedule(hour: int, minute: int) -> None:
    return _schedule._save_schedule(_CTX, hour, minute)


def _apply_windows_schedule(hour: int, minute: int) -> None:
    return _schedule._apply_windows_schedule(_CTX, hour, minute)


def _apply_linux_schedule(hour: int, minute: int) -> None:
    return _schedule._apply_linux_schedule(_CTX, hour, minute)


def apply_schedule(hour: int, minute: int) -> None:
    return _schedule.apply_schedule(_CTX, hour, minute)


def schedule_command_matches(hour: int, minute: int) -> bool:
    return _schedule.schedule_command_matches(_CTX, hour, minute)


def app_location_unstable() -> bool:
    return _schedule.app_location_unstable(_CTX)


def repair_schedule_once() -> None:
    return _schedule.repair_schedule_once(_CTX)


def scheduler_health():
    return _schedule.scheduler_health(_CTX)


def clean_stale_run_lock() -> None:
    return _history_view.clean_stale_run_lock(_CTX)


def last_run(paths: AccountPaths | None = None) -> dict | None:
    return _history_view.last_run(_CTX, paths)


def log_run_timings(paths: AccountPaths | None) -> list:
    return _history_view.log_run_timings(_CTX, paths)


def metrics_timing(paths: AccountPaths | None, finished_at: str) -> tuple[str | None, float | None]:
    return _history_view.metrics_timing(_CTX, paths, finished_at)


def run_history(limit: int | None = 20, paths: AccountPaths | None = None) -> list[dict]:
    return _history_view.run_history(_CTX, limit, paths)


def query_history(
    account_id: str | None,
    mode: str = "all",
    status: str = "all",
    start: str = "",
    end: str = "",
    page: int = 1,
    exporting: bool = False,
) -> dict:
    return _history_view.query_history(_CTX, account_id, mode, status, start, end, page, exporting)


def stamp_targets(run: dict | None, friends: list[str] | None = None) -> list[int]:
    return _history_view.stamp_targets(_CTX, run, friends)


def credential_state(path: Path | None = None, env_path: Path | None = None, artifacts_dir: Path | None = None) -> dict:
    return _history_view.credential_state(_CTX, path, env_path, artifacts_dir)


def build_state(account_id: str | None = None) -> dict:
    return _history_view.build_state(_CTX, account_id)


def account_overview() -> dict:
    return _history_view.account_overview(_CTX)


Runner = _runner.Runner
RUNNER = Runner(_CTX)
Handler = _routes.make_handler(_CTX)


def notification_worker(stop) -> None:
    # The local web service runs independently of browser tabs. Opt-in only.
    while not stop.wait(60):
        try:
            accounts = account_records()
            if accounts is None:
                accounts = [Account("main", True, Path(".env"), "主账号")]
            for account in accounts:
                if not account.enabled:
                    continue
                try:
                    paths = account_paths(account, DATA_ROOT)
                    if not alerts.settings(paths.artifacts_dir)["enabled"]:
                        continue
                    alerts.poll(paths.artifacts_dir, build_state(account.id))
                except Exception:
                    # One account or unavailable channel must not stop the worker.
                    continue
        except Exception:
            continue


def main() -> int:
    global PORT
    # 把 SIGINT 恢复成 Python 的默认处理：脚本里用 `&` 起的进程会继承 SIG_IGN，
    # 那样「停下」发出的 SIGINT 会被子进程忽略（子进程执行 exec 后只在 SIG_DFL 时才重置）。
    try:
        signal.signal(signal.SIGINT, signal.default_int_handler)
    except (ValueError, OSError):
        pass
    if not CONFIG.exists() and not REGISTRY.exists() and DESKTOP_MODE:
        _write_private(DATA_ROOT / ".env", "TASK_CONFIG=config.json\nDOUYIN_STORAGE_STATE=storage-state.json\nARTIFACTS_DIR=artifacts\n")
        write_json(CONFIG, {"task_id": "daily-streak", "timezone": "Asia/Shanghai", "friends": [], "messages": []})
    bundled_stickers = ROOT / "config" / "stickers.json"
    if DESKTOP_MODE and not (DATA_ROOT / "stickers.json").exists() and bundled_stickers.is_file():
        shutil.copy2(bundled_stickers, DATA_ROOT / "stickers.json")
    if not CONFIG.exists() and not REGISTRY.exists():
        print(f"找不到 {CONFIG}，请在项目根目录运行", file=sys.stderr)
        return 2
    clean_stale_run_lock()
    repair_schedule_once()
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    PORT = server.server_port
    server.daemon_threads = True
    notification_stop = threading.Event()
    threading.Thread(target=notification_worker, args=(notification_stop,), daemon=True).start()
    print(f"抖音自动续火花 · 控制面板  http://{HOST}:{PORT}")
    print(f"LISTENING http://{HOST}:{PORT}", flush=True)
    print("按 Ctrl+C 停止")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")
    finally:
        notification_stop.set()
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
