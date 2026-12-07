"""配置读写、消息状态、多账号注册表与凭证导入规范化。"""
from __future__ import annotations

import json
import os
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from app.accounts import Account, AccountPaths, account_paths, load_account_records, validate_account_id
from app.config import ConfigError, load_task, parse_task
from app.history import History, message_id
from app.holidays import VALID_UNTIL as HOLIDAY_CALENDAR_UNTIL
from app.models import Settings
from app.rules import names as friend_names, preserve_today, rotation_choice, rule_for, upcoming_dates

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp"}


def read_json(path: Path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return default


def write_json(path: Path, payload) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.chmod(temporary, 0o600)
    temporary.replace(path)


def _write_private(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(content, encoding="utf-8")
    os.chmod(temporary, 0o600)
    temporary.replace(path)


def load_config(ctx, path: Path | None = None) -> dict:
    config = read_json(path if path is not None else ctx.CONFIG, {})
    return config if isinstance(config, dict) else {}


def _message_state(config: dict) -> dict:
    messages = config.get("messages") or []
    if not isinstance(messages, list):
        return {"mode": "unknown", "texts": [], "images": [], "raw": messages}
    images = []
    if len(messages) == 1 and isinstance(messages[0], dict):
        first = messages[0]
        if first.get("type") == "text":
            return {"mode": "single", "texts": [str(first.get("content", first.get("value", "")))], "images": []}
        if first.get("type") == "image":
            value = str(first.get("value", first.get("path", "")))
            return {"mode": "single", "texts": [], "images": [value] if value else []}
        if first.get("type") in {"random", "rotation"}:
            choices = first.get("choices") or []
            texts = [str(item.get("content", item.get("value", ""))) for item in choices if isinstance(item, dict) and item.get("type") == "text"]
            images = [str(item.get("value", item.get("path", ""))) for item in choices if isinstance(item, dict) and item.get("type") == "image"]
            images = [value for value in images if value]
            return {"mode": first.get("type") if len(texts) + len(images) > 1 else "single", "texts": texts, "images": images}
    texts = [str(item.get("content", item.get("value", ""))) for item in messages if isinstance(item, dict) and item.get("type") == "text"]
    images = [str(item.get("value", item.get("path", ""))) for item in messages if isinstance(item, dict) and item.get("type") == "image"]
    return {"mode": "sequence", "texts": texts, "images": [value for value in images if value]}


def message_state(ctx, config: dict) -> dict:
    result = _message_state(config)
    images = []
    for value in result.get("images", []):
        candidate = Path(value)
        if candidate.is_absolute():
            try:
                value = candidate.relative_to(ctx.DATA_ROOT).as_posix()
            except ValueError:
                continue
        images.append(value)
    result["images"] = images
    return result


def image_suffix_from_bytes(data: bytes, filename: str) -> str | None:
    suffix = Path(filename).suffix.lower()
    if suffix not in IMAGE_SUFFIXES:
        return None
    valid = (
        suffix == ".png" and data.startswith(b"\x89PNG\r\n\x1a\n")
        or suffix in {".jpg", ".jpeg"} and data.startswith(b"\xff\xd8\xff")
        or suffix == ".gif" and data.startswith((b"GIF87a", b"GIF89a"))
        or suffix == ".webp" and len(data) >= 12 and data.startswith(b"RIFF") and data[8:12] == b"WEBP"
    )
    if not valid:
        return None
    return ".jpg" if suffix == ".jpeg" else suffix


def default_message_state(ctx, config: dict) -> dict:
    result = message_state(ctx, config)
    rows = config.get("messages") or []
    strategy = "random"
    if isinstance(rows, list) and len(rows) == 1 and isinstance(rows[0], dict) and rows[0].get("type") in {"random", "rotation"}:
        strategy = rows[0]["type"]
        candidates = rows[0].get("choices", [])
    else:
        candidates = rows
        if isinstance(rows, list) and len(rows) > 1:
            strategy = "sequence"
    editable = isinstance(candidates, list) and all(isinstance(row, dict) and row.get("type") in {"text", "image"} for row in candidates)
    if editable:
        order = [row["type"] for row in candidates]
        editable = not any(kind == "image" and "text" in order[index + 1:] for index, kind in enumerate(order))
        editable = editable and all("\n" not in str(row.get("content", row.get("value", ""))) and "\r" not in str(row.get("content", row.get("value", ""))) for row in candidates if row["type"] == "text")
    return {**result, "editable": editable, "editorStrategy": strategy, "preference": config.get("message_preference", "random")}


def normalize_imported_cookie_state(payload: object) -> dict:
    """Convert common browser cookie exports into a Playwright storage state."""
    origins: list = []
    if isinstance(payload, list):
        cookies = payload
    elif isinstance(payload, dict) and isinstance(payload.get("cookies"), list):
        cookies = payload["cookies"]
        raw_origins = payload.get("origins", [])
        if isinstance(raw_origins, list):
            for origin in raw_origins:
                if not isinstance(origin, dict) or not isinstance(origin.get("origin"), str):
                    continue
                host = (urlparse(origin["origin"]).hostname or "").lower()
                if host == "douyin.com" or host.endswith(".douyin.com"):
                    origins.append(origin)
    else:
        raise ValueError("文件格式不正确，请选择 Cookie 数组或包含 cookies 数组的 JSON 文件")

    normalized: list[dict] = []
    has_session = False
    session_names = {"sessionid", "sessionid_ss", "sid_guard"}
    for index, cookie in enumerate(cookies):
        if not isinstance(cookie, dict):
            raise ValueError(f"第 {index + 1} 条 Cookie 格式不正确")
        name, value, domain = cookie.get("name"), cookie.get("value"), cookie.get("domain")
        if not isinstance(name, str) or not name or not isinstance(value, str):
            raise ValueError(f"第 {index + 1} 条 Cookie 缺少有效的名称或内容")
        if not isinstance(domain, str) or not domain.strip():
            raise ValueError(f"第 {index + 1} 条 Cookie 缺少域名，请导出包含域名的 JSON")
        domain = domain.strip().lower()
        if not (domain.lstrip(".") == "douyin.com" or domain.lstrip(".").endswith(".douyin.com")):
            continue

        expires = cookie.get("expires", cookie.get("expirationDate", -1))
        if cookie.get("session") is True or isinstance(expires, bool) or not isinstance(expires, (int, float)):
            expires = -1
        same_site = str(cookie.get("sameSite", "Lax")).lower()
        same_site = {"strict": "Strict", "lax": "Lax", "none": "None", "no_restriction": "None"}.get(same_site, "Lax")
        normalized.append({
            "name": name,
            "value": value,
            "domain": domain,
            "path": cookie.get("path") if isinstance(cookie.get("path"), str) else "/",
            "expires": expires,
            "httpOnly": bool(cookie.get("httpOnly", False)),
            "secure": bool(cookie.get("secure", False)),
            "sameSite": same_site,
        })
        has_session = has_session or name.lower() in session_names

    if not normalized:
        raise ValueError("文件中没有抖音域名的 Cookie")
    if not has_session:
        raise ValueError("没有找到抖音登录 Cookie（sessionid、sessionid_ss 或 sid_guard），请重新导出")
    return {"cookies": normalized, "origins": origins}


def account_records(ctx) -> list[Account] | None:
    return load_account_records(ctx.REGISTRY)


def account_for(ctx, account_id: str | None, *, allow_legacy: bool = True) -> Account:
    if account_id is None:
        raise ConfigError("缺少账号 ID")
    account_id = validate_account_id(account_id)
    records = account_records(ctx)
    if records is None:
        if allow_legacy and account_id == "main":
            return Account("main", True, Path(".env"), "主账号")
        raise ConfigError("没有 config/accounts.json，请先创建账号")
    account = next((item for item in records if item.id == account_id), None)
    if account is None:
        raise ConfigError(f"不存在账号 {account_id}")
    return account


def account_paths_for(ctx, account_id: str | None) -> AccountPaths:
    account = account_for(ctx, account_id)
    return account_paths(account, ctx.DATA_ROOT)


def dispatch_message_state(ctx, task, target, history, run_date):
    messages = []
    for index, message in enumerate(target.messages):
        key = history.key(task.task_id, run_date, target.name, message_id(index, message))
        entry = history.entries.get(key)
        selected = entry.get("selected_choice") if isinstance(entry, dict) else None
        if message.type in {"random", "rotation"} and type(selected) is int and 0 <= selected < len(message.choices):
            message = message.choices[selected]
        else:
            message = rotation_choice(message, run_date, target.name)
        messages.append(asdict(message))
    return message_state(ctx, {"messages": json.loads(json.dumps(messages, default=str))})


def public_rule(ctx, config, name, task=None):
    rule = rule_for(config, name)
    frozen = config.get("daily_messages", {})
    today = datetime.now(ZoneInfo(config.get("timezone", "Asia/Shanghai"))).date().isoformat()
    messages = rule.get("messages", [])
    basic_sequence = all(message.get("type") in {"text", "image"} for message in messages)
    order = [message.get("type") for message in messages]
    basic_sequence = basic_sequence and not any(order[index] == "image" and "text" in order[index + 1:] for index in range(len(order)))
    basic_random = len(messages) == 1 and messages[0].get("type") in {"random", "rotation"} and all(choice.get("type") in {"text", "image"} for choice in messages[0].get("choices", []))
    return {"mode": rule.get("mode", "inherit"), "enabled": rule.get("enabled", True), "editable": basic_sequence or basic_random,
            "message": message_state(ctx, {"messages": rule.get("messages", [])}), "holidayEnabled": rule.get("holiday_enabled", True),
            "holidayGreetings": rule.get("holiday_greetings", {}),
            "upcoming": upcoming_dates({**rule, "holiday_enabled": True}, datetime.fromisoformat(today).date()),
            "calendarUntil": HOLIDAY_CALENDAR_UNTIL,
            "deferred": frozen.get("date") == today and name in frozen.get("targets", {})}


def review_context(paths: AccountPaths):
    task = load_task(Settings(paths.task_config, None, None, True, None, paths.artifacts_dir, False))
    history = History(paths.artifacts_dir / "history.json")
    history.merge_legacy_run_history(
        paths.artifacts_dir / "run-history.jsonl", task.task_id,
        history.run_date(task.timezone), task.timezone, task.targets,
        config_path=paths.task_config,
    )
    return task, history


def save_task_config(ctx, paths, config):
    try:
        old_task, history = review_context(paths)
    except ConfigError:
        old_task = None
    if old_task is not None:
        config = preserve_today(old_task, history, config)
    if friend_names(config) and (config.get("messages") or config.get("targets") or any(rule.get("mode") == "custom" for rule in config.get("friend_rules", {}).values())):
        parse_task(config, Settings(paths.task_config, None, None, True, None, paths.artifacts_dir, False))
    if old_task is not None and history.entries:
        # Persist trusted legacy mappings before the config mtime changes.
        history._save()
    write_json(paths.task_config, config)


def configured_messages(ctx, body, account_id=None):
    texts = body.get("texts", [])
    images = body.get("images", [])
    strategy = body.get("strategy", "random")
    if not isinstance(texts, list) or any(not isinstance(text, str) for text in texts) or len(texts) > 50:
        raise ConfigError("文字候选格式不正确，最多 50 条")
    texts = [text.strip() for text in texts if text.strip()]
    if any(len(text) > 500 for text in texts):
        raise ConfigError("单条消息不要超过 500 字")
    if not isinstance(images, list) or len(images) > 10:
        raise ConfigError("图片列表格式不正确，最多 10 张")
    choices = [{"type": "text", "value": text} for text in texts]
    for image in images:
        if not isinstance(image, str):
            raise ConfigError("图片路径格式不正确")
        candidate = (ctx.DATA_ROOT / image).resolve()
        try:
            candidate.relative_to((ctx.DATA_ROOT / "images").resolve())
        except ValueError as exc:
            raise ConfigError("只能选择已上传的图片") from exc
        if account_id and candidate.parent != (ctx.DATA_ROOT / "images").resolve():
            try:
                candidate.relative_to((ctx.DATA_ROOT / "images" / account_id).resolve())
            except ValueError as exc:
                raise ConfigError("只能选择当前账户上传的图片") from exc
        if not candidate.is_file() or candidate.suffix.lower() not in IMAGE_SUFFIXES:
            raise ConfigError("图片文件不存在或格式不支持")
        choices.append({"type": "image", "value": candidate.relative_to(ctx.DATA_ROOT).as_posix()})
    if not choices or strategy not in {"single", "random", "rotation", "sequence"}:
        raise ConfigError("请添加消息并选择有效发送规则")
    if strategy == "single" and len(choices) != 1:
        raise ConfigError("固定发送只支持一条文字或一张图片，请改用随机或依次发送")
    return [{"type": strategy, "choices": choices}] if strategy in {"random", "rotation"} and len(choices) > 1 else choices


def write_registry(ctx, records: list[dict]) -> None:
    ctx.REGISTRY.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = ctx.REGISTRY.with_suffix(".json.tmp")
    temporary.write_text(json.dumps({"accounts": records}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.chmod(temporary, 0o600)
    temporary.replace(ctx.REGISTRY)


def ensure_registry_for_add(ctx) -> list[Account]:
    records = account_records(ctx)
    if records is not None:
        return records
    main_env = ctx.DATA_ROOT / ".env.account-main"
    suffix = 2
    while main_env.exists():
        main_env = ctx.DATA_ROOT / f".env.account-main-migrated-{suffix}"
        suffix += 1
    _write_private(main_env, "TASK_CONFIG=config.json\nDOUYIN_STORAGE_STATE=storage-state.json\nARTIFACTS_DIR=artifacts\n")
    write_registry(ctx, [{"id": "main", "name": "主账号", "enabled": True, "env_file": main_env.relative_to(ctx.DATA_ROOT).as_posix()}])
    return account_records(ctx) or []
