"""A tiny job queue: one render at a time, real progress, no fake states."""

from __future__ import annotations

import threading
import time
import traceback
import uuid
from typing import Callable, Dict, List, Optional


class Job:
    def __init__(self, kind: str):
        self.id = "job-" + uuid.uuid4().hex[:12]
        self.kind = kind
        self.state = "queued"          # queued -> running -> done | error
        self.progress = 0.0
        self.message = "Waiting to start"
        self.error: Optional[str] = None
        self.created_at = time.time()
        self.finished_at: Optional[float] = None
        self.result: Dict = {}
        self._lock = threading.Lock()

    def update(self, progress: Optional[float] = None, message: Optional[str] = None) -> None:
        with self._lock:
            if progress is not None:
                self.progress = max(0.0, min(1.0, progress))
            if message is not None:
                self.message = message

    def snapshot(self) -> Dict:
        with self._lock:
            return {
                "id": self.id,
                "kind": self.kind,
                "state": self.state,
                "progress": round(self.progress, 4),
                "message": self.message,
                "error": self.error,
                "result": self.result,
                "created_at": self.created_at,
                "finished_at": self.finished_at,
            }


class JobQueue:
    """Runs one job at a time so two renders never fight over the CPU."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._jobs: Dict[str, Job] = {}
        self._running = threading.Semaphore(1)

    def get(self, job_id: str) -> Optional[Job]:
        with self._lock:
            return self._jobs.get(job_id)

    def recent(self, limit: int = 10) -> List[Dict]:
        with self._lock:
            jobs = sorted(self._jobs.values(), key=lambda j: j.created_at, reverse=True)
        return [job.snapshot() for job in jobs[:limit]]

    def submit(self, kind: str, work: Callable[[Job], Dict]) -> Job:
        job = Job(kind)
        with self._lock:
            self._jobs[job.id] = job
            if len(self._jobs) > 200:
                for old in sorted(self._jobs.values(), key=lambda j: j.created_at)[:50]:
                    self._jobs.pop(old.id, None)

        def runner() -> None:
            with self._running:
                job.state = "running"
                job.update(0.0, "Starting")
                try:
                    job.result = work(job) or {}
                    job.state = "done"
                    job.update(1.0, "Done")
                except Exception as error:  # noqa: BLE001 - surfaced to the user
                    job.state = "error"
                    job.error = str(error) or error.__class__.__name__
                    job.message = "Stopped: %s" % job.error
                    traceback.print_exc()
                finally:
                    job.finished_at = time.time()

        threading.Thread(target=runner, name="lumefield-job", daemon=True).start()
        return job
