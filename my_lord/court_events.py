"""Versioned observational event transport for the isolated My Lord live clone."""
from __future__ import annotations

import json
import sys
import threading
from pathlib import Path
from typing import Any


class CourtEvents:
    def __init__(self, event_queue=None, log_path: str | None = None):
        self.event_queue = event_queue
        self.log_path = Path(log_path) if log_path else None
        self._lock = threading.Lock()

    def emit(self, event_type: str, action: str, **payload: Any) -> dict:
        envelope = {"v": 1, "type": event_type, "action": action, **payload}
        with self._lock:
            if self.log_path is not None:
                try:
                    with self.log_path.open("a", encoding="utf-8", newline="\n") as stream:
                        stream.write(json.dumps(envelope, ensure_ascii=False) + "\n")
                except OSError as exc:
                    print(f"[EVENT LOG ERROR] {self.log_path}: {exc}", file=sys.stderr)
                    self.log_path = None
            if self.event_queue is not None:
                if hasattr(self.event_queue, "put_event"):
                    self.event_queue.put_event(envelope)
                else:
                    self.event_queue.put_nowait(envelope)
        return envelope
