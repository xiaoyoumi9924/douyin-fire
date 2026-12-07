"""一键生成脱敏诊断包（严格不含 Cookie、密钥、Webhook 地址与好友真实姓名）。"""
from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
import platform
import re
import sys
from typing import Any

from app import alerts, selectors
from app.accounts import account_paths
from app.holidays import VALID_FROM, VALID_UNTIL, days_until_expiry
from app.privacy import build_target_aliases, redact_text
from app.rules import identities_for, names as friend_names, rule_for

MAX_RECENT_RUNS = 20
MAX_LOG_LINES = 80
_SECRET_PATTERNS = (
    (re.compile(r"https?://[^\s\"'<>]+", re.IGNORECASE), "<url-redacted>"),
    (re.compile(r"(?i)(cookie|sessionid|passport_csrf_token|ttwid|odin_tt|secret|token|authorization)\s*[:=]\s*[^\s,;\"']+"), r"\1=<redacted>"),
)


def _app_version(root: Path) -> str:
    try:
        data = json.loads((root / "package.json").read_text(encoding="utf-8"))
        version = data.get("version")
        if isinstance(version, str) and version.strip():
            return version.strip()
    except (OSError, json.JSONDecodeError, ValueError):
        pass
    return "unknown"


def _scrub_string(text: str, aliases: dict[str, str]) -> str:
    cleaned = redact_text(text, aliases)
    for pattern, replacement in _SECRET_PATTERNS:
        cleaned = pattern.sub(replacement, cleaned)
    return cleaned


def _scrub_value(value: Any, aliases: dict[str, str]) -> Any:
    if isinstance(value, str):
        return _scrub_string(value, aliases)
    if isinstance(value, list):
        return [_scrub_value(item, aliases) for item in value]
    if isinstance(value, dict):
        return {
            _scrub_string(str(key), aliases): _scrub_value(item, aliases)
            for key, item in value.items()
        }
    return value


def _tail_redacted_log(log_path: Path, aliases: dict[str, str], limit: int = MAX_LOG_LINES) -> list[str]:
    if not log_path.is_file():
        return []
    try:
        lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    return [_scrub_string(line, aliases) for line in lines[-limit:]]


def _recent_runs(history_path: Path, aliases: dict[str, str], limit: int = MAX_RECENT_RUNS) -> list[dict[str, Any]]:
    if not history_path.is_file():
        return []
    try:
        raw_lines = history_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    runs: list[dict[str, Any]] = []
    for line in raw_lines[-limit:]:
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(entry, dict):
            continue
        raw_results = entry.get("results") if isinstance(entry.get("results"), list) else []
        counts = {"total": len(raw_results), "success": 0, "failed": 0, "unknown": 0, "skipped": 0}
        sanitized_results = []
        for index, item in enumerate(raw_results):
            if not isinstance(item, dict):
                continue
            status = str(item.get("status") or "unknown")
            if status in counts:
                counts[status] += 1
            elif status == "duplicate":
                counts["skipped"] += 1
            target = str(item.get("target") or "")
            alias = aliases.get(target) or (target if target.startswith("好友") else f"好友{index + 1:02d}")
            row: dict[str, Any] = {
                "target": alias,
                "status": status,
                "sent": int(item.get("sent") or 0),
            }
            if item.get("error"):
                row["error"] = _scrub_string(str(item["error"]), aliases)
            sanitized_results.append(row)
        runs.append({
            "taskId": _scrub_string(str(entry.get("task_id") or ""), aliases),
            "finishedAt": entry.get("finished_at"),
            "dryRun": bool(entry.get("dry_run")),
            "messageScoped": bool(entry.get("message_scoped")),
            "summary": counts,
            "results": sanitized_results,
        })
    return list(reversed(runs))


def _selector_inventory() -> dict[str, int]:
    inventory: dict[str, int] = {}
    for attr in dir(selectors):
        if attr.isupper():
            value = getattr(selectors, attr)
            if isinstance(value, (tuple, list)):
                inventory[attr] = len(value)
    return inventory


def build_diagnostic_bundle(ctx, account_id: str) -> dict[str, Any]:
    """构建指定账户的脱敏诊断 JSON。"""
    account = ctx.account_for(account_id)
    paths = account_paths(account, ctx.DATA_ROOT)
    config = ctx.load_config(paths.task_config)
    friends = friend_names(config)
    aliases = build_target_aliases(friends)
    identities = identities_for(config)

    enabled_friends = sum(1 for name in friends if rule_for(config, name).get("enabled", True))
    bound_friends = sum(1 for name in friends if name in identities)

    credential = ctx.credential_state(paths.storage_state, ctx.DATA_ROOT / account.env_file, paths.artifacts_dir)
    safe_credential = {
        "present": bool(credential.get("present")),
        "health": credential.get("health"),
        "checkedAt": credential.get("checkedAt"),
        "detail": credential.get("detail"),
    }

    schedule_info = ctx.current_schedule()
    scheduler_health = ctx.scheduler_health()
    notification_public = alerts.public_settings(paths.artifacts_dir)
    catch_up = ctx.read_json(paths.artifacts_dir / "catch-up.json", {})
    safe_catch_up = (
        {"date": catch_up.get("date"), "attempts": catch_up.get("attempts")}
        if isinstance(catch_up, dict)
        else {}
    )
    metrics = ctx.read_json(paths.artifacts_dir / "metrics.json", {})
    if not isinstance(metrics, dict):
        metrics = {}

    now = datetime.now().astimezone()
    bundle: dict[str, Any] = {
        "schemaVersion": 1,
        "generatedAt": now.isoformat(),
        "redactionNotice": "已自动脱敏：不包含 Cookie、登录凭证、Webhook 地址、签名密钥、聊天内容及好友真实姓名。",
        "app": {
            "version": _app_version(Path(ctx.ROOT)),
            "packaged": bool(getattr(sys, "frozen", False)),
        },
        "environment": {
            "platform": sys.platform,
            "os": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
            "python": platform.python_version(),
        },
        "account": {
            "id": account.id,
            "enabled": bool(account.enabled),
            "timezone": str(config.get("timezone") or "Asia/Shanghai"),
            "friendCount": len(friends),
            "enabledFriendCount": enabled_friends,
            "boundFriendCount": bound_friends,
            "defaultMessageCount": len(config.get("messages", [])) if isinstance(config.get("messages"), list) else 0,
            "messagePreference": str(config.get("message_preference") or "random"),
        },
        "credential": safe_credential,
        "schedule": schedule_info,
        "schedulerHealth": scheduler_health,
        "notifications": notification_public,
        "holidayCalendar": {
            "validFrom": VALID_FROM,
            "validUntil": VALID_UNTIL,
            "daysUntilExpiry": days_until_expiry(now.date()),
        },
        "selectors": _selector_inventory(),
        "catchUp": safe_catch_up,
        "metrics": metrics,
        "recentRuns": _recent_runs(paths.artifacts_dir / "run-history.jsonl", aliases),
        "recentLogTail": _tail_redacted_log(paths.artifacts_dir / "run.log", aliases),
    }
    return _scrub_value(bundle, aliases)
