"""子进程任务运行器、实时事件解析与 SSE 广播。"""
from __future__ import annotations

import json
import os
import queue
import re
import signal
import subprocess
import threading
from datetime import datetime
from pathlib import Path

from app.accounts import account_paths
from app.config import ConfigError
from app.contacts import CACHE_NAME
from app.health import CACHE_NAME as HEALTH_CACHE

from ui.config_store import account_for, account_records

TARGET_RE = re.compile(r"处理好友:\s*(好友\d+)")
TARGET_FAIL_RE = re.compile(r"(?:好友处理失败|登录状态失效|打开聊天失败).*?(好友\d+)")
SUMMARY_RE = re.compile(r"执行结束:\s*成功\s*(\d+)，失败\s*(\d+)(?:，待核对\s*(\d+))?")
ERROR_RE = re.compile(r"^错误:\s*(.+)$")
EVENT_PREFIX = "@@DOUYIN_EVENT "


class Runner:
    def __init__(self, ctx) -> None:
        self.ctx = ctx
        self.process: subprocess.Popen | None = None
        self.action: str | None = None
        self.started: str | None = None
        self.account_id: str | None = None
        self.lock_path: Path = ctx.ARTIFACTS / "run.lock"
        self.buffer: list[str] = []
        self.subscribers: set[queue.Queue] = set()
        self.guard = threading.Lock()

    def snapshot(self, account_id: str | None = None) -> dict | None:
        if not self.process or self.process.poll() is not None:
            return None
        if account_id is not None and self.account_id not in {None, account_id}:
            return None
        return {"action": self.action, "startedAt": self.started, "accountId": self.account_id}

    def subscribe(self) -> queue.Queue:
        channel: queue.Queue = queue.Queue()
        self.subscribers.add(channel)
        return channel

    def unsubscribe(self, channel: queue.Queue) -> None:
        self.subscribers.discard(channel)

    def emit(self, event: dict) -> None:
        for channel in list(self.subscribers):
            channel.put(event)

    def active(self) -> bool:
        return bool(self.process and self.process.poll() is None)

    def start(
        self,
        action: str,
        account_id: str | None = None,
        extra_args: list[str] | None = None,
    ) -> tuple[bool, str]:
        ctx = self.ctx
        with self.guard:
            if self.active():
                return False, "上一条任务还没结束"
            if not Path(ctx.BACKEND_PREFIX[0]).exists():
                return False, "找不到自动化运行环境，请重新安装应用或检查项目虚拟环境"

            if action == "send-all":
                command = ctx.run_command("run", *(extra_args or []))
                run_account_id = None
            else:
                try:
                    account = account_for(ctx, account_id)
                    if not account.enabled and action not in {"login", "sync-friends", "health-check"}:
                        return False, f"账号 {account_id} 已停用"
                    account_id = account.id
                    paths = account_paths(account, ctx.DATA_ROOT)
                except ConfigError as exc:
                    return False, str(exc)
                legacy_mode = account_records(ctx) is None
                if action == "login":
                    command = ctx.run_command("login", *([] if legacy_mode else ["--account", account_id]))
                    (paths.artifacts_dir / CACHE_NAME).unlink(missing_ok=True)
                elif action in {"sync-friends", "health-check"}:
                    command = ctx.run_command(action, *([] if legacy_mode else ["--account", account_id]), *(extra_args or []))
                    if action == "sync-friends":
                        (paths.artifacts_dir / CACHE_NAME).unlink(missing_ok=True)
                    else:
                        (paths.artifacts_dir / HEALTH_CACHE).unlink(missing_ok=True)
                else:
                    run_args = [] if legacy_mode else ["--account", account_id]
                    if action == "dry-run":
                        run_args.append("--dry-run")
                    if action == "review-retry":
                        run_args.extend(extra_args or [])
                    command = ctx.run_command("run", *run_args)
                run_account_id = account_id

            environment = os.environ.copy()
            environment["PYTHONUNBUFFERED"] = "1"
            environment["DOUYIN_DATA_DIR"] = str(ctx.DATA_ROOT)
            environment["DOUYIN_PANEL_EVENTS"] = "1"
            self.buffer = []
            try:
                self.process = ctx.subprocess.Popen(
                    command,
                    cwd=str(ctx.DATA_ROOT),
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    bufsize=1,
                    env=environment,
                )
            except OSError as exc:
                return False, str(exc)

            self.action = action
            self.account_id = run_account_id
            self.lock_path = paths.artifacts_dir / "run.lock" if action != "send-all" else ctx.ARTIFACTS / "run.lock"
            self.started = datetime.now().astimezone().isoformat(timespec="seconds")
            self.emit({"type": "started", "action": action, "startedAt": self.started, "accountId": self.account_id})
            ctx.threading.Thread(target=self._pump, args=(self.process, action, self.account_id), daemon=True).start()
            return True, ""

    def stop(self) -> None:
        """SIGINT 让 run.py 走完 finally（关浏览器、释放 run.lock），8 秒后仍未退出则升级。"""
        process = self.process
        if not process or process.poll() is not None:
            return
        try:
            process.send_signal(signal.SIGINT)
        except (OSError, ValueError):
            if os.name == "nt":
                self.ctx.subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True)
                return
            raise
        self.ctx.threading.Thread(target=self._escalate, args=(process,), daemon=True).start()

    @staticmethod
    def _escalate(process: subprocess.Popen) -> None:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True)
            return
        final_signal = getattr(signal, "SIGKILL", signal.SIGTERM)
        for signal_number, wait in ((signal.SIGTERM, 8.0), (final_signal, 5.0)):
            try:
                process.wait(timeout=wait)
                return
            except subprocess.TimeoutExpired:
                try:
                    process.send_signal(signal_number)
                except OSError:
                    return

    def _pump(self, process: subprocess.Popen, action: str, account_id: str | None) -> None:
        ctx = self.ctx
        previous_alias: str | None = None
        failures: set[str] = set()
        summary = None
        account_summaries: list[dict] = []
        active_account = account_id
        last_account = account_id
        error = None
        seen_structured = False
        assert process.stdout is not None
        for raw in process.stdout:
            line = raw.rstrip("\n")
            if line.startswith(EVENT_PREFIX):
                try:
                    event = json.loads(line[len(EVENT_PREFIX):])
                except json.JSONDecodeError:
                    event = None
                if isinstance(event, dict):
                    seen_structured = True
                    kind = event.get("type")
                    if kind == "account" and account_id is None:
                        next_account = str(event.get("accountId") or "")
                        if next_account and next_account != last_account:
                            if previous_alias and previous_alias not in failures:
                                self.emit({"type": "stamp", "alias": previous_alias, "ok": True, "accountId": last_account})
                            previous_alias = None
                            failures.clear()
                            active_account = next_account
                            last_account = next_account
                            if action == "send-all":
                                try:
                                    self.lock_path = account_paths(account_for(ctx, active_account), ctx.DATA_ROOT).artifacts_dir / "run.lock"
                                except ConfigError:
                                    pass
                        continue
                    if kind == "target":
                        alias = str(event.get("alias") or "")
                        if alias:
                            previous_alias = alias
                            self.emit({"type": "target", "alias": alias, "accountId": active_account})
                        continue
                    if kind == "stamp":
                        alias = str(event.get("alias") or "")
                        ok = bool(event.get("ok"))
                        if alias:
                            if not ok:
                                failures.add(alias)
                            elif previous_alias == alias:
                                previous_alias = None
                            self.emit({"type": "stamp", "alias": alias, "ok": ok, "accountId": active_account})
                        continue
                    if kind == "summary":
                        summary = {
                            "ok": int(event.get("ok") or 0),
                            "failed": int(event.get("failed") or 0),
                            "unknown": int(event.get("unknown") or 0),
                        }
                        account_summaries.append({"accountId": active_account, **summary})
                        continue

            self.buffer.append(line)
            if account_id is None:
                tagged = re.search(r"\[([A-Za-z0-9_-]{1,32})\]", line)
                if tagged:
                    active_account = tagged.group(1)
                    if active_account != last_account:
                        if not seen_structured and previous_alias and previous_alias not in failures:
                            self.emit({"type": "stamp", "alias": previous_alias, "ok": True, "accountId": last_account})
                        previous_alias = None
                        failures.clear()
                        last_account = active_account
                    if action == "send-all":
                        try:
                            self.lock_path = account_paths(account_for(ctx, active_account), ctx.DATA_ROOT).artifacts_dir / "run.lock"
                        except ConfigError:
                            pass
            self.emit({"type": "line", "text": line, "accountId": active_account})

            bad = ERROR_RE.search(line)
            if bad and not error:
                error = bad.group(1)
            if seen_structured:
                continue

            match = TARGET_RE.search(line)
            if match:
                alias = match.group(1)
                if previous_alias and previous_alias not in failures:
                    self.emit({"type": "stamp", "alias": previous_alias, "ok": True, "accountId": active_account})
                previous_alias = alias
                self.emit({"type": "target", "alias": alias, "accountId": active_account})
                continue
            fail = TARGET_FAIL_RE.search(line)
            if fail:
                failures.add(fail.group(1))
                self.emit({"type": "stamp", "alias": fail.group(1), "ok": False, "accountId": active_account})
                continue
            found = SUMMARY_RE.search(line)
            if found:
                summary = {
                    "ok": int(found.group(1)),
                    "failed": int(found.group(2)),
                    "unknown": int(found.group(3) or 0),
                }
                account_summaries.append({"accountId": active_account, **summary})
                continue

        code = process.wait()
        _release_lock(process.pid, self.lock_path)
        if not seen_structured and previous_alias and previous_alias not in failures and code == 0:
            self.emit({"type": "stamp", "alias": previous_alias, "ok": True, "accountId": active_account})
        final_summary = summary
        if action == "send-all" and account_summaries:
            final_summary = {
                "ok": sum(item["ok"] for item in account_summaries),
                "failed": sum(item["failed"] for item in account_summaries),
                "unknown": sum(item.get("unknown", 0) for item in account_summaries),
            }
        self.emit(
            {
                "type": "done",
                "action": action,
                "code": code,
                "summary": final_summary,
                "error": error,
                "accountId": account_id,
                "accounts": account_summaries,
            }
        )
        self.process = None
        self.action = None
        self.started = None
        self.account_id = None
        self.emit({"type": "state", "state": ctx.build_state(account_id) if account_id else ctx.account_overview(), "accountId": account_id})


def _release_lock(pid: int, lock: Path) -> None:
    """只清理属于这个子进程的 run.lock：正常退出会自己删，被强杀时由这里兜底。"""
    try:
        owner = lock.read_text(encoding="utf-8").strip()
    except OSError:
        return
    if owner == str(pid):
        try:
            lock.unlink()
        except OSError:
            pass
