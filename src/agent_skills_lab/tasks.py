from __future__ import annotations

import json
from pathlib import Path

from agent_skills_lab.schemas import BenchmarkTask


def load_tasks(path: Path) -> list[BenchmarkTask]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    return [BenchmarkTask(**item) for item in payload]


def get_task_by_id(path: Path, task_id: str) -> BenchmarkTask:
    for task in load_tasks(path):
        if task.id == task_id:
            return task
    raise KeyError(f"Unknown task_id: {task_id}")

