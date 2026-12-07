"""跨平台系统定时任务（launchd / Task Scheduler / crontab）管理。"""
from __future__ import annotations

import os
import plistlib
import re
import shlex
import subprocess
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

from ui.config_store import read_json, write_json


def plist_schedule(ctx) -> dict:
    if not ctx.PLIST.exists():
        return {"present": False, "hour": 8, "minute": 0, "savedAt": None}
    text = ctx.PLIST.read_text(encoding="utf-8")
    hour = re.search(r"<key>Hour</key>\s*<integer>(\d+)</integer>", text)
    minute = re.search(r"<key>Minute</key>\s*<integer>(\d+)</integer>", text)
    return {
        "present": True,
        "hour": int(hour.group(1)) if hour else 8,
        "minute": int(minute.group(1)) if minute else 0,
        "savedAt": datetime.fromtimestamp(ctx.PLIST.stat().st_mtime).astimezone().isoformat(timespec="seconds"),
    }


def run_command(ctx, mode: str, *args: str) -> list[str]:
    if ctx.DESKTOP_MODE:
        return [*ctx.BACKEND_PREFIX, mode, *args]
    if mode == "login":
        return [str(ctx.PYTHON), str(ctx.ROOT / "scripts" / "login_mac.py"), *args]
    if mode in {"sync-friends", "health-check"}:
        return [str(ctx.PYTHON), str(ctx.ROOT / "scripts" / "sync_friends.py"), *(["--health-check"] if mode == "health-check" else []), *args]
    return [str(ctx.PYTHON), "run.py", *args]


def scheduled_run_command(ctx, hour: int, minute: int) -> list[str]:
    # 定时任务既按点触发，也每 30 分钟轻量检查一次，用于开机/唤醒后的当天补跑。
    # 补跑门禁在 app.main.run() 里：当天已完成、未到设定时间、或当天尝试已达上限
    # 都会立刻退出，不会启动浏览器。
    catch_up_args = ["--catch-up", "--not-before", f"{hour:02d}:{minute:02d}"]
    appimage = os.environ.get("DOUYIN_SCHEDULE_LAUNCHER")
    if ctx.sys.platform.startswith("linux") and appimage:
        return [appimage, "--scheduled-run", *catch_up_args]
    return ctx.run_command("run", *catch_up_args)


def plist_body(ctx, hour: int, minute: int) -> str:
    arguments = ctx.scheduled_run_command(hour, minute)
    program_arguments = "\n".join(f"    <string>{xml_escape(argument)}</string>" for argument in arguments)
    saved_at = datetime.now().astimezone().isoformat(timespec="seconds")
    browser_path = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    browser_environment = (
        f"    <key>PLAYWRIGHT_BROWSERS_PATH</key>\n    <string>{xml_escape(browser_path)}</string>\n"
        if browser_path else ""
    )
    if os.environ.get("DOUYIN_BROWSER_PROXY_MODE") == "direct":
        browser_environment += "    <key>DOUYIN_BROWSER_PROXY_MODE</key>\n    <string>direct</string>\n"
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>{ctx.LABEL}</string>

  <key>ProgramArguments</key>
  <array>
{program_arguments}
  </array>

  <key>WorkingDirectory</key>
  <string>{xml_escape(str(ctx.DATA_ROOT))}</string>

  <key>StartCalendarInterval</key>
  <dict>
    <key>Hour</key><integer>{hour}</integer>
    <key>Minute</key><integer>{minute}</integer>
  </dict>

  <key>StartInterval</key>
  <integer>1800</integer>

  <key>EnvironmentVariables</key>
  <dict>
    <key>PATH</key>
    <string>/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin</string>
    <key>DOUYIN_DATA_DIR</key>
    <string>{xml_escape(str(ctx.DATA_ROOT))}</string>
    <key>DOUYIN_SCHEDULE_SAVED_AT</key>
    <string>{xml_escape(saved_at)}</string>
{browser_environment}    <key>LANG</key>
    <string>zh_CN.UTF-8</string>
  </dict>

  <key>StandardOutPath</key>
  <string>{xml_escape(str(ctx.ARTIFACTS / 'launchd.out.log'))}</string>
  <key>StandardErrorPath</key>
  <string>{xml_escape(str(ctx.ARTIFACTS / 'launchd.err.log'))}</string>

  <key>ProcessType</key>
  <string>Background</string>
</dict>
</plist>
"""


def next_run_text(hour: int, minute: int) -> str:
    now = datetime.now()
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    days = (target.date() - now.date()).days
    prefix = "今天" if days == 0 else "明天" if days == 1 else target.strftime("%m 月 %d 日")
    return f"{prefix} {hour:02d}:{minute:02d}"


def launchd(ctx, command: list[str]) -> tuple[int, str]:
    try:
        result = ctx.subprocess.run(command, capture_output=True, text=True, timeout=20)
        return result.returncode, (result.stderr or result.stdout).strip()
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, str(exc)


def current_schedule(ctx) -> dict:
    if ctx.sys.platform == "darwin":
        return ctx.plist_schedule()
    saved = read_json(ctx.SCHEDULE_FILE, {})
    if isinstance(saved, dict):
        saved_at = None
        try:
            saved_at = datetime.fromtimestamp(ctx.SCHEDULE_FILE.stat().st_mtime).astimezone().isoformat(timespec="seconds")
        except OSError:
            pass
        return {
            "present": bool(saved.get("present", False)),
            "hour": int(saved.get("hour", 8)),
            "minute": int(saved.get("minute", 0)),
            "savedAt": saved_at,
        }
    return {"present": False, "hour": 8, "minute": 0, "savedAt": None}


def _save_schedule(ctx, hour: int, minute: int) -> None:
    write_json(ctx.SCHEDULE_FILE, {"present": True, "hour": hour, "minute": minute})


def _apply_windows_schedule(ctx, hour: int, minute: int) -> None:
    wrapper = ctx.DATA_ROOT / "run-scheduled.cmd"
    data_dir = str(ctx.DATA_ROOT).replace('"', '""')
    browser_dir = os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "").replace('"', '""')
    command = subprocess.list2cmdline(ctx.scheduled_run_command(hour, minute))
    content = (
        "@echo off\r\n"
        "chcp 65001 >nul\r\n"
        f'cd /d "{data_dir}"\r\n'
        f'set "DOUYIN_DATA_DIR={data_dir}"\r\n'
        f'set "DOUYIN_SCHEDULE_SAVED_AT={datetime.now().astimezone().isoformat(timespec="seconds")}"\r\n'
        f'set "PLAYWRIGHT_BROWSERS_PATH={browser_dir}"\r\n'
        f"{command}\r\n"
    )
    wrapper.write_text(content, encoding="utf-8")
    at = f"{hour:02d}:{minute:02d}"
    wrapper_ps = str(wrapper).replace("'", "''")
    # StartWhenAvailable 负责睡眠/关机导致的错过后补跑；程序里的补跑门禁再兜一层。
    script = (
        "$ErrorActionPreference='Stop';"
        f"$action=New-ScheduledTaskAction -Execute '{wrapper_ps}';"
        f"$trigger=New-ScheduledTaskTrigger -Daily -At '{at}';"
        "$settings=New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries "
        "-DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Hours 2);"
        "Register-ScheduledTask -TaskName 'DouyinAutoFire' -Action $action -Trigger $trigger "
        "-Settings $settings -Force | Out-Null"
    )
    result = ctx.subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True,
        text=True,
        timeout=60,
    )
    if not result.returncode:
        return
    # 旧系统或受限策略：退回按天触发，补跑只能靠下次开机后的整点任务。
    fallback = ctx.subprocess.run(
        ["schtasks", "/Create", "/F", "/SC", "DAILY", "/ST", at, "/TN", "DouyinAutoFire", "/TR", f'"{wrapper}"'],
        capture_output=True,
        text=True,
        timeout=30,
    )
    if fallback.returncode:
        detail = (result.stderr or result.stdout or fallback.stderr or fallback.stdout).strip()
        raise RuntimeError(detail or "Windows 任务计划程序创建失败")


def _apply_linux_schedule(ctx, hour: int, minute: int) -> None:
    crontab = ctx.shutil.which("crontab")
    if not crontab:
        raise RuntimeError("没有找到 crontab；此 Linux 发行版暂时无法安装每日定时任务")
    listed = ctx.subprocess.run([crontab, "-l"], capture_output=True, text=True, timeout=15)
    existing = listed.stdout.splitlines() if listed.returncode == 0 else []
    retained = [line for line in existing if "# douyin-fire-local-schedule" not in line]
    saved_at = datetime.now().astimezone().isoformat(timespec="seconds")
    environment = (
        f"DOUYIN_DATA_DIR={shlex.quote(str(ctx.DATA_ROOT))} "
        f"DOUYIN_SCHEDULE_SAVED_AT={shlex.quote(saved_at)} HEADLESS=true"
    )
    browser_path = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if os.environ.get("DOUYIN_SCHEDULE_LAUNCHER"):
        browser_path = None  # AppImage chooses its fresh mount path at startup.
    if browser_path:
        environment += f" PLAYWRIGHT_BROWSERS_PATH={shlex.quote(browser_path)}"
    command = " ".join(shlex.quote(part) for part in ctx.scheduled_run_command(hour, minute))
    invocation = f"{environment} {command} >> {shlex.quote(str(ctx.ARTIFACTS / 'scheduled.log'))} 2>&1 # douyin-fire-local-schedule"
    # 准点触发 + 每 30 分钟补跑检查；整点/半点已由周期任务覆盖，避免同时启动两次。
    if minute not in (0, 30):
        retained.append(f"{minute} {hour} * * * {invocation}")
    retained.append(f"*/30 * * * * {invocation}")
    installed = ctx.subprocess.run([crontab, "-"], input="\n".join(retained) + "\n", capture_output=True, text=True, timeout=15)
    if installed.returncode:
        raise RuntimeError((installed.stderr or installed.stdout).strip() or "写入 crontab 失败")


def apply_schedule(ctx, hour: int, minute: int) -> None:
    ctx.ARTIFACTS.mkdir(parents=True, exist_ok=True)
    if ctx.sys.platform == "darwin":
        ctx.PLIST.parent.mkdir(parents=True, exist_ok=True)
        ctx.PLIST.write_text(ctx.plist_body(hour, minute), encoding="utf-8")
        uid = os.getuid()
        ctx.launchd(["launchctl", "bootout", f"gui/{uid}/{ctx.LABEL}"])
        code, message = ctx.launchd(["launchctl", "bootstrap", f"gui/{uid}", str(ctx.PLIST)])
        if code:
            raise RuntimeError(message or "macOS launchd 定时任务启动失败")
    elif os.name == "nt":
        ctx._apply_windows_schedule(hour, minute)
    elif ctx.sys.platform.startswith("linux"):
        ctx._apply_linux_schedule(hour, minute)
    else:
        raise RuntimeError(f"暂不支持在 {ctx.sys.platform} 设置系统定时任务")
    ctx._save_schedule(hour, minute)


def schedule_command_matches(ctx, hour: int, minute: int) -> bool:
    """计划任务是否指向当前这个应用实例。"""
    if not ctx.PACKAGED or ctx.sys.platform != "darwin":
        return True
    try:
        payload = plistlib.loads(ctx.PLIST.read_bytes())
    except (OSError, plistlib.InvalidFileException, ValueError):
        return False
    args = payload.get("ProgramArguments")
    env = payload.get("EnvironmentVariables") or {}
    if payload.get("RunAtLoad"):
        return False
    if not env.get("DOUYIN_SCHEDULE_SAVED_AT"):
        return False
    if args != ctx.scheduled_run_command(hour, minute):
        return False
    if str(env.get("DOUYIN_DATA_DIR") or "") != str(ctx.DATA_ROOT):
        return False
    browser = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if browser and str(env.get("PLAYWRIGHT_BROWSERS_PATH") or "") != browser:
        return False
    return True


def app_location_unstable(ctx) -> bool:
    """应用仍在 DMG / 下载目录 / App Translocation 时，退出后计划任务可能找不到它。"""
    if not ctx.PACKAGED or ctx.sys.platform != "darwin":
        return False
    try:
        raw = str(Path(ctx.sys.executable).resolve())
    except OSError:
        return False
    return "/AppTranslocation/" in raw or raw.startswith("/Volumes/") or "/Downloads/" in raw


def repair_schedule_once(ctx) -> None:
    """应用被移动/更新后，把已有计划任务重新指向当前应用；不主动创建新任务。"""
    if not ctx.PACKAGED or ctx.sys.platform != "darwin":
        return
    schedule = ctx.current_schedule()
    if not schedule.get("present"):
        return
    # 已有计划任务属于另一份数据目录（另一套安装、开发实例或临时测试）时不要改写，
    # 否则会把用户原来那条定时任务抢过来。
    try:
        payload = plistlib.loads(ctx.PLIST.read_bytes())
    except (OSError, plistlib.InvalidFileException, ValueError):
        payload = {}
    environment = payload.get("EnvironmentVariables") or {}
    if str(environment.get("DOUYIN_DATA_DIR") or "") != str(ctx.DATA_ROOT):
        return
    hour, minute = int(schedule.get("hour", 7)), int(schedule.get("minute", 0))
    if ctx.schedule_command_matches(hour, minute):
        return
    if (ctx.ARTIFACTS / "run.lock").exists():
        return
    try:
        ctx.apply_schedule(hour, minute)
        print("已把系统计划任务指向当前应用", flush=True)
    except Exception as exc:  # 修复失败不影响应用启动
        print(f"修复系统计划任务失败：{exc}", file=ctx.sys.stderr)


def scheduler_health(ctx):
    schedule = ctx.current_schedule()
    if not schedule.get("present"):
        return {"status": "missing", "detail": "尚未保存每日运行时间"}
    try:
        if ctx.sys.platform == "darwin":
            payload = plistlib.loads(ctx.PLIST.read_bytes())
            if str((payload.get("EnvironmentVariables") or {}).get("DOUYIN_DATA_DIR")) != str(ctx.DATA_ROOT):
                return {"status": "different_install", "detail": "现有系统任务属于另一份安装；在当前应用保存时间前，请先确认使用哪份数据"}
            command = ["launchctl", "print", f"gui/{os.getuid()}/{ctx.LABEL}"]
        elif os.name == "nt":
            command = ["schtasks", "/Query", "/TN", "DouyinAutoFire", "/XML"]
        else:
            executable = ctx.shutil.which("crontab")
            if not executable:
                return {"status": "missing", "detail": "系统没有可用的定时任务工具，请检查安装"}
            command = [executable, "-l"]
        result = ctx.subprocess.run(command, capture_output=True, text=True, timeout=5)
        if result.returncode:
            return {"status": "missing", "detail": "未找到已注册的系统任务，请重新保存运行时间"}
        if ctx.sys.platform == "darwin" and payload.get("ProgramArguments") != ctx.scheduled_run_command(schedule["hour"], schedule["minute"]):
            return {"status": "mismatch", "detail": "系统任务指向的程序或时间已变化，请重新保存时间"}
        if os.name == "nt":
            tree = ET.fromstring(result.stdout)
            command_node = tree.find(".//{*}Command")
            enabled_node = tree.find(".//{*}Settings/{*}Enabled")
            wrapper = ctx.DATA_ROOT / "run-scheduled.cmd"
            expected = subprocess.list2cmdline(ctx.scheduled_run_command(schedule["hour"], schedule["minute"]))
            if command_node is None or str(wrapper).casefold() not in (command_node.text or "").casefold() or (enabled_node is not None and enabled_node.text == "false") or expected not in wrapper.read_text(encoding="utf-8"):
                return {"status": "mismatch", "detail": "系统任务被停用或命令已变化，请重新保存时间"}
        if ctx.sys.platform.startswith("linux"):
            rows = [line for line in result.stdout.splitlines() if "# douyin-fire-local-schedule" in line]
            expected = " ".join(shlex.quote(part) for part in ctx.scheduled_run_command(schedule["hour"], schedule["minute"]))
            if not rows or not any(line.startswith("*/30 * * * * ") for line in rows) or any(expected not in line or str(ctx.DATA_ROOT) not in line for line in rows):
                return {"status": "mismatch", "detail": "系统任务命令与当前设置不一致，请重新保存时间"}
            minute, hour = schedule["minute"], schedule["hour"]
            if minute not in (0, 30) and not any(line.startswith(f"{minute} {hour} * * * ") for line in rows):
                return {"status": "mismatch", "detail": "系统任务缺少准点触发，请重新保存时间"}
        if not ctx.schedule_command_matches(schedule["hour"], schedule["minute"]):
            return {"status": "mismatch", "detail": "系统任务指向旧位置，请重新保存时间"}
        return {"status": "ok", "detail": "已找到系统任务；电脑关机或断网时仍无法发送"}
    except (OSError, ValueError, ET.ParseError, subprocess.TimeoutExpired):
        return {"status": "unknown", "detail": "暂时无法读取系统任务状态，请稍后刷新检查"}
