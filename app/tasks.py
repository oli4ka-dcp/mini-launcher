"""Фоновые задачи (установка, скачивание, запуск) с опросом прогресса из интерфейса."""
from __future__ import annotations

import threading
import time
import uuid
from typing import Any


class TaskCancelled(Exception):
    pass


class TaskManager:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._tasks: dict[str, dict[str, Any]] = {}
        self._cancel: dict[str, threading.Event] = {}

    def create(self, kind: str, title: str) -> dict[str, Any]:
        tid = uuid.uuid4().hex[:12]
        with self._lock:
            self._tasks[tid] = {
                "id": tid,
                "kind": kind,
                "title": title,
                "status": "queued",
                "progress": None,
                "message": "В очереди…",
                "logs": [],
                "result": None,
                "error": None,
                "created_at": time.time(),
                "updated_at": time.time(),
                "cancel_requested": False,
            }
            self._cancel[tid] = threading.Event()
        return self.get(tid)

    def cancel_event(self, tid: str) -> threading.Event:
        with self._lock:
            return self._cancel.setdefault(tid, threading.Event())

    def check_cancelled(self, tid: str) -> None:
        if self.cancel_event(tid).is_set():
            raise TaskCancelled()

    def update(self, tid: str, **fields: Any) -> None:
        with self._lock:
            task = self._tasks.get(tid)
            if not task:
                return
            if "progress" in fields and fields["progress"] is not None:
                try:
                    fields["progress"] = max(0.0, min(1.0, float(fields["progress"])))
                except (TypeError, ValueError):
                    fields["progress"] = None
            task.update(fields)
            task["updated_at"] = time.time()

    def log(self, tid: str, line: str) -> None:
        line = str(line).strip()
        if not line:
            return
        with self._lock:
            task = self._tasks.get(tid)
            if not task:
                return
            logs = task["logs"]
            logs.append(line[:500])
            if len(logs) > 40:
                del logs[:-40]
            task["updated_at"] = time.time()

    def start(self, tid: str, message: str = "Выполняется…") -> None:
        self.update(tid, status="running", message=message)

    def finish(self, tid: str, result: Any = None, message: str = "Готово") -> None:
        self.update(tid, status="done", progress=1.0, message=message, result=result)

    def fail(self, tid: str, error: str) -> None:
        with self._lock:
            task = self._tasks.get(tid)
            if task and task.get("status") == "cancelled":
                return
            self.update(tid, status="error", message="Ошибка", error=str(error)[:1500])

    def cancelled(self, tid: str) -> None:
        self.update(tid, status="cancelled", message="Отменено")

    def request_cancel(self, tid: str) -> bool:
        with self._lock:
            task = self._tasks.get(tid)
            if not task or task["status"] in ("done", "error", "cancelled"):
                return False
            task["cancel_requested"] = True
            self._cancel.setdefault(tid, threading.Event()).set()
            if task["status"] == "queued":
                task["status"] = "cancelled"
                task["message"] = "Отменено"
            else:
                task["message"] = "Отмена…"
            task["updated_at"] = time.time()
            return True

    def get(self, tid: str) -> dict[str, Any] | None:
        with self._lock:
            task = self._tasks.get(tid)
            if not task:
                return None
            return dict(task, logs=list(task["logs"]))

    def active(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(t, logs=list(t["logs"])) for t in self._tasks.values() if t["status"] in ("queued", "running")]

    def prune(self) -> None:
        cutoff = time.time() - 3600
        with self._lock:
            for tid in [k for k, v in self._tasks.items() if v["status"] in ("done", "error", "cancelled") and v["updated_at"] < cutoff]:
                self._tasks.pop(tid, None)
                self._cancel.pop(tid, None)
