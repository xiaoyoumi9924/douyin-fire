"""HTTP 路由分发、静态资源服务与本机请求安全校验。"""
from __future__ import annotations

import base64
import binascii
from datetime import datetime
import json
import mimetypes
import queue
import re
import subprocess
import uuid
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from app import alerts
from app.accounts import Account, AccountPaths, account_paths, validate_account_id
from app.config import ConfigError, _parse_stickers
from app.contacts import CACHE_NAME, merge_contacts
from app.diagnostics import build_diagnostic_bundle
from app.groups import apply_batch, groups_for
from app.health import report as health_report
from app.history import AlreadyRunningError, message_id, run_lock
from app.review import find_review, review_state
from app.rules import identities_for, names as friend_names, rule_for, validate_holidays
from app.run_records import merge_records, records_from_backup
from app.streaks import rename_progress

STATIC_MIME_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".json": "application/json; charset=utf-8",
}


def make_handler(ctx):
    class Handler(BaseHTTPRequestHandler):
        server_version = "DouyinUI/1.0"

        def log_message(self, *args) -> None:  # 静默：控制台只留真正的错误
            pass

        def send_json(self, payload, status: int = 200) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def read_body(self) -> dict:
            length = int(self.headers.get("Content-Length") or 0)
            if not length:
                return {}
            try:
                payload = json.loads(self.rfile.read(length).decode("utf-8"))
            except (json.JSONDecodeError, UnicodeDecodeError):
                return {}
            return payload if isinstance(payload, dict) else {}

        def fail(self, message: str, status: int = 400) -> None:
            self.send_json({"error": message}, status)

        def host_ok(self) -> bool:
            """防止 DNS Rebinding：只接受本机回环 Host 头。"""
            host = self.headers.get("Host")
            if not host:
                return True
            host = host.strip().lower()
            if host.startswith("["):
                hostname = host.split("]", 1)[0] + "]"
            else:
                hostname = host.split(":", 1)[0]
            return hostname in {"127.0.0.1", "localhost", "[::1]"}

        def origin_ok(self) -> bool:
            """只接受本页面发起的写操作，挡住其他网站对 127.0.0.1 的跨站请求。"""
            origin = self.headers.get("Origin")
            if origin is None:
                return True  # curl / 命令行
            port = getattr(getattr(self, "server", None), "server_port", None) or ctx.PORT
            allowed = {
                f"http://{ctx.HOST}:{ctx.PORT}",
                f"http://localhost:{ctx.PORT}",
                f"http://{ctx.HOST}:{port}",
                f"http://localhost:{port}",
                f"http://[::1]:{port}",
            }
            return origin in allowed

        def _static_root(self) -> Path:
            local = Path(__file__).resolve().parent / "static"
            if local.is_dir():
                return local
            return (Path(ctx.ROOT) / "ui" / "static").resolve()

        def _serve_index(self) -> None:
            body = (self._static_root() / "index.html").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _serve_static(self, route: str) -> None:
            relative = unquote(route.removeprefix("/static/"))
            if not relative or relative.startswith("/"):
                return self.fail("资源不存在", 404)
            static_root = self._static_root().resolve()
            target = (static_root / relative).resolve()
            try:
                target.relative_to(static_root)
            except ValueError:
                return self.fail("资源不存在", 404)
            if not target.is_file() or any(part.startswith(".") for part in target.relative_to(static_root).parts):
                return self.fail("资源不存在", 404)
            body = target.read_bytes()
            content_type = STATIC_MIME_TYPES.get(target.suffix.lower()) or mimetypes.guess_type(target.name)[0] or "application/octet-stream"
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _serve_image(self, route: str, query: dict[str, list[str]]) -> None:
            filename = unquote(route.removeprefix("/api/images/"))
            if not filename:
                return self.fail("图片不存在", 404)
            images_root = (ctx.DATA_ROOT / "images").resolve()
            image_path = (ctx.DATA_ROOT / filename).resolve()
            try:
                rel = image_path.relative_to(images_root)
            except ValueError:
                return self.fail("图片不存在", 404)
            if (
                not image_path.is_file()
                or image_path.suffix.lower() not in ctx.IMAGE_SUFFIXES
                or any(part.startswith(".") for part in rel.parts)
            ):
                return self.fail("图片不存在", 404)
            account_id = query.get("accountId", [None])[0]
            if account_id is not None:
                try:
                    account = ctx.account_for(account_id)
                except ConfigError:
                    return self.fail("图片不存在", 404)
                account_dir = (images_root / account.id).resolve()
                if image_path.parent != images_root:
                    try:
                        image_path.relative_to(account_dir)
                    except ValueError:
                        return self.fail("图片不存在", 404)
            try:
                body = image_path.read_bytes()
            except OSError:
                return self.fail("图片不存在", 404)
            self.send_response(200)
            self.send_header("Content-Type", mimetypes.guess_type(image_path.name)[0] or "application/octet-stream")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "private, max-age=3600")
            self.end_headers()
            self.wfile.write(body)

        # -- GET routes --------------------------------------------------
        def do_GET(self) -> None:
            if not self.host_ok():
                return self.fail("访问地址不被允许", 403)
            parsed = urlparse(self.path)
            route = parsed.path
            query = parse_qs(parsed.query)
            if route in {"/", "/index.html"}:
                return self._serve_index()
            if route.startswith("/static/"):
                return self._serve_static(route)
            if route == "/api/state":
                return self._get_state(query)
            if route == "/api/history":
                return self._get_history(query)
            if route == "/api/notifications":
                return self._get_notifications(query)
            if route == "/api/health":
                return self._get_health(query)
            if route == "/api/diagnostics":
                return self._get_diagnostics(query)
            if route == "/api/stickers":
                return self._get_stickers(query)
            if route == "/api/review":
                return self._get_review(query)
            if route == "/api/friends/sync":
                return self._get_friends_sync(query)
            if route.startswith("/api/images/"):
                return self._serve_image(route, query)
            if route == "/api/stream":
                account_id = query.get("accountId", [None])[0]
                try:
                    if account_id:
                        ctx.account_for(account_id)
                except ConfigError as exc:
                    return self.fail(str(exc), 400)
                return self.stream(account_id)
            self.fail("没有这个地址", 404)

        def _get_state(self, query: dict[str, list[str]]) -> None:
            account_id = query.get("accountId", [None])[0]
            if account_id is None:
                try:
                    self.send_json(ctx.account_overview())
                except (ValueError, OSError) as exc:
                    self.fail(f"账号配置读取失败：{exc}", 500)
            else:
                try:
                    self.send_json(ctx.build_state(account_id))
                except (ValueError, OSError) as exc:
                    self.fail(f"账号配置读取失败：{exc}", 400)

        def _get_history(self, query: dict[str, list[str]]) -> None:
            try:
                account_id = query.get("accountId", [None])[0]
                mode = query.get("mode", ["all"])[0]
                status = query.get("status", ["all"])[0]
                start = query.get("start", [""])[0]
                end = query.get("end", [""])[0]
                page = int(query.get("page", ["1"])[0])
                exporting = query.get("export", ["0"])[0] == "1"
                self.send_json(ctx.query_history(account_id, mode, status, start, end, page, exporting))
            except (ValueError, OSError) as exc:
                self.fail(str(exc), 400)

        def _get_notifications(self, query: dict[str, list[str]]) -> None:
            try:
                account_id = query.get("accountId", [None])[0]
                if not account_id:
                    raise ValueError("缺少当前账号 ID")
                self.send_json(alerts.public_settings(ctx.account_paths_for(account_id).artifacts_dir))
            except (ValueError, OSError):
                self.fail("通知设置读取失败，请检查当前账户", 400)

        def _get_health(self, query: dict[str, list[str]]) -> None:
            try:
                account_id = query.get("accountId", [None])[0]
                if not account_id:
                    return self.fail("缺少当前账号 ID")
                account = ctx.account_for(account_id)
                paths = account_paths(account, ctx.DATA_ROOT)
                try:
                    state = ctx.build_state(account_id)
                except (ConfigError, ValueError):
                    state = {
                        "accountEnabled": account.enabled,
                        "friends": friend_names(ctx.load_config(paths.task_config)),
                        "sendQueueReady": False,
                        "credential": ctx.credential_state(paths.storage_state, ctx.DATA_ROOT / account.env_file, paths.artifacts_dir),
                    }
                state["catchUp"] = ctx.read_json(paths.artifacts_dir / "catch-up.json", {})
                if not isinstance(state["catchUp"], dict):
                    state["catchUp"] = {}
                result = health_report(state, ctx.scheduler_health())
                result["credential"] = state["credential"]
                result["running"] = ctx.RUNNER.snapshot(account_id)
                result["catchUp"] = state["catchUp"]
                self.send_json(result)
            except (ValueError, OSError) as exc:
                self.fail(f"暂时无法检查当前账户：{exc}", 400)

        def _get_diagnostics(self, query: dict[str, list[str]]) -> None:
            try:
                account_id = query.get("accountId", [None])[0]
                if not account_id:
                    return self.fail("缺少当前账号 ID", 400)
                payload = build_diagnostic_bundle(ctx, account_id)
            except (ConfigError, ValueError, OSError) as exc:
                return self.fail(str(exc), 400)
            if query.get("download", ["0"])[0] == "1":
                body = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Disposition", f'attachment; filename="douyin-fire-diagnostics-{account_id}.json"')
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_json(payload)

        def _get_stickers(self, query: dict[str, list[str]]) -> None:
            try:
                account_id = query.get("accountId", [None])[0]
                if not account_id:
                    return self.fail("缺少当前账号 ID", 400)
                state = ctx.build_state(account_id)
                self.send_json({"stickers": state.get("stickers", {})})
            except (ConfigError, ValueError, OSError) as exc:
                self.fail(str(exc), 400)

        def _get_review(self, query: dict[str, list[str]]) -> None:
            try:
                account_id = query.get("accountId", [None])[0]
                if not account_id:
                    return self.fail("缺少当前账号 ID")
                task, history = ctx.review_context(ctx.account_paths_for(account_id))
                self.send_json(review_state(task, history, ctx.DATA_ROOT))
            except (ValueError, OSError) as exc:
                self.fail(str(exc), 400)

        def _get_friends_sync(self, query: dict[str, list[str]]) -> None:
            try:
                account_id = query.get("accountId", [None])[0]
                paths = ctx.account_paths_for(account_id)
                running = ctx.RUNNER.snapshot(account_id)
                self.send_json({
                    "running": bool(running and running.get("action") == "sync-friends"),
                    "result": ctx.read_json(paths.artifacts_dir / CACHE_NAME),
                })
            except (ConfigError, OSError) as exc:
                self.fail(f"无法读取聊天列表：{exc}", 400)

        def stream(self, account_id: str | None = None) -> None:
            try:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Connection", "keep-alive")
                self.end_headers()
            except (BrokenPipeError, ConnectionResetError, OSError):
                return

            channel = ctx.RUNNER.subscribe()
            try:
                self._event({"type": "state", "state": ctx.build_state(account_id) if account_id else ctx.account_overview(), "accountId": account_id})
                if ctx.RUNNER.buffer and (not account_id or ctx.RUNNER.account_id == account_id):
                    self._event({"type": "backlog", "lines": ctx.RUNNER.buffer[-200:]})
                while True:
                    try:
                        event = channel.get(timeout=15)
                    except queue.Empty:
                        self.wfile.write(b": ping\n\n")
                        self.wfile.flush()
                        continue
                    event_account = event.get("accountId")
                    if account_id and event_account not in {None, account_id}:
                        continue
                    self._event(event)
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            finally:
                ctx.RUNNER.unsubscribe(channel)

        def _event(self, payload: dict) -> None:
            data = f"data: {json.dumps(payload, ensure_ascii=False)}\n\n".encode("utf-8")
            self.wfile.write(data)
            self.wfile.flush()

        # -- POST routes --------------------------------------------------
        def do_POST(self) -> None:
            if not self.host_ok():
                return self.fail("访问地址不被允许", 403)
            route = urlparse(self.path).path
            if not self.origin_ok():
                return self.fail("来源不被允许", 403)
            try:
                request_length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                return self.fail("请求长度无效")
            if request_length > ctx.MAX_POST_BODY_BYTES:
                return self.fail("上传内容超过 12 MB 限制", 413)
            body = self.read_body()

            handlers = {
                "/api/notifications": self._post_notifications,
                "/api/notifications/test": self._post_notifications,
                "/api/history/restore": self._post_history_restore,
                "/api/accounts": self._post_accounts_create,
                "/api/accounts/update": self._post_accounts_update,
                "/api/accounts/remove": self._post_accounts_remove,
                "/api/image": self._post_image_upload,
                "/api/friends/batch": self._post_friends_batch,
                "/api/friends/rule": self._post_friends_rule,
                "/api/friends/import": self._post_friends_import,
                "/api/friends": self._post_friends_save,
                "/api/message": self._post_message,
                "/api/stickers": self._post_stickers,
                "/api/schedule": self._post_schedule,
                "/api/review/resolve": self._post_review,
                "/api/review/retry": self._post_review,
                "/api/action": self._post_action,
                "/api/action/stop": self._post_action_stop,
                "/api/credential/import": self._post_credential_import,
                "/api/credential/clear": self._post_credential_clear,
            }
            handler = handlers.get(route)
            if handler is None:
                return self.fail("没有这个地址", 404)
            handler(route, body)

        @staticmethod
        def _scoped_account(body: dict, require_enabled: bool = False) -> tuple[Account, AccountPaths]:
            account = ctx.account_for(body.get("accountId"))
            if require_enabled and not account.enabled:
                raise ConfigError(f"账号 {account.id} 已停用")
            return account, account_paths(account, ctx.DATA_ROOT)

        def _post_notifications(self, route: str, body: dict) -> None:
            try:
                account_id = body.get("accountId")
                if not account_id:
                    raise ValueError("缺少当前账号 ID")
                folder = ctx.account_paths_for(account_id).artifacts_dir
                folder.mkdir(parents=True, exist_ok=True)
                with run_lock(folder / "notification.lock"):
                    if route.endswith("/test"):
                        result = alerts.attempt(folder, alerts.settings(folder), account_id, {}, test=True)
                        return self.send_json(result, 200 if result["status"] == "submitted" else 502)
                    return self.send_json(alerts.save_settings(folder, body))
            except AlreadyRunningError:
                self.fail("通知正在处理，请稍后再试", 409)
            except (ValueError, OSError) as exc:
                self.fail(str(exc) if isinstance(exc, ValueError) else "通知设置保存失败", 400)

        def _post_history_restore(self, route: str, body: dict) -> None:
            try:
                account_id = body.get("accountId")
                if not account_id:
                    raise ValueError("缺少当前账号 ID")
                paths = ctx.account_paths_for(account_id)
                records = records_from_backup(body.get("backup"), account_id)
                with run_lock(paths.artifacts_dir / "run.lock"):
                    result = merge_records(paths.artifacts_dir / "run-history.jsonl", records, commit=body.get("confirm") is True)
                self.send_json(result)
            except AlreadyRunningError:
                self.fail("当前账户正在运行，请结束后再恢复记录", 409)
            except (ValueError, OSError) as exc:
                self.fail(str(exc), 400)

        def _post_accounts_create(self, route: str, body: dict) -> None:
            name = body.get("name")
            if not isinstance(name, str) or not 1 <= len(name.strip()) <= 40:
                return self.fail("账号名称需为 1–40 个字符")
            try:
                records = ctx.ensure_registry_for_add()
                slug = re.sub(r"[^A-Za-z0-9_-]+", "-", name.strip()).strip("-_").lower()[:24]
                base_id = slug or f"account{len(records) + 1}"
                account_id = base_id
                suffix = 2
                existing_ids = {item.id for item in records}

                def account_files_exist(candidate: str) -> bool:
                    return any(path.exists() for path in (
                        ctx.DATA_ROOT / "config" / "tasks" / f"{candidate}.json",
                        ctx.DATA_ROOT / f".env.account-{candidate}",
                        ctx.DATA_ROOT / "storage_state" / f"{candidate}.json",
                        ctx.DATA_ROOT / "artifacts" / candidate,
                    ))

                while account_id in existing_ids or account_files_exist(account_id):
                    account_id = f"{base_id[:26]}-{suffix}"
                    suffix += 1
                validate_account_id(account_id)
                task_path = ctx.DATA_ROOT / "config" / "tasks" / f"{account_id}.json"
                env_path = ctx.DATA_ROOT / f".env.account-{account_id}"
                storage_path = ctx.DATA_ROOT / "storage_state" / f"{account_id}.json"
                artifacts_path = ctx.DATA_ROOT / "artifacts" / account_id
                task_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                storage_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                artifacts_path.mkdir(parents=True, exist_ok=True, mode=0o700)
                ctx._write_private(task_path, json.dumps({"task_id": f"daily-streak-{account_id}", "timezone": "Asia/Shanghai", "friends": [], "messages": []}, ensure_ascii=False, indent=2) + "\n")
                ctx._write_private(env_path, f"TASK_CONFIG=config/tasks/{account_id}.json\nDOUYIN_STORAGE_STATE=storage_state/{account_id}.json\nARTIFACTS_DIR=artifacts/{account_id}\n")
                entries = [{"id": item.id, "name": item.display_name, "enabled": item.enabled, "env_file": item.env_file.as_posix()} for item in records]
                entries.append({"id": account_id, "name": name.strip(), "enabled": False, "env_file": env_path.relative_to(ctx.DATA_ROOT).as_posix()})
                ctx.write_registry(entries)
                self.send_json(ctx.account_overview())
            except (ConfigError, OSError) as exc:
                self.fail(f"创建账号失败：{exc}", 400)

        def _post_accounts_update(self, route: str, body: dict) -> None:
            account_id = body.get("accountId")
            try:
                records = ctx.account_records()
                if records is None:
                    # Reuse the existing add-account migration for legacy account edits.
                    legacy_name = body.get("name", "主账号")
                    legacy_enabled = body.get("enabled", True)
                    if account_id != "main" or not isinstance(legacy_name, str) or not 1 <= len(legacy_name.strip()) <= 40 or not isinstance(legacy_enabled, bool):
                        return self.fail("账号名称或启用状态格式不正确", 400)
                    if body.get("enabled") is True:
                        ctx.review_context(ctx.account_paths_for("main"))
                    records = ctx.ensure_registry_for_add()
                account_id = validate_account_id(account_id)
                updated = []
                found = False
                for item in records:
                    if item.id != account_id:
                        updated.append({"id": item.id, "name": item.display_name, "enabled": item.enabled, "env_file": item.env_file.as_posix()})
                        continue
                    found = True
                    name = body.get("name", item.display_name)
                    enabled = body.get("enabled", item.enabled)
                    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 40 or not isinstance(enabled, bool):
                        return self.fail("账号名称或启用状态格式不正确")
                    if enabled and "enabled" in body:
                        paths = account_paths(item, ctx.DATA_ROOT)
                        try:
                            ctx.review_context(paths)
                        except ConfigError:
                            return self.fail("先配置好友与默认或专属消息，再启用账号")
                    updated.append({"id": item.id, "name": name.strip(), "enabled": enabled, "env_file": item.env_file.as_posix()})
                if not found:
                    return self.fail(f"不存在账号 {account_id}", 404)
                ctx.write_registry(updated)
                self.send_json(ctx.account_overview())
            except (ConfigError, OSError) as exc:
                self.fail(f"更新账号失败：{exc}", 400)

        def _post_accounts_remove(self, route: str, body: dict) -> None:
            try:
                records = ctx.account_records()
                if records is None:
                    return self.fail("旧单账号模式不能移除账号", 400)
                account_id = validate_account_id(body.get("accountId"))
                if not any(item.id == account_id for item in records):
                    return self.fail(f"不存在账号 {account_id}", 404)
                if account_id == "main":
                    return self.fail("主账号是默认登录账户，不能移除", 400)
                ctx.write_registry([{"id": item.id, "name": item.display_name, "enabled": item.enabled, "env_file": item.env_file.as_posix()} for item in records if item.id != account_id])
                self.send_json(ctx.account_overview())
            except (ConfigError, OSError) as exc:
                self.fail(f"移除账号失败：{exc}", 400)

        def _post_image_upload(self, route: str, body: dict) -> None:
            filename = body.get("name")
            encoded = body.get("data")
            if not isinstance(filename, str) or not isinstance(encoded, str):
                return self.fail("图片数据格式不正确")
            try:
                image_data = base64.b64decode(encoded, validate=True)
            except (binascii.Error, ValueError):
                return self.fail("图片数据无法解码")
            if not image_data or len(image_data) > ctx.MAX_IMAGE_BYTES:
                return self.fail("图片需小于或等于 8 MB")
            suffix = ctx.image_suffix_from_bytes(image_data, filename)
            if suffix is None:
                return self.fail("请选择格式正确的 PNG、JPG、GIF 或 WebP 图片")
            try:
                account, _ = self._scoped_account(body)
            except ConfigError as exc:
                return self.fail(str(exc), 400)
            image_dir = ctx.DATA_ROOT / "images" / account.id
            image_dir.mkdir(parents=True, exist_ok=True)
            saved_name = f"{uuid.uuid4().hex}{suffix}"
            image_path = image_dir / saved_name
            temporary = image_path.with_suffix(image_path.suffix + ".tmp")
            temporary.write_bytes(image_data)
            temporary.replace(image_path)
            self.send_json({"path": f"images/{account.id}/{saved_name}", "name": filename, "size": len(image_data)})

        def _post_friends_batch(self, route: str, body: dict) -> None:
            try:
                if not body.get("accountId"):
                    return self.fail("缺少当前账号 ID")
                account, paths = self._scoped_account(body)
                with ctx.RUNNER.guard:
                    if ctx.RUNNER.active():
                        return self.fail("请等当前任务结束后再批量修改", 409)
                    with run_lock(paths.artifacts_dir / "run.lock"):
                        config = apply_batch(ctx.load_config(paths.task_config), body.get("names"), body.get("operation"), body.get("group"))
                        ctx.save_task_config(paths, config)
                self.send_json(ctx.build_state(account.id))
            except AlreadyRunningError:
                self.fail("系统任务正在运行，请结束后再修改", 409)
            except (ValueError, OSError) as exc:
                self.fail(str(exc), 400)

        def _post_friends_rule(self, route: str, body: dict) -> None:
            try:
                if not body.get("accountId"):
                    return self.fail("缺少当前账号 ID")
                account, paths = self._scoped_account(body)
                with ctx.RUNNER.guard:
                    if ctx.RUNNER.active():
                        return self.fail("请等当前任务结束后再修改消息规则", 409)
                    with run_lock(paths.artifacts_dir / "run.lock"):
                        config = ctx.load_config(paths.task_config)
                        name, mode, enabled = body.get("name"), body.get("mode"), body.get("enabled")
                        if name not in friend_names(config) or mode not in {"inherit", "custom"} or not isinstance(enabled, bool):
                            return self.fail("好友或消息规则格式不正确")
                        rule = {"mode": mode, "enabled": enabled}
                        previous_rule = rule_for(config, name)
                        holiday_enabled = body.get("holidayEnabled", previous_rule.get("holiday_enabled", True))
                        if not isinstance(holiday_enabled, bool):
                            return self.fail("节日祝福开关格式不正确")
                        rule["holiday_enabled"] = holiday_enabled
                        greetings = body.get("holidayGreetings", previous_rule.get("holiday_greetings", {}))
                        rule["holiday_greetings"] = greetings
                        validate_holidays(rule)
                        rule["holiday_greetings"] = {day: text.strip() for day, text in greetings.items()}
                        if mode == "inherit" and enabled and not config.get("messages"):
                            return self.fail("请先在消息管理中配置默认消息，再选择沿用默认")
                        if mode == "custom":
                            rule["messages"] = rule_for(config, name).get("messages", []) if body.get("preserveMessages") else ctx.configured_messages(body, account.id)
                        config.setdefault("friend_rules", {})[name] = rule
                        ctx.save_task_config(paths, config)
                self.send_json(ctx.build_state(account.id))
            except AlreadyRunningError:
                self.fail("系统任务正在运行，请结束后再修改", 409)
            except (ValueError, OSError) as exc:
                self.fail(str(exc), 400)

        def _post_friends_import(self, route: str, body: dict) -> None:
            try:
                account, paths = self._scoped_account(body)
                with ctx.RUNNER.guard:
                    if ctx.RUNNER.active():
                        return self.fail("请等当前任务结束后再添加好友", 409)
                    with run_lock(paths.artifacts_dir / "run.lock"):
                        cache = ctx.read_json(paths.artifacts_dir / CACHE_NAME, {})
                        config, added = merge_contacts(ctx.load_config(paths.task_config), cache, body.get("names"), body.get("scanId"))
                        if added:
                            ctx.save_task_config(paths, config)
                        self.send_json({"state": ctx.build_state(account.id), "added": added})
            except AlreadyRunningError:
                self.fail("系统任务正在运行，请结束后再添加", 409)
            except (ConfigError, OSError) as exc:
                self.fail(str(exc), 400)

        def _post_friends_save(self, route: str, body: dict) -> None:
            friends = body.get("friends")
            if not isinstance(friends, list):
                return self.fail("friends 必须是数组")
            cleaned: list[str] = []
            for item in friends:
                if not isinstance(item, str):
                    return self.fail("好友昵称必须是文字")
                name = item.strip()
                if not name or len(name) > 32:
                    return self.fail("好友昵称需为 1–32 个字符")
                if name not in cleaned:
                    cleaned.append(name)
            if not cleaned:
                return self.fail("至少要保留一位好友")
            if len(cleaned) > 50:
                return self.fail("最多 50 位好友")
            try:
                _, paths = self._scoped_account(body)
            except ConfigError as exc:
                return self.fail(str(exc), 400)
            try:
                with ctx.RUNNER.guard:
                    if ctx.RUNNER.active():
                        return self.fail("请等当前任务结束后再修改配置", 409)
                    with run_lock(paths.artifacts_dir / "run.lock"):
                        config = ctx.load_config(paths.task_config)
                        old_names = friend_names(config)
                        original_groups = groups_for(config)
                        original_identities = identities_for(config)
                        renamed_from, renamed_to = body.get("renamedFrom"), body.get("renamedTo")
                        if renamed_from is not None:
                            if renamed_from not in old_names or renamed_to not in cleaned or [renamed_to if name == renamed_from else name for name in old_names] != cleaned:
                                return self.fail("好友名单已变化，请刷新后重试", 409)
                            rules = config.get("friend_rules", {})
                            if renamed_from in rules:
                                rules[renamed_to] = rules.pop(renamed_from)
                            frozen = config.get("daily_messages", {}).get("targets", {})
                            if renamed_from in frozen:
                                frozen[renamed_to] = frozen.pop(renamed_from)
                            try:
                                task, history = ctx.review_context(paths)
                                today = history.run_date(task.timezone)
                                for target in task.targets:
                                    if target.name == renamed_from:
                                        for index, message in enumerate(target.messages):
                                            old_key = history.key(task.task_id, today, renamed_from, message_id(index, message))
                                            if old_key in history.entries:
                                                history.entries[history.key(task.task_id, today, renamed_to, message_id(index, message))] = history.entries[old_key]
                                history._save()
                            except ConfigError:
                                pass
                        if isinstance(config.get("targets"), list):
                            existing = {row["name"]: row for row in config["targets"]}
                            if renamed_from in existing:
                                existing[renamed_to] = {**existing.pop(renamed_from), "name": renamed_to}
                            config["targets"] = [existing.get(name, {"name": name, "messages": config.get("messages", [])}) for name in cleaned]
                        else:
                            config["friends"] = cleaned
                        config["friend_rules"] = {name: rule for name, rule in config.get("friend_rules", {}).items() if name in cleaned}
                        for name in cleaned:
                            if name not in old_names and name != renamed_to:
                                config["friend_rules"].setdefault(name, {"mode": "inherit", "enabled": True})
                        groups = original_groups
                        if renamed_from in groups:
                            groups[renamed_to] = groups.pop(renamed_from)
                        config["friend_groups"] = {name: group for name, group in groups.items() if name in cleaned}
                        if renamed_from in original_identities:
                            original_identities[renamed_to] = original_identities.pop(renamed_from)
                        pruned_identities = {name: identity for name, identity in original_identities.items() if name in cleaned}
                        if pruned_identities or "friend_identities" in config:
                            config["friend_identities"] = pruned_identities
                        ctx.save_task_config(paths, config)
                        if renamed_from and renamed_to:
                            rename_progress(paths.artifacts_dir, renamed_from, renamed_to)
                        self.send_json(ctx.build_state(body.get("accountId")))
            except AlreadyRunningError:
                self.fail("系统任务正在运行，请结束后再修改", 409)
            except (ValueError, OSError) as exc:
                self.fail(str(exc), 400)

        def _post_message(self, route: str, body: dict) -> None:
            texts = body.get("texts")
            if not isinstance(texts, list):
                return self.fail("texts 必须是数组")
            cleaned = [str(item).strip() for item in texts if str(item).strip()]
            if any(len(item) > 500 for item in cleaned):
                return self.fail("单条消息不要超过 500 字")
            images = body.get("images")
            if images is None:
                try:
                    _, paths = self._scoped_account(body)
                except ConfigError as exc:
                    return self.fail(str(exc), 400)
                images = ctx.message_state(ctx.load_config(paths.task_config)).get("images", [])
            if not isinstance(images, list) or len(images) > 10:
                return self.fail("图片列表格式不正确")
            clean_images: list[str] = []
            try:
                account, paths = self._scoped_account(body)
            except ConfigError as exc:
                return self.fail(str(exc), 400)
            image_root = (ctx.DATA_ROOT / "images").resolve()
            for item in images:
                if not isinstance(item, str):
                    return self.fail("图片路径格式不正确")
                candidate = (ctx.DATA_ROOT / item).resolve()
                try:
                    candidate.relative_to(image_root)
                except ValueError:
                    return self.fail("只能选择项目 images 目录中的图片")
                if candidate.suffix.lower() not in ctx.IMAGE_SUFFIXES or not candidate.is_file():
                    return self.fail("图片文件不存在或格式不支持")
                clean_images.append(candidate.relative_to(ctx.DATA_ROOT).as_posix())
            if not cleaned and not clean_images:
                return self.fail("至少添加一句文字或一张图片")

            try:
                with ctx.RUNNER.guard:
                    if ctx.RUNNER.active():
                        return self.fail("请等当前任务结束后再修改配置", 409)
                    with run_lock(paths.artifacts_dir / "run.lock"):
                        config = ctx.load_config(paths.task_config)
                        preference = body.get("preference", config.get("message_preference", "random"))
                        if not isinstance(preference, str) or preference not in {"random", "text_first", "image_first"}:
                            return self.fail("默认发送规则格式不正确")
                        config["message_preference"] = preference
                        config["messages"] = ctx.configured_messages({"texts": cleaned, "images": clean_images, "strategy": body.get("strategy", "random")}, account.id)
                        ctx.save_task_config(paths, config)
                        self.send_json(ctx.build_state(account.id))
            except AlreadyRunningError:
                self.fail("系统任务正在运行，请结束后再修改", 409)
            except (ValueError, OSError) as exc:
                self.fail(str(exc), 400)

        def _post_stickers(self, route: str, body: dict) -> None:
            raw_stickers = body.get("stickers")
            if not isinstance(raw_stickers, dict):
                return self.fail("表情配置格式不正确")
            try:
                parsed = _parse_stickers(raw_stickers)
            except ConfigError as exc:
                return self.fail(str(exc), 400)
            cleaned: dict[str, dict] = {}
            for name, sticker in parsed.items():
                entry: dict[str, object] = {}
                if sticker.category:
                    entry["category"] = sticker.category
                if sticker.accessible_name:
                    entry["accessible_name"] = sticker.accessible_name
                if sticker.fallback_index is not None:
                    entry["fallback_index"] = sticker.fallback_index
                cleaned[name] = entry
            try:
                account, paths = self._scoped_account(body)
                with ctx.RUNNER.guard:
                    if ctx.RUNNER.active():
                        return self.fail("请等当前任务结束后再修改配置", 409)
                    with run_lock(paths.artifacts_dir / "run.lock"):
                        config = ctx.load_config(paths.task_config)
                        referenced: set[str] = set()
                        def _collect_refs(items):
                            if not isinstance(items, list):
                                return
                            for item in items:
                                if not isinstance(item, dict):
                                    continue
                                if item.get("type") == "douyin_sticker" and isinstance(item.get("sticker"), str):
                                    referenced.add(item["sticker"])
                                _collect_refs(item.get("choices"))
                        _collect_refs(config.get("messages"))
                        for rule in (config.get("friend_rules") or {}).values():
                            if isinstance(rule, dict):
                                _collect_refs(rule.get("messages"))
                        missing = sorted(referenced - set(cleaned))
                        if missing:
                            return self.fail(f"表情「{'、'.join(missing)}」正在被消息规则引用，请先修改对应消息后再删除", 400)
                        config["stickers"] = cleaned
                        ctx.save_task_config(paths, config)
                        self.send_json(ctx.build_state(account.id))
            except AlreadyRunningError:
                self.fail("系统任务正在运行，请结束后再修改", 409)
            except (ConfigError, ValueError, OSError) as exc:
                self.fail(str(exc), 400)

        def _post_schedule(self, route: str, body: dict) -> None:
            account_id = body.get("accountId")
            account = None
            paths = None
            if account_id:
                try:
                    account = ctx.account_for(account_id)
                    paths = account_paths(account, ctx.DATA_ROOT)
                except ConfigError as exc:
                    return self.fail(str(exc), 400)
            try:
                hour = int(body.get("hour"))
                minute = int(body.get("minute"))
            except (TypeError, ValueError):
                return self.fail("时间格式不对")
            if not (0 <= hour <= 23 and 0 <= minute <= 59):
                return self.fail("时间超出范围")
            # 多账户模式下，系统级计划任务按所有启用账户中的最早时间触发，
            # 各账户执行时再由各自的 schedule.hour/minute 决定自己的门禁时间。
            sys_hour, sys_minute = hour, minute
            if account is not None:
                candidates: list[tuple[int, int]] = [(hour, minute)]
                records = ctx.account_records() or []
                for item in records:
                    if not item.enabled or item.id == account.id:
                        continue
                    item_cfg = ctx.read_json(account_paths(item, ctx.DATA_ROOT).task_config, {})
                    sched = item_cfg.get("schedule") if isinstance(item_cfg, dict) else None
                    if (
                        isinstance(sched, dict)
                        and type(sched.get("hour")) is int
                        and type(sched.get("minute")) is int
                        and 0 <= sched["hour"] <= 23
                        and 0 <= sched["minute"] <= 59
                    ):
                        candidates.append((sched["hour"], sched["minute"]))
                sys_hour, sys_minute = min(candidates)
            try:
                ctx.apply_schedule(sys_hour, sys_minute)
            except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
                return self.fail(f"定时任务设置失败：{exc}", 500)
            if account is not None and paths is not None:
                try:
                    config = ctx.load_config(paths.task_config)
                    config["schedule"] = {
                        "hour": hour,
                        "minute": minute,
                        "savedAt": datetime.now().astimezone().isoformat(timespec="seconds"),
                    }
                    ctx.save_task_config(paths, config)
                except (ValueError, OSError) as exc:
                    return self.fail(f"账户定时保存失败：{exc}", 500)
            self.send_json(ctx.build_state(account_id) if account_id else ctx.account_overview())

        def _post_review(self, route: str, body: dict) -> None:
            try:
                if not body.get("accountId"):
                    return self.fail("缺少当前账号 ID")
                account, paths = self._scoped_account(body)
                with ctx.RUNNER.guard:
                    if ctx.RUNNER.active():
                        return self.fail("请等当前任务结束后再核对或补发", 409)
                    with run_lock(paths.artifacts_dir / "run.lock"):
                        task, history = ctx.review_context(paths)
                        key, _, index, target, _ = find_review(task, history, body.get("id"))
                        if route.endswith("/resolve"):
                            history.review(key, body.get("id"), body.get("decision"), target=target.name, message_number=index + 1)
                        else:
                            entry = history.entries.get(key)
                            if not isinstance(entry, dict) or entry.get("review_decision") != "not_sent":
                                return self.fail("请先确认这条消息未发送，再单独补发", 409)
                            if not account.enabled:
                                return self.fail("账号已停用，请先启用后补发", 409)
                            if not target.enabled:
                                return self.fail("这位好友已暂停，请恢复后再补发", 409)
                if route.endswith("/retry"):
                    started, reason = ctx.RUNNER.start("review-retry", account.id, ["--review-message", body["id"]])
                    if not started:
                        return self.fail(reason, 409)
                    return self.send_json({"started": "review-retry"})
                self.send_json({"review": review_state(task, history, ctx.DATA_ROOT), "state": ctx.build_state(account.id)})
            except (AlreadyRunningError, ValueError) as exc:
                self.fail(str(exc), 409)
            except OSError:
                self.fail("核对记录保存失败，请稍后重试", 500)

        def _post_action(self, route: str, body: dict) -> None:
            action = body.get("action")
            account_id = body.get("accountId")
            extra_args: list[str] = []
            if action == "send-all":
                if account_id is not None:
                    return self.fail("发送全部账号不接受 accountId")
                if body.get("catchUp"):
                    not_before = body.get("notBefore")
                    extra_args.append("--catch-up")
                    if not_before:
                        if not isinstance(not_before, str) or not re.fullmatch(r"[0-2]?\d:[0-5]\d", not_before):
                            return self.fail("notBefore 需要 HH:MM 格式")
                        extra_args += ["--not-before", not_before]
            elif action not in {"send", "dry-run", "login", "sync-friends", "health-check"}:
                return self.fail("未知动作")
            elif account_id is None:
                return self.fail("缺少当前账号 ID")
            try:
                if action != "send-all":
                    selected = ctx.account_for(account_id)
                    # 新账号默认停用，必须先扫码登录才能进入配置；只有发信动作要求已启用。
                    if not selected.enabled and action not in {"login", "sync-friends", "health-check"}:
                        return self.fail(f"账号 {account_id} 已停用", 409)
            except ConfigError as exc:
                return self.fail(str(exc), 400)
            scan_id = uuid.uuid4().hex if action in {"sync-friends", "health-check"} else None
            if scan_id:
                extra_args = ["--scan-id", scan_id]
            started, reason = ctx.RUNNER.start(action, account_id, extra_args)
            if not started:
                return self.fail(reason, 409)
            self.send_json({"started": action, "scanId": scan_id})

        def _post_action_stop(self, route: str, body: dict) -> None:
            ctx.RUNNER.stop()
            self.send_json({"stopped": True})

        def _post_credential_import(self, route: str, body: dict) -> None:
            if ctx.RUNNER.active():
                return self.fail("请等当前任务结束后再更换登录凭证", 409)
            try:
                _, paths = self._scoped_account(body)
            except ConfigError as exc:
                return self.fail(str(exc), 400)
            if paths.storage_state is None:
                return self.fail("当前账号没有配置登录凭证保存位置", 400)
            try:
                storage_state = ctx.normalize_imported_cookie_state(body.get("credential"))
            except ValueError as exc:
                return self.fail(str(exc), 400)
            paths.storage_state.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            ctx.write_json(paths.storage_state, storage_state)
            (paths.artifacts_dir / CACHE_NAME).unlink(missing_ok=True)
            self.send_json(ctx.build_state(body.get("accountId")))

        def _post_credential_clear(self, route: str, body: dict) -> None:
            if ctx.RUNNER.active():
                return self.fail("请等当前任务结束后再清除登录凭证", 409)
            try:
                _, paths = self._scoped_account(body)
            except ConfigError as exc:
                return self.fail(str(exc), 400)
            if paths.storage_state and paths.storage_state.exists():
                paths.storage_state.unlink()
            (paths.artifacts_dir / CACHE_NAME).unlink(missing_ok=True)
            self.send_json(ctx.build_state(body.get("accountId")))

    return Handler
