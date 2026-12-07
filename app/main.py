from __future__ import annotations

import argparse
import asyncio
import json
import logging
import logging.handlers
import os
import random
import re
import hashlib
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.artifacts import emit_panel_event, prune_artifacts
from app.browser import AuthenticationError, RiskControlError, SearchBoxNotReadyError, open_douyin, open_private_messages, save_trace, verify_login
from app.config import ConfigError, load_settings, load_task
from app.douyin import DouyinChat, PageOperationError
from app.errors import MAX_MESSAGE_ATTEMPTS, ErrorCategory, classify_error, get_retry_strategy, should_stop_all_tasks
from app.history import AlreadyRunningError, History, message_id, run_lock
from app.metrics import Metrics, HistoricalMetrics, format_metrics_summary
from app.models import Settings, TargetResult
from app.notifier import send_dingtalk_notification, send_macos_notification, send_webhook_notification
from app.privacy import RedactingFormatter, build_target_aliases, redact_text, target_alias
from app.progress import create_single_run_progress
from app.sender import SendOutcomeUnknownError, SendRejectedError, send_message


LOGGER = logging.getLogger("douyin_sender")

# 补跑（catch-up）：定时任务除了按点触发，还会每 30 分钟轻量检查一次。开机、
# 唤醒或错过时间点后，只要当天还没完成过一次正式运行，就补跑一次。同一账号
# 每天最多尝试 3 次，避免崩溃时无限重试。
CATCH_UP_MAX_ATTEMPTS = 3
CATCH_UP_STATE_FILE = "catch-up.json"


async def run(
    dry_run: bool = False,
    env_file: str | None = None,
    *,
    catch_up: bool = False,
    not_before: str | None = None,
    review_message: str | None = None,
) -> int:
    try:
        settings = load_settings(env_file)
        task = load_task(settings)
    except Exception:
        await send_macos_notification(dry_run, [TargetResult(target="运行启动", status="failed")])
        raise
    settings.artifacts_dir.mkdir(parents=True, exist_ok=True)
    aliases = build_target_aliases(task.targets)
    _configure_logging(settings.artifacts_dir, aliases)

    if catch_up and not dry_run:
        reason = _catch_up_skip_reason(
            settings.artifacts_dir,
            task.timezone,
            not_before,
            schedule_saved_at=os.environ.get("DOUYIN_SCHEDULE_SAVED_AT"),
        )
        if reason is not None:
            LOGGER.info("补跑检查：跳过（%s）", reason)
            return 0
        attempts = _record_catch_up_attempt(settings.artifacts_dir, task.timezone)
        LOGGER.info("补跑检查：今天第 %d/%d 次运行", attempts, CATCH_UP_MAX_ATTEMPTS)

    history = History(settings.artifacts_dir / "history.json")
    run_date = history.run_date(task.timezone)
    history.merge_legacy_run_history(
        settings.artifacts_dir / "run-history.jsonl",
        task.task_id,
        run_date,
        task.timezone,
        task.targets,
        config_path=settings.task_config_path,
    )
    review_key = None
    review_target_index = None
    if review_message:
        from app.review import find_review
        if dry_run or catch_up:
            raise ConfigError("人工补发不能与试运行或自动补跑组合")
        try:
            review_key, review_target_index, _, _, _ = find_review(task, history, review_message)
        except ValueError as exc:
            raise ConfigError(str(exc)) from exc
        entry = history.entries.get(review_key)
        if not isinstance(entry, dict) or entry.get("review_decision") != "not_sent":
            raise ConfigError("请先人工确认这条消息未发送，再单独补发")
        if not task.targets[review_target_index].enabled:
            raise ConfigError("这位好友已暂停，请恢复后再补发")
    targets_to_run = [(index, target) for index, target in enumerate(task.targets) if target.enabled]
    results: list[TargetResult] = []
    if review_key:
        targets_to_run = [(review_target_index, task.targets[review_target_index])]
    elif not dry_run:
        targets_to_run = []
        for index, target in enumerate(task.targets):
            if not target.enabled:
                continue
            keys = [
                history.key(task.task_id, run_date, target.name, message_id(message_index, message))
                for message_index, message in enumerate(target.messages)
            ]
            status = history.target_status(keys)
            alias = target_alias(index)
            if status in {"pending", "failed"}:
                targets_to_run.append((index, target))
            elif status == "unknown":
                LOGGER.warning("好友处理失败: %s（发送结果待核对，本次不自动重发）", alias)
                results.append(TargetResult(
                    target=target.name,
                    status="unknown",
                    error="发送结果待核对；为避免重复，本次不会自动重发",
                    target_alias=alias,
                ))

        if not targets_to_run:
            if results:
                LOGGER.info("今天没有可自动续发的好友：%d 位待核对", len(results))
                LOGGER.info("执行结束: 成功 0，失败 0，待核对 %d", len(results))
                _write_results(settings.artifacts_dir, task.task_id, False, results, aliases)
                await _notify_dingtalk(settings, task.task_id, False, results, [])
                await _notify_webhook(settings, task.task_id, False, results, [])
                await send_macos_notification(False, results)
            else:
                LOGGER.info("今天的好友都已确认送达，无需重复发送" if any(target.enabled for target in task.targets) else "所有好友均已暂停，本次不发送")
            return 1 if results else 0

    if not settings.storage_state and not settings.cookie:
        await send_macos_notification(dry_run, [TargetResult(target="运行启动", status="failed")])
        raise ConfigError("必须配置 DOUYIN_STORAGE_STATE 或 DOUYIN_COOKIE")

    # 初始化监控指标
    metrics = Metrics()
    metrics.started_at = datetime.now().astimezone().isoformat()
    start_time = time.time()

    # 初始化进度显示
    multi_stage, target_progress = create_single_run_progress(len(targets_to_run))
    screenshots: list[Path] = []
    fatal_error: Exception | None = None

    try:
        # 阶段1: 打开浏览器
        multi_stage.start_stage(0)
        async with open_douyin(settings) as session:
            page = session.page
            trace_saved = False
            multi_stage.finish_stage()

            # 阶段2: 验证登录
            multi_stage.start_stage(1)
            try:
                await open_private_messages(page)
                multi_stage.finish_stage()
            except Exception as exc:
                multi_stage.finish_stage()
                LOGGER.exception("打开抖音私信页面失败")
                screenshot = await _screenshot(page, settings.artifacts_dir, "login")
                if screenshot:
                    screenshots.append(screenshot)
                if settings.trace and not trace_saved:
                    try:
                        await save_trace(session, _trace_path(settings.artifacts_dir))
                        trace_saved = True
                    except Exception:
                        LOGGER.exception("保存 trace 失败")
                label = "登录检查" if isinstance(exc, (AuthenticationError, RiskControlError)) else "运行检查"
                results.append(TargetResult(target=label, status="failed", error=str(exc)))
                metrics.record_target_failure(type(exc).__name__)
                fatal_error = exc

            # 阶段3: 发送消息
            if fatal_error is None:
                multi_stage.start_stage(2, total_items=len(targets_to_run))
                chat = DouyinChat(page, timeout_ms=int(task.target_open_timeout_seconds * 1000))

                for position, (index, target) in enumerate(targets_to_run):
                    sent = 0
                    alias = target_alias(index)
                    target_progress.start_target(alias)
                    message_start_time = time.time()

                    try:
                        LOGGER.info("处理好友: %s", alias)
                        emit_panel_event("target", alias=alias)

                        # 使用智能重试策略打开目标
                        await _open_target_with_retry(
                            chat,
                            target.name,
                            task.target_open_retries,
                            conversation_id=target.conversation_id,
                        )

                        if not dry_run:
                            for message_index, message in enumerate(target.messages):
                                # Never rebind ``message_id`` here: the module-level
                                # history.message_id() helper is also used by the
                                # pre-filter above, and a local assignment would turn
                                # it into an unbound local for the whole function.
                                message_key = history.key(
                                    task.task_id, run_date, target.name, message_id(message_index, message)
                                )
                                if review_key and message_key != review_key:
                                    continue

                                status = history.status(message_key)
                                if status == "success":
                                    LOGGER.info("跳过当天已确认成功的消息: %s #%d", alias, message_index + 1)
                                    metrics.record_skipped_message()
                                    continue
                                if status == "unknown" and message_key != review_key:
                                    raise SendOutcomeUnknownError("存在未核对的消息结果；为避免重复，本次停止处理该好友")

                                # 发送单条消息并计时
                                msg_start = time.time()
                                from app.rules import rotation_choice
                                await _send_message_with_retry(
                                    page,
                                    chat,
                                    message,
                                    task.stickers,
                                    history,
                                    message_key,
                                    alias,
                                    message_index + 1,
                                    **({"rotation_index": message.choices.index(rotation_choice(message, run_date, target.name))} if message.type == "rotation" else {}),
                                )
                                msg_duration = time.time() - msg_start
                                metrics.record_message_time(msg_duration)
                                sent += 1

                                if message_index < len(target.messages) - 1:
                                    await asyncio.sleep(random.uniform(task.interval_min, task.interval_max))

                        # 记录目标成功
                        results.append(TargetResult(target=target.name, status="success", sent=sent, target_alias=alias))
                        emit_panel_event("stamp", alias=alias, ok=True)
                        metrics.record_target_success(sent)
                        target_progress.finish_target("success")

                    except (AuthenticationError, RiskControlError) as exc:
                        # 认证失效或风控，立即停止
                        LOGGER.exception("处理好友时登录状态失效: %s", alias)
                        screenshot = await _screenshot(page, settings.artifacts_dir, alias)
                        if screenshot:
                            screenshots.append(screenshot)
                        if settings.trace and not trace_saved:
                            try:
                                await save_trace(session, _trace_path(settings.artifacts_dir))
                                trace_saved = True
                            except Exception:
                                LOGGER.exception("保存 trace 失败")

                        results.append(TargetResult(target=target.name, status="failed", sent=sent, error=str(exc), target_alias=alias))
                        emit_panel_event("stamp", alias=alias, ok=False)
                        metrics.record_target_failure(type(exc).__name__, sent)
                        target_progress.finish_target("failed")
                        fatal_error = exc
                        break

                    except Exception as exc:
                        # 其他错误，根据错误类型决定是否继续
                        error_category = classify_error(exc)
                        LOGGER.exception("好友处理失败: %s (错误类型: %s)", alias, error_category.value)

                        screenshot = await _screenshot(page, settings.artifacts_dir, alias)
                        if screenshot:
                            screenshots.append(screenshot)
                        if settings.trace and not trace_saved:
                            try:
                                await save_trace(session, _trace_path(settings.artifacts_dir))
                                trace_saved = True
                            except Exception:
                                LOGGER.exception("保存 trace 失败")

                        outcome_status = "unknown" if isinstance(exc, SendOutcomeUnknownError) else "failed"
                        results.append(TargetResult(target=target.name, status=outcome_status, sent=sent, error=str(exc), target_alias=alias))
                        emit_panel_event("stamp", alias=alias, ok=False)
                        metrics.record_target_failure(type(exc).__name__, sent)
                        target_progress.finish_target("failed")

                        # 检查是否应该停止所有任务
                        if should_stop_all_tasks(exc) or (
                            isinstance(exc, SendOutcomeUnknownError) and exc.stop_all
                        ):
                            LOGGER.warning("检测到严重错误，停止处理剩余好友")
                            fatal_error = exc
                            break

                        if not task.continue_on_error:
                            break

                    multi_stage.update_progress(1)

                    if position < len(targets_to_run) - 1 and not dry_run:
                        await asyncio.sleep(random.uniform(task.interval_min, task.interval_max))

                multi_stage.finish_stage()

            if settings.trace and not trace_saved:
                try:
                    await session.context.tracing.stop()
                except Exception as exc:
                    LOGGER.exception("停止 trace 失败")
                    if fatal_error is None:
                        fatal_error = exc
                        results.append(TargetResult(target="运行收尾", status="failed", error=str(exc)))
                        metrics.record_target_failure(type(exc).__name__)
    except Exception as exc:
        if fatal_error is None:
            fatal_error = exc
            results.append(TargetResult(target="运行检查", status="failed", error=str(exc)))
            metrics.record_target_failure(type(exc).__name__)

    # 完成指标统计
    metrics.total_duration_seconds = time.time() - start_time
    metrics.finalize()

    # 保存指标
    metrics.save(settings.artifacts_dir / "metrics.json")

    # 更新历史指标
    historical = HistoricalMetrics.load(settings.artifacts_dir / "metrics_history.json")
    historical.update(metrics)
    historical.save(settings.artifacts_dir / "metrics_history.json")

    # 输出指标摘要
    LOGGER.info("\n%s", format_metrics_summary(metrics))

    _write_results(
        settings.artifacts_dir,
        task.task_id,
        dry_run,
        results,
        aliases,
        started_at=metrics.started_at,
        duration_seconds=metrics.total_duration_seconds,
        timezone=task.timezone,
        **({"message_scoped": True} if review_message else {}),
    )
    try:
        prune_artifacts(settings.artifacts_dir)
    except OSError as exc:
        LOGGER.warning("清理旧产物失败，不影响本次任务结果: %s", exc)
    await _notify_dingtalk(settings, task.task_id, dry_run, results, screenshots)
    await _notify_webhook(settings, task.task_id, dry_run, results, screenshots)
    await send_macos_notification(dry_run, results)
    succeeded = sum(result.status == "success" for result in results)
    failed = sum(result.status == "failed" for result in results)
    unknown = sum(result.status == "unknown" for result in results)
    LOGGER.info("执行结束: 成功 %d，失败 %d，待核对 %d", succeeded, failed, unknown)
    emit_panel_event("summary", ok=succeeded, failed=failed, unknown=unknown)

    if fatal_error is not None:
        raise fatal_error
    return 1 if failed or unknown else 0


def main() -> int:
    args = _parse_cli_args()
    try:
        settings = load_settings(args.env_file)
        with run_lock(settings.artifacts_dir / "run.lock"):
            return asyncio.run(
                run(
                    dry_run=args.dry_run,
                    env_file=args.env_file,
                    catch_up=args.catch_up,
                    not_before=args.not_before,
                    **({"review_message": args.review_message} if args.review_message else {}),
                )
            )
    except (ConfigError, AuthenticationError, RiskControlError, SearchBoxNotReadyError, AlreadyRunningError) as exc:
        print(f"错误: {exc}")
        return 2
    except SendOutcomeUnknownError as exc:
        print(f"发送状态待核对，后续好友处理已停止: {exc}")
        return 1
    except KeyboardInterrupt:
        print("任务已取消")
        return 130


def _parse_cli_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="向多个抖音好友发送配置的消息")
    parser.add_argument("--dry-run", action="store_true", help="只验证登录和好友，不发送消息")
    parser.add_argument("--env-file", help="指定 .env 文件路径")
    parser.add_argument("--account", help="只运行多账号配置中的指定账号（通过 run.py 使用）")
    parser.add_argument("--review-message", help="只补发已经人工确认未发送的一条消息")
    parser.add_argument(
        "--catch-up",
        action="store_true",
        help="补跑模式：只有当天还没完成过一次正式运行、且已过设定时间时才执行",
    )
    parser.add_argument(
        "--not-before",
        metavar="HH:MM",
        help="补跑最早时间（按任务时区）；早于该时间直接跳过",
    )
    return parser.parse_args()


def _configure_logging(
    artifacts_dir: Path,
    aliases: dict[str, str] | None = None,
    *,
    label: str | None = None,
    reset: bool = False,
) -> None:
    if reset or not LOGGER.handlers:
        for handler in list(LOGGER.handlers):
            LOGGER.removeHandler(handler)
            if isinstance(handler, logging.FileHandler):
                handler.close()
        LOGGER.setLevel(logging.INFO)
        pattern = "%(asctime)s %(levelname)s %(message)s"
        if label:
            pattern = pattern.replace(" %(message)s", f" [{label}] %(message)s")
        formatter = RedactingFormatter(pattern, aliases=aliases)
        artifacts_dir.mkdir(parents=True, exist_ok=True)
        file_handler = logging.handlers.RotatingFileHandler(
            artifacts_dir / "run.log",
            maxBytes=5 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        )
        file_handler.setFormatter(formatter)
        stream_handler = logging.StreamHandler()
        stream_handler.setFormatter(formatter)
        LOGGER.addHandler(file_handler)
        LOGGER.addHandler(stream_handler)
        return
    # 已有 handler（多账号模式下 run() 内部会再次调用）：只更新脱敏别名。
    for handler in LOGGER.handlers:
        if isinstance(handler.formatter, RedactingFormatter):
            handler.formatter.aliases = dict(aliases or {})


def _task_zone(timezone: str) -> ZoneInfo:
    try:
        return ZoneInfo(timezone)
    except ZoneInfoNotFoundError as exc:
        raise ValueError(f"未知时区: {timezone}，请安装 tzdata 或修正配置") from exc


def _task_now(timezone: str) -> datetime:
    return datetime.now(_task_zone(timezone))


def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, UnicodeError, json.JSONDecodeError):
        return None


def _parse_not_before(value: str) -> tuple[int, int]:
    try:
        hour_text, minute_text = value.strip().split(":")
        hour, minute = int(hour_text), int(minute_text)
    except (AttributeError, ValueError) as exc:
        raise ConfigError(f"--not-before 需要 HH:MM 格式，收到 {value!r}") from exc
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ConfigError(f"--not-before 超出范围: {value!r}")
    return hour, minute


def _today_has_finished_run(artifacts_dir: Path, timezone: str) -> bool:
    """当天是否已经完成过一次「没有失败目标」的正式运行（Dry Run 不算）。

    部分失败不能算完成：下一次补跑检查会按 history 只挑出仍为
    pending/failed 的好友重试，已确认送达的不会重复发送。重试次数仍受
    ``CATCH_UP_MAX_ATTEMPTS`` 限制，不会无限跑。
    """
    payload = _read_json(artifacts_dir / "result.json")
    if not isinstance(payload, dict) or payload.get("dry_run") or payload.get("message_scoped"):
        return False
    finished_at = payload.get("finished_at")
    if not isinstance(finished_at, str):
        return False
    try:
        finished = datetime.fromisoformat(finished_at)
    except ValueError:
        return False
    zone = _task_zone(timezone)
    if finished.tzinfo is None:
        finished = finished.replace(tzinfo=zone)
    if finished.astimezone(zone).date() != _task_now(timezone).date():
        return False
    results = payload.get("results")
    if isinstance(results, list) and any(
        isinstance(item, dict) and item.get("status") == "failed" for item in results
    ):
        return False
    return True


def _catch_up_attempts(artifacts_dir: Path, today: str) -> int:
    payload = _read_json(artifacts_dir / CATCH_UP_STATE_FILE)
    if not isinstance(payload, dict) or payload.get("date") != today:
        return 0
    attempts = payload.get("attempts")
    if isinstance(attempts, bool) or not isinstance(attempts, int) or attempts < 0:
        return 0
    return attempts


def _record_catch_up_attempt(artifacts_dir: Path, timezone: str) -> int:
    today = _task_now(timezone).date().isoformat()
    attempts = _catch_up_attempts(artifacts_dir, today) + 1
    path = artifacts_dir / CATCH_UP_STATE_FILE
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps({"date": today, "attempts": attempts}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)
    return attempts


def _catch_up_skip_reason(
    artifacts_dir: Path,
    timezone: str,
    not_before: str | None,
    schedule_saved_at: str | None = None,
) -> str | None:
    """返回跳过补跑的原因；None 表示现在应该补跑。"""
    now = _task_now(timezone)
    if not_before:
        hour, minute = _parse_not_before(not_before)
        if (now.hour, now.minute) < (hour, minute):
            return f"还没到 {hour:02d}:{minute:02d}"
        if schedule_saved_at:
            try:
                saved = datetime.fromisoformat(schedule_saved_at)
            except ValueError:
                saved = None
            if saved is not None:
                if saved.tzinfo is None:
                    saved = saved.replace(tzinfo=now.tzinfo)
                scheduled_today = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
                # 今天过了设定时间才第一次保存计划任务时，不应把「今天」当成错过的一天。
                if saved.astimezone(now.tzinfo).date() == now.date() and saved >= scheduled_today:
                    return "计划任务今天才设置"
    if _today_has_finished_run(artifacts_dir, timezone):
        return "今天已经完成过一次运行"
    attempts = _catch_up_attempts(artifacts_dir, now.date().isoformat())
    if attempts >= CATCH_UP_MAX_ATTEMPTS:
        return f"今天已尝试 {attempts} 次，不再重试"
    return None


async def _screenshot(page, artifacts_dir: Path, label: str) -> Path | None:
    safe_label = re.sub(r"[^A-Za-z0-9_.\-一-鿿]+", "_", label).strip("_")
    suffix = hashlib.sha1(label.encode("utf-8")).hexdigest()[:6]
    safe_label = f"{safe_label}-{suffix}" if safe_label else f"failure-{suffix}"
    directory = artifacts_dir / "screenshots"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{datetime.now():%Y%m%d-%H%M%S}-{safe_label}.png"
    try:
        await page.screenshot(path=path, full_page=True)
        return path
    except Exception:
        LOGGER.exception("保存截图失败")
        return None


def _write_results(
    artifacts_dir: Path,
    task_id: str,
    dry_run: bool,
    results: list[TargetResult],
    aliases: dict[str, str] | None = None,
    *,
    started_at: str | None = None,
    duration_seconds: float | None = None,
    timezone: str = "Asia/Shanghai",
    message_scoped: bool = False,
) -> None:
    payload: dict = {
        "task_id": task_id,
        "dry_run": dry_run,
        "finished_at": datetime.now().astimezone().isoformat(),
        "results": [_redacted_result(result, aliases) for result in results],
    }
    if started_at:
        payload["started_at"] = started_at
    if message_scoped:
        payload["message_scoped"] = True
    if duration_seconds is not None:
        payload["duration_seconds"] = round(float(duration_seconds), 1)
    try:
        from app.streaks import record_success
        record_success(artifacts_dir, results, dry_run, timezone=timezone)
    except (OSError, ValueError, TypeError):
        LOGGER.warning("本地火花累计保存失败，不影响发送结果")
    (artifacts_dir / "result.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        _append_run_history(artifacts_dir, payload)
    except OSError:
        LOGGER.exception("保存运行历史失败")


def _append_run_history(artifacts_dir: Path, payload: dict) -> None:
    """原子保存全部脱敏运行结果，不自动删除旧记录。"""
    history_path = artifacts_dir / "run-history.jsonl"
    entries: list[str] = []
    try:
        # Keep unreadable legacy lines too; appending must never erase evidence.
        entries = [line for line in history_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    except FileNotFoundError:
        pass

    entries.append(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
    temporary = history_path.with_suffix(".jsonl.tmp")
    temporary.write_text("\n".join(entries) + "\n", encoding="utf-8")
    temporary.replace(history_path)


def _redacted_result(result: TargetResult, aliases: dict[str, str] | None = None) -> dict:
    aliases = dict(aliases or {})
    aliases[result.target] = result.target_alias or aliases.get(result.target, result.target)
    return {
        "target": aliases[result.target],
        "status": result.status,
        "sent": result.sent,
        "error": redact_text(result.error, aliases) if result.error else None,
    }


async def _notify_dingtalk(
    settings: Settings,
    task_id: str,
    dry_run: bool,
    results: list[TargetResult],
    screenshots: list[Path],
) -> None:
    if not settings.dingtalk_webhook or not settings.dingtalk_secret:
        return
    try:
        await send_dingtalk_notification(
            settings.dingtalk_webhook,
            settings.dingtalk_secret,
            task_id,
            dry_run,
            results,
            screenshots,
        )
        LOGGER.info("钉钉通知发送成功")
    except Exception:
        LOGGER.exception("钉钉通知发送失败，不影响本次任务结果")


async def _notify_webhook(
    settings: Settings,
    task_id: str,
    dry_run: bool,
    results: list[TargetResult],
    screenshots: list[Path],
) -> None:
    if not settings.webhook_url:
        return
    try:
        await send_webhook_notification(
            settings.webhook_url,
            task_id,
            dry_run,
            results,
            screenshots,
            settings.webhook_template,
            settings.webhook_headers,
        )
        LOGGER.info("Webhook 通知发送成功")
    except Exception:
        LOGGER.exception("Webhook 通知发送失败，不影响本次任务结果")


def _trace_path(artifacts_dir: Path) -> Path:
    return artifacts_dir / "traces" / f"{datetime.now():%Y%m%d-%H%M%S}.zip"


async def _send_message_with_retry(
    page,
    chat: DouyinChat,
    message,
    stickers,
    history: History,
    key: str,
    alias: str,
    message_number: int,
    *,
    rotation_index: int | None = None,
) -> None:
    """Send one configured message, retrying only failures known to be safe."""
    selected_choice = None
    if message.type in {"random", "rotation"}:
        previous = history.entries.get(key)
        saved_choice = previous.get("selected_choice") if isinstance(previous, dict) else None
        if saved_choice is not None and (type(saved_choice) is not int or not 0 <= saved_choice < len(message.choices)):
            raise ConfigError("已记录的消息候选无效，请先核对记录后再运行")
        selected_choice = saved_choice if saved_choice is not None else rotation_index if message.type == "rotation" else random.randrange(len(message.choices))
        if type(selected_choice) is not int or not 0 <= selected_choice < len(message.choices):
            raise ConfigError("无法确定今天轮换的消息，请刷新配置后重试")
        message = message.choices[selected_choice]
    for attempt in range(MAX_MESSAGE_ATTEMPTS):
        reserved = False
        try:
            await verify_login(page, timeout_ms=3_000)
            if selected_choice is None:
                history.reserve(key)
            else:
                history.reserve(key, selected_choice=selected_choice)
            reserved = True
            await send_message(page, chat, message, stickers)
        except SendOutcomeUnknownError as exc:
            # A reservation is deliberately left as unknown, so future runs fail closed.
            # A risk/login prompt can appear after the send was triggered; re-check
            # the page so an uncertain delivery never causes more navigation if
            # Douyin has switched to an authentication or risk-control screen.
            try:
                await verify_login(page, timeout_ms=1_000)
            except (AuthenticationError, RiskControlError) as state_exc:
                raise SendOutcomeUnknownError(
                    f"{exc}；检测到登录失效或风控，已停止处理后续好友",
                    stop_all=True,
                ) from state_exc
            except Exception:
                # Preserve the original uncertain-send outcome if the extra
                # diagnostic check itself cannot reach a conclusion.
                raise exc
            raise
        except Exception as exc:
            if reserved:
                history.mark_failed(key, str(exc))
            category = classify_error(exc)
            if category != ErrorCategory.TRANSIENT or should_stop_all_tasks(exc):
                raise
            if attempt + 1 >= MAX_MESSAGE_ATTEMPTS:
                raise
            delay = get_retry_strategy(exc).get_delay(attempt)
            LOGGER.warning(
                "好友 %s 第 %d/%d 次发送第 %d 条消息失败，%.1f 秒后重试: %s",
                alias,
                attempt + 1,
                MAX_MESSAGE_ATTEMPTS,
                message_number,
                delay,
                exc,
            )
            await asyncio.sleep(delay)
        else:
            history.mark_success(key)
            return


async def _open_target_with_retry(
    chat: DouyinChat,
    target_name: str,
    max_retries: int,
    conversation_id: str | None = None,
) -> None:
    """使用智能重试策略打开目标聊天。

    Args:
        chat: DouyinChat 实例
        target_name: 目标好友名称
        max_retries: 最大重试次数（来自配置）
        conversation_id: 可选稳定会话 ID，用于同名消歧与串聊校验

    Raises:
        Exception: 最后一次重试失败后抛出
    """
    last_exception = None

    for attempt in range(max_retries + 1):
        try:
            kwargs = {"conversation_id": conversation_id} if conversation_id is not None else {}
            await chat.open_target(target_name, retries=0, **kwargs)  # 单次尝试，重试逻辑在这里控制
            return
        except Exception as exc:
            last_exception = exc

            # 获取错误的重试策略
            strategy = get_retry_strategy(exc)
            category = classify_error(exc)

            if attempt >= max_retries:
                # 达到最大重试次数
                LOGGER.warning(
                    "打开目标失败，已达最大重试次数 %d (错误类型: %s)",
                    max_retries,
                    category.value,
                )
                break

            if not strategy.should_retry(attempt):
                # 策略判断不应重试（如永久性错误）
                LOGGER.warning(
                    "打开目标失败，错误类型 %s 不建议重试",
                    category.value,
                )
                break

            # 计算重试延迟
            delay = strategy.get_delay(attempt)
            LOGGER.info(
                "打开目标失败 (尝试 %d/%d)，%s 秒后重试 (错误类型: %s)",
                attempt + 1,
                max_retries + 1,
                delay,
                category.value,
            )
            await asyncio.sleep(delay)

    # 所有重试都失败，抛出最后一个异常
    if last_exception:
        raise last_exception
