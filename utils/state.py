"""FSM — хранение состояния диалога в памяти с TTL-очисткой."""
import time
from typing import Any


class StateStore:
    def __init__(self, ttl_seconds: int = 3600):
        self._mem: dict[int, dict[str, Any]] = {}
        self._ttl = ttl_seconds
        self._touched: dict[int, float] = {}

    def _expired(self, uid):
        ts = self._touched.get(uid)
        if ts is None:
            return True
        return time.time() - ts > self._ttl

    def _touch(self, uid):
        self._touched[uid] = time.time()

    def _gc(self):
        now = time.time()
        dead = [uid for uid, ts in self._touched.items() if now - ts > self._ttl]
        for uid in dead:
            self._mem.pop(uid, None)
            self._touched.pop(uid, None)

    def get(self, uid):
        if self._expired(uid):
            self._mem.pop(uid, None)
            self._touched.pop(uid, None)
            self._mem[uid] = {"step": None, "data": {}}
        self._touch(uid)
        return self._mem[uid]

    def set_step(self, uid, s):
        self.get(uid)["step"] = s

    def step(self, uid):
        return self.get(uid)["step"]

    def update(self, uid, **kw):
        self.get(uid)["data"].update(kw)

    def data(self, uid):
        return self.get(uid)["data"]

    def clear(self, uid):
        self._mem[uid] = {"step": None, "data": {}}
        self._touch(uid)


store = StateStore()

