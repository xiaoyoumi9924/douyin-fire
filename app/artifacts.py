"""产物清理与面板结构化事件辅助工具。"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path


def emit_panel_event(event_type: str, **fields: object) -> None:
    """在控制面板子进程模式下输出结构化 JSON 事件行。"""
    if os.environ.get("DOUYIN_PANEL_EVENTS") != "1":
        return
    payload = {"type": event_type, **fields}
    print(f"@@DOUYIN_EVENT {json.dumps(payload, ensure_ascii=False)}", flush=True)


def prune_artifacts(
    artifacts_dir: Path,
    *,
    max_screenshots: int = 100,
    max_traces: int = 30,
    max_age_days: int = 30,
) -> int:
    """清理过期的截图与 trace 文件，保留历史账本与业务配置数据。"""
    removed = 0
    cutoff = time.time() - max(0, max_age_days) * 86400
    targets = (
        (artifacts_dir / "screenshots", "*.png", max_screenshots),
        (artifacts_dir / "traces", "*.zip", max_traces),
    )
    for folder, pattern, keep_limit in targets:
        if not folder.is_dir():
            continue
        files: list[tuple[float, Path]] = []
        for candidate in folder.glob(pattern):
            if not candidate.is_file():
                continue
            try:
                mtime = candidate.stat().st_mtime
            except OSError:
                continue
            files.append((mtime, candidate))
        # 按修改时间降序排列，优先保留最新产物
        files.sort(key=lambda item: item[0], reverse=True)
        for index, (mtime, candidate) in enumerate(files):
            if mtime < cutoff or index >= max(0, keep_limit):
                try:
                    candidate.unlink()
                    removed += 1
                except OSError:
                    continue
    return removed
