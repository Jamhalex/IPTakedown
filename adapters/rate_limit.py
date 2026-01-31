"""Simple token-bucket rate limiter for local search providers."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional


@dataclass
class TokenBucket:
    capacity: float
    refill_rate: float
    tokens: float
    last_refill: float

    def consume(self, amount: float = 1.0, now: Optional[float] = None) -> bool:
        now = time.time() if now is None else now
        elapsed = max(0.0, now - self.last_refill)
        if elapsed:
            self.tokens = min(self.capacity, self.tokens + elapsed * self.refill_rate)
            self.last_refill = now
        if self.tokens < amount:
            return False
        self.tokens -= amount
        return True


class RateLimiter:
    def __init__(
        self,
        *,
        capacity: float,
        refill_rate: float,
        state_path: Optional[Path] = None,
    ) -> None:
        self.capacity = capacity
        self.refill_rate = refill_rate
        self.state_path = Path(state_path) if state_path else None
        self._buckets: Dict[str, TokenBucket] = {}
        if self.state_path:
            self._load_state()

    def allow(self, key: str, amount: float = 1.0, now: Optional[float] = None) -> bool:
        bucket = self._buckets.get(key)
        if bucket is None:
            bucket = TokenBucket(
                capacity=self.capacity,
                refill_rate=self.refill_rate,
                tokens=self.capacity,
                last_refill=time.time() if now is None else now,
            )
            self._buckets[key] = bucket
        allowed = bucket.consume(amount=amount, now=now)
        if self.state_path:
            self._save_state()
        return allowed

    def _load_state(self) -> None:
        if not self.state_path or not self.state_path.exists():
            return
        try:
            payload = json.loads(self.state_path.read_text(encoding="utf-8"))
        except Exception:
            return
        if not isinstance(payload, dict):
            return
        for key, data in payload.items():
            if not isinstance(data, dict):
                continue
            tokens = float(data.get("tokens", self.capacity))
            last_refill = float(data.get("last_refill", time.time()))
            self._buckets[key] = TokenBucket(
                capacity=self.capacity,
                refill_rate=self.refill_rate,
                tokens=tokens,
                last_refill=last_refill,
            )

    def _save_state(self) -> None:
        if not self.state_path:
            return
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                key: {
                    "tokens": bucket.tokens,
                    "last_refill": bucket.last_refill,
                }
                for key, bucket in self._buckets.items()
            }
            self.state_path.write_text(
                json.dumps(payload, ensure_ascii=True, sort_keys=True, indent=2),
                encoding="utf-8",
            )
        except Exception:
            return
