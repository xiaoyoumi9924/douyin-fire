"""运行状态汇总、凭证健康检查、历史查询与面板状态构建。"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import dotenv_values

from app.accounts import Account, AccountPaths, account_paths
from app.config import ConfigError, load_task
from app.contacts import CACHE_NAME
from app.groups import groups_for
from app.health import CACHE_NAME as HEALTH_CACHE, credential_revision
from app.history import History, message_id
from app.models import Settings
from app.rules import identities_for
from app.streaks import snapshot as streak_snapshot, view_progress

from ui.config_store import (
    account_for,
    account_paths_for,
    account_records,
    default_message_state,
    dispatch_message_state,
    load_config,
    public_rule,
    read_json,
    review_context,
)

_LOG_TIMING_CACHE: dict[str, tuple[float, list[tuple[datetime, float]]]] = {}


def _resolve_zone(timezone_name: str | None) -> ZoneInfo:
    if isinstance(timezone_name, str) and timezone_name.strip():
        try:
            return ZoneInfo(timezone_name.strip())
        except ZoneInfoNotFoundError:
            pass
    return ZoneInfo("Asia/Shanghai")


def clean_stale_run_lock(ctx) -> None:
    """定时任务崩溃后可能留下 run.lock；进程已不在时清掉，避免手动发送一直被挡住。"""
    lock = ctx.ARTIFACTS / "run.lock"
    try:
        pid = int(lock.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return
    if pid <= 0:
        return
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        try:
            lock.unlink()
        except OSError:
            pass
    except OSError:
        pass


def last_run(ctx, paths: AccountPaths | None = None) -> dict | None:
    result_path = paths.artifacts_dir / "result.json" if paths else ctx.RESULT
    payload = read_json(result_path)
    if not isinstance(payload, dict):
        return None
    results = payload.get("results") or []
    ok = [item for item in results if isinstance(item, dict) and item.get("status") == "success"]
    failed = [item for item in results if isinstance(item, dict) and item.get("status") == "failed"]
    unknown = [item for item in results if isinstance(item, dict) and item.get("status") == "unknown"]
    finished = payload.get("finished_at") or ""
    ok_aliases = [str(item.get("target") or "") for item in ok if isinstance(item, dict)]
    return {
        "finishedAt": finished,
        "dryRun": bool(payload.get("dry_run")),
        **({"messageScoped": True} if payload.get("message_scoped") else {}),
        "ok": len(ok),
        "failed": len(failed),
        "unknown": len(unknown),
        "sent": sum(int(item.get("sent") or 0) for item in ok if isinstance(item, dict)),
        "date": finished[:10],
        "okAliases": ok_aliases,
    }


def log_run_timings(ctx, paths: AccountPaths | None) -> list[tuple[datetime, float]]:
    """从 run.log 里提取「开始时间 + 结束时间」，用来给旧记录补上用时列。"""
    log_path = paths.artifacts_dir / "run.log" if paths else ctx.ARTIFACTS / "run.log"
    try:
        stat = log_path.stat()
    except OSError:
        return []
    key = str(log_path)
    cached = _LOG_TIMING_CACHE.get(key)
    if cached and cached[0] == stat.st_mtime:
        return cached[1]
    timings: list[tuple[datetime, float]] = []
    started: datetime | None = None
    duration: float | None = None

    def flush() -> None:
        nonlocal started, duration
        if started is not None and duration is not None:
            timings.append((started, duration))
        started = None
        duration = None

    try:
        lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        lines = []
    for line in lines:
        match = re.search(r"开始时间: (\S+)", line)
        if match:
            flush()
            try:
                started = datetime.fromisoformat(match.group(1))
            except ValueError:
                started = None
            continue
        end_match = re.match(r"(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2},\d{3})\s+INFO\s+执行结束", line)
        if end_match and started is not None and duration is None:
            try:
                ended = datetime.strptime(end_match.group(1), "%Y-%m-%d %H:%M:%S,%f")
                duration = max(0.0, ended.timestamp() - started.timestamp())
            except ValueError:
                duration = None
            continue
        match = re.search(r"执行时间: ([\d.]+)秒", line)
        if match and started is not None and duration is None:
            try:
                duration = float(match.group(1))
            except ValueError:
                duration = None
    flush()
    _LOG_TIMING_CACHE[key] = (stat.st_mtime, timings)
    return timings


def log_duration_for(finished_at: str, timings: list[tuple[datetime, float]]) -> float | None:
    try:
        finished = datetime.fromisoformat(finished_at)
    except ValueError:
        return None
    best: tuple[float, float] | None = None
    for started, duration in timings:
        try:
            expected = started.timestamp() + duration
        except (OSError, OverflowError, ValueError):
            continue
        delta = abs(finished.timestamp() - expected)
        if delta <= 5 and (best is None or delta < best[0]):
            best = (delta, duration)
    return best[1] if best else None


def metrics_timing(ctx, paths: AccountPaths | None, finished_at: str) -> tuple[str | None, float | None]:
    """最近一次运行的耗时只保存在 metrics.json，匹配完成时间后回填给历史行。"""
    metrics_path = paths.artifacts_dir / "metrics.json" if paths else ctx.ARTIFACTS / "metrics.json"
    payload = read_json(metrics_path)
    if not isinstance(payload, dict):
        return None, None
    try:
        finished = datetime.fromisoformat(str(finished_at))
        metrics_finished = datetime.fromisoformat(str(payload.get("finished_at") or ""))
    except ValueError:
        return None, None
    try:
        if abs((finished - metrics_finished).total_seconds()) > 5:
            return None, None
    except TypeError:
        return None, None
    duration = payload.get("total_duration_seconds")
    if isinstance(duration, bool) or not isinstance(duration, (int, float)):
        duration = None
    started = payload.get("started_at")
    return (str(started) if isinstance(started, str) else None, float(duration) if duration is not None else None)


def run_history(ctx, limit: int | None = 20, paths: AccountPaths | None = None) -> list[dict]:
    records: list[dict] = []
    history_path = paths.artifacts_dir / "run-history.jsonl" if paths else ctx.RUN_HISTORY
    try:
        lines = history_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        lines = []

    for line in lines:
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(record, dict) and isinstance(record.get("results"), list):
            records.append(record)

    latest = read_json(paths.artifacts_dir / "result.json" if paths else ctx.RESULT)
    if isinstance(latest, dict) and isinstance(latest.get("results"), list):
        latest_time = latest.get("finished_at")
        if latest_time and all(item.get("finished_at") != latest_time for item in records):
            records.append(latest)

    output: list[dict] = []
    log_timings: list[tuple[datetime, float]] | None = None
    for record in reversed(records[-limit:] if limit is not None else records):
        results = [item for item in record["results"] if isinstance(item, dict)]
        finished_at = str(record.get("finished_at") or "")
        started_at = record.get("started_at")
        duration = record.get("duration_seconds")
        if not isinstance(duration, (int, float)) or isinstance(duration, bool):
            fallback_started, fallback_duration = metrics_timing(ctx, paths, finished_at)
            started_at = started_at or fallback_started
            duration = fallback_duration
        if duration is None and finished_at:
            if log_timings is None:
                log_timings = log_run_timings(ctx, paths)
            duration = log_duration_for(finished_at, log_timings)
        output.append({
            "taskId": str(record.get("task_id") or ""),
            "finishedAt": finished_at,
            "startedAt": str(started_at) if isinstance(started_at, str) else None,
            "durationSeconds": float(duration) if isinstance(duration, (int, float)) and not isinstance(duration, bool) else None,
            "dryRun": bool(record.get("dry_run")),
            **({"messageScoped": True} if record.get("message_scoped") else {}),
            "results": [{
                "target": str(item.get("target") or "未知好友"),
                "status": str(item.get("status") or "unknown"),
                "sent": int(item.get("sent") or 0),
                "error": str(item.get("error") or ""),
            } for item in results],
        })
    return output


def query_history(
    ctx,
    account_id: str | None,
    mode: str = "all",
    status: str = "all",
    start: str = "",
    end: str = "",
    page: int = 1,
    exporting: bool = False,
) -> dict:
    if not account_id:
        raise ValueError("缺少当前账号 ID")
    paths = account_paths_for(ctx, account_id)
    if mode not in {"all", "send", "dry"} or status not in {"all", "success", "failed", "unknown"} or page < 1:
        raise ValueError("历史筛选参数不正确")
    for value in (start, end):
        if value and (not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) or datetime.strptime(value, "%Y-%m-%d").strftime("%Y-%m-%d") != value):
            raise ValueError("请选择有效日期")
    if start and end and start > end:
        raise ValueError("开始日期不能晚于结束日期")

    config = load_config(ctx, paths.task_config)
    zone = _resolve_zone(config.get("timezone"))
    records = ctx.run_history(limit=None, paths=paths)
    records.sort(key=lambda row: row["finishedAt"], reverse=True)
    selected = []
    for row in records:
        try:
            finished = datetime.fromisoformat(row["finishedAt"])
            if finished.tzinfo is None:
                finished = finished.replace(tzinfo=zone)
            day = finished.astimezone(zone).date().isoformat()
        except ValueError:
            day = ""
        statuses = {item["status"] for item in row["results"]}
        if start and (not day or day < start) or end and (not day or day > end):
            continue
        if status != "all" and (status not in statuses or (status == "success" and statuses - {"success", "skipped", "duplicate"})):
            continue
        selected.append(row)
    counts = {"all": len(selected), "dry": sum(row["dryRun"] for row in selected), "send": sum(not row["dryRun"] for row in selected)}
    selected = [row for row in selected if mode == "all" or row["dryRun"] == (mode == "dry")]
    total = len(selected)
    pages = max(1, (total + 9) // 10)
    page = min(page, pages)
    return {
        "version": 1,
        "accountId": account_id,
        "total": total,
        "page": page,
        "pages": pages,
        "counts": counts,
        "items": selected if exporting else selected[(page - 1) * 10:page * 10],
    }


def stamp_targets(ctx, run: dict | None, friends: list[str] | None = None) -> list[int]:
    """今天成功投递的好友在 config 里的下标（只在「今天 + 真发」时成立）。

    按 result.json 里的「好友NN」别名逐个映射，而不是「前 N 个」：中间某位好友
    失败时，只有该位不盖戳，其余照常。
    """
    if not run or run.get("dryRun") or not run.get("date"):
        return []
    if run["date"] != datetime.now().strftime("%Y-%m-%d"):
        return []
    friends = friends if friends is not None else (load_config(ctx).get("friends") or [])
    indices: list[int] = []
    for alias in run.get("okAliases") or []:
        match = re.fullmatch(r"好友(\d+)", alias.strip())
        if not match:
            continue
        index = int(match.group(1)) - 1
        if 0 <= index < len(friends) and index not in indices:
            indices.append(index)
    return sorted(indices)


def credential_state(ctx, path: Path | None = None, env_path: Path | None = None, artifacts_dir: Path | None = None) -> dict:
    path = ctx.STATE_FILE if path is None else path
    artifacts_dir = ctx.ARTIFACTS if artifacts_dir is None else artifacts_dir
    env_path = env_path or ctx.DATA_ROOT / ".env"
    source = path if path and path.is_file() else None
    if source is None and env_path.is_file() and dotenv_values(env_path).get("DOUYIN_COOKIE"):
        source = env_path
    if source is None:
        return {"present": False, "updatedAt": None, "health": "missing"}
    stat = source.stat()
    result = {"present": True, "updatedAt": datetime.fromtimestamp(stat.st_mtime).astimezone().isoformat(timespec="seconds"), "health": "unchecked"}
    saved = read_json(artifacts_dir / HEALTH_CACHE, {})
    saved = saved if isinstance(saved, dict) else {}
    if saved.get("revision") == credential_revision(path, env_path or ctx.DATA_ROOT / ".env"):
        result.update({key: saved[key] for key in ("checkedAt", "detail") if key in saved})
        result["health"] = saved.get("status", "unchecked")
        try:
            if (datetime.now().astimezone() - datetime.fromisoformat(saved["checkedAt"])).total_seconds() > 86400:
                result.update(health="unchecked", detail="上次检查已超过一天，请重新检查登录")
        except (KeyError, TypeError, ValueError):
            result["health"] = "unchecked"
    return result


def _stickers_map(ctx, config: dict) -> dict[str, dict]:
    raw = config.get("stickers")
    if not isinstance(raw, dict) or not raw:
        legacy = read_json(ctx.DATA_ROOT / "stickers.json", {})
        raw = legacy if isinstance(legacy, dict) else {}
    result: dict[str, dict] = {}
    for name, item in raw.items():
        if not isinstance(name, str) or not name.strip() or not isinstance(item, dict):
            continue
        entry: dict[str, object] = {}
        if isinstance(item.get("category"), str) and item["category"].strip():
            entry["category"] = item["category"].strip()
        accessible = item.get("accessible_name", item.get("label"))
        if isinstance(accessible, str) and accessible.strip():
            entry["accessible_name"] = accessible.strip()
        if type(item.get("fallback_index")) is int and item["fallback_index"] >= 0:
            entry["fallback_index"] = item["fallback_index"]
        result[name.strip()] = entry
    return result


def build_state(ctx, account_id: str | None = None) -> dict:
    account = account_for(ctx, account_id) if account_id else None
    paths = account_paths(account, ctx.DATA_ROOT) if account else None
    task_path = paths.task_config if paths else ctx.CONFIG
    artifacts_dir = paths.artifacts_dir if paths else ctx.ARTIFACTS
    config = load_config(ctx, task_path)
    task = None
    try:
        task = load_task(Settings(
            task_config_path=task_path,
            storage_state=None,
            cookie=None,
            headless=False,
            browser_path=None,
            artifacts_dir=artifacts_dir,
            trace=False,
        ))
    except ConfigError:
        # The panel must remain usable while a new account has no friends or messages yet.
        empty_friend_list = config.get("friends") == [] and not config.get("targets")
        if (config.get("messages") or config.get("targets")) and not empty_friend_list:
            raise

    if task is None:
        raw_friends = config.get("friends") or []
        friends = [str(name) for name in raw_friends] if isinstance(raw_friends, list) else []
        friend_statuses = ["pending"] * len(friends)
        pending_targets = list(friends)
        unknown_targets = []
        all_targets_complete = False
    else:
        history = History(artifacts_dir / "history.json")
        run_date = history.run_date(task.timezone)
        history.merge_legacy_run_history(
            artifacts_dir / "run-history.jsonl",
            task.task_id,
            run_date,
            task.timezone,
            task.targets,
            config_path=task_path,
        )
        friends = [target.name for target in task.targets]
        friend_statuses = []
        pending_targets = []
        unknown_targets = []
        for target in task.targets:
            keys = [
                history.key(task.task_id, run_date, target.name, message_id(index, message))
                for index, message in enumerate(target.messages)
            ]
            delivery_status = history.target_status(keys)
            status = "paused" if not target.enabled else {"success": "sent", "failed": "failed", "unknown": "unknown", "pending": "pending"}[delivery_status]
            friend_statuses.append(status)
            if status in {"pending", "failed"}:
                pending_targets.append(target.name)
            elif status == "unknown":
                unknown_targets.append(target.name)
        all_targets_complete = any(target.enabled for target in task.targets) and not pending_targets and not unknown_targets
    schedule = ctx.current_schedule()
    schedule_matches = ctx.schedule_command_matches(int(schedule["hour"]), int(schedule["minute"])) if schedule.get("present") else False
    account_sched = config.get("schedule") if isinstance(config.get("schedule"), dict) else None
    if (
        account_sched
        and type(account_sched.get("hour")) is int
        and type(account_sched.get("minute")) is int
        and 0 <= account_sched["hour"] <= 23
        and 0 <= account_sched["minute"] <= 59
    ):
        eff_hour, eff_minute = account_sched["hour"], account_sched["minute"]
        eff_saved_at = account_sched.get("savedAt") or schedule.get("savedAt")
        schedule_scope = "account"
    else:
        eff_hour, eff_minute = int(schedule["hour"]), int(schedule["minute"])
        eff_saved_at = schedule.get("savedAt")
        schedule_scope = "global"
    run = last_run(ctx, paths)
    try:
        identities = identities_for(config)
    except ConfigError:
        identities = {}
    return {
        "accountId": account_id,
        "accountName": account.display_name if account else None,
        "accountEnabled": account.enabled if account else True,
        "friends": friends,
        "friendStatuses": friend_statuses,
        "friendBound": {name: bool(identities.get(name)) for name in friends},
        "friendStreaks": streak_snapshot(read_json(artifacts_dir / CACHE_NAME, {}), friends, timezone=config.get("timezone", "Asia/Shanghai"), progress=view_progress(artifacts_dir)),
        "pendingTargets": pending_targets,
        "unknownTargets": unknown_targets,
        "reviewCount": len(unknown_targets),
        "allTargetsComplete": all_targets_complete,
        "sendQueueReady": task is not None,
        "message": default_message_state(ctx, config),
        "stickers": _stickers_map(ctx, config),
        "friendGroups": groups_for(config),
        "friendRules": {name: public_rule(ctx, config, name, task) for name in friends},
        "dispatchPreview": [{"name": target.name, "message": dispatch_message_state(ctx, task, target, history, run_date)} for target in task.targets if target.enabled] if task else [],
        "schedule": {
            **schedule,
            "hour": eff_hour,
            "minute": eff_minute,
            "savedAt": eff_saved_at,
            "scope": schedule_scope,
            "next": ctx.next_run_text(eff_hour, eff_minute),
            "commandMatches": schedule_matches,
            "unstableLocation": ctx.app_location_unstable(),
        },
        "credential": credential_state(ctx, paths.storage_state if paths else ctx.STATE_FILE, ctx.DATA_ROOT / account.env_file if account else ctx.DATA_ROOT / ".env", artifacts_dir),
        "lastRun": run,
        "runHistory": ctx.run_history(paths=paths),
        "stamped": [index for index, status in enumerate(friend_statuses) if status == "sent"],
        "running": ctx.RUNNER.snapshot(account_id),
        "now": datetime.now().astimezone().isoformat(timespec="seconds"),
    }


def account_overview(ctx) -> dict:
    records = account_records(ctx)
    legacy = records is None
    if records is None:
        records = [Account("main", True, Path(".env"), "主账号")]
    items = []
    for account in records:
        try:
            paths = account_paths(account, ctx.DATA_ROOT)
            config = read_json(paths.task_config)
            if not isinstance(config, dict):
                raise ConfigError("账户配置文件缺失或格式无效")
            run = last_run(ctx, paths)
            credential = credential_state(ctx, paths.storage_state, ctx.DATA_ROOT / account.env_file, paths.artifacts_dir)
            friend_count = len(config.get("friends") or config.get("targets") or [])
            raw_messages = config.get("messages")
            # 消息可能是文字、图片或表情，这里只统计配置条目；是否可启用与
            # /api/accounts/update 的校验保持一致，只看 messages 是否非空。
            message_count = len(raw_messages) if isinstance(raw_messages, list) else (1 if raw_messages else 0)
            try:
                configured_task, _ = review_context(paths)
                configured = bool(configured_task.targets)
                if not raw_messages:
                    message_count = sum(len(target.messages) for target in configured_task.targets)
            except ConfigError:
                configured = False
            items.append({
                "id": account.id,
                "name": account.display_name,
                "enabled": account.enabled,
                "friendCount": friend_count,
                "messageCount": message_count,
                "configured": configured,
                "lastRun": run,
                "credential": credential,
            })
        except Exception as exc:
            items.append({"id": account.id, "name": account.display_name, "enabled": account.enabled, "friendCount": 0, "messageCount": 0, "configured": False, "error": str(exc)})
    return {"accounts": items, "legacy": legacy, "running": ctx.RUNNER.snapshot()}
