"""同一调度进程内的受控试评队列。主体由调用方选定，不替代鉴权。"""

import math
import time
from collections import deque
from dataclasses import dataclass
from threading import Condition


@dataclass(frozen=True)
class Ticket:
    status: str
    queue_ms: int
    run_ms: int
    value: object = None


class Admission:
    """同一实例共享并发名额和先进先出的等待队列，按主体限制滚动窗口。"""

    def __init__(self, max_active=1, max_waiting=2, per_window=4, window_s=60, wait_s=5):
        for value, minimum in ((max_active, 1), (max_waiting, 0), (per_window, 1)):
            if type(value) is not int or value < minimum:
                raise ValueError("并发、等待名额和次数必须在有效范围内")
        for value in (window_s, wait_s):
            if type(value) not in (float, int) or not math.isfinite(value) or value <= 0:
                raise ValueError("时间窗口与等待时限须为有限正数")
        self.max_active = max_active
        self.max_waiting = max_waiting
        self.per_window = per_window
        self.window_s = window_s
        self.wait_s = wait_s
        self._active = 0
        self._queue = deque()
        self._history = {}
        self._changed = Condition()

    def snapshot(self):
        with self._changed:
            return {"active": self._active, "waiting": len(self._queue)}

    def _reserve(self, subject, entered):
        with self._changed:
            now = time.monotonic()
            # 仅记受理时间。入队后等待超时也占一次额度，拒绝入队不占。
            for key, history in list(self._history.items()):
                while history and history[0] <= now - self.window_s:
                    history.popleft()
                if not history:
                    del self._history[key]
            if len(self._history.get(subject, ())) >= self.per_window:
                return "rate_limited"
            busy = self._active >= self.max_active or bool(self._queue)
            if busy and len(self._queue) >= self.max_waiting:
                return "queue_full"
            self._history.setdefault(subject, deque()).append(now)
            if busy:
                marker = object()
                self._queue.append(marker)
                try:
                    while True:
                        left = entered + self.wait_s - time.monotonic()
                        if left <= 0:
                            return "wait_timeout"
                        if self._queue[0] is marker and self._active < self.max_active:
                            break
                        self._changed.wait(left)
                finally:
                    self._queue.remove(marker)
                    self._changed.notify_all()
            self._active += 1
            return "ok"

    def run(self, subject, callback):
        if not isinstance(subject, str) or not subject.strip() or len(subject) > 64:
            raise ValueError("试评主体无效")
        entered = time.monotonic()
        decision = self._reserve(subject, entered)
        start = time.monotonic()
        queued = round((start - entered) * 1000)
        if decision != "ok":
            return Ticket(decision, queued, 0)
        value = None
        try:
            value = callback()
        except Exception:
            # 回调可能包含原始日志和路径，只返回固定类别。
            decision = "error"
        finally:
            elapsed = round((time.monotonic() - start) * 1000)
            with self._changed:
                self._active -= 1
                self._changed.notify_all()
        return Ticket(decision, queued, elapsed, value)
