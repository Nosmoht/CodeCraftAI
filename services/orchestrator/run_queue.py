from __future__ import annotations

from redis import Redis


class RunQueue:
    def __init__(self, redis_url: str, queue_name: str) -> None:
        self.client = Redis.from_url(redis_url, decode_responses=True)
        self.queue_name = queue_name

    def enqueue(self, run_id: str) -> None:
        self.client.rpush(self.queue_name, run_id)

    def dequeue(self, timeout_seconds: int = 5) -> str | None:
        item = self.client.blpop(self.queue_name, timeout=timeout_seconds)
        if item is None:
            return None
        _, run_id = item
        return run_id
