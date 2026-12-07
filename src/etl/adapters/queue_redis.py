import json

import redis


class QueueRedis:
    """Coda su Redis basata su liste (RPUSH / BLPOP) con supporto a DLQ."""

    def __init__(self, redis_url: str, dlq_topic: str = "etl.dlq") -> None:
        self.redis_url = redis_url
        self.dlq_topic = dlq_topic
        self._client = redis.Redis.from_url(redis_url, decode_responses=True)

    def publish(self, topic: str, payload: dict, idempotency_key: str) -> None:
        envelope = json.dumps({"idempotency_key": idempotency_key, "payload": payload})
        self._client.rpush(topic, envelope)

    def consume(self, topic: str, timeout_s: float = 0.2) -> tuple[str, dict] | None:
        block_timeout = max(1, int(round(timeout_s))) if timeout_s >= 1 else 0
        if block_timeout > 0:
            item = self._client.blpop(topic, timeout=block_timeout)
            if not item:
                return None
            _, raw = item
        else:
            raw = self._client.lpop(topic)
            if raw is None:
                return None
        data = json.loads(raw)
        return data["idempotency_key"], data["payload"]

    def push_dlq(self, topic: str, idempotency_key: str, payload: dict) -> None:
        envelope = json.dumps(
            {
                "source_topic": topic,
                "idempotency_key": idempotency_key,
                "payload": payload,
            }
        )
        self._client.rpush(self.dlq_topic, envelope)

    def ping(self) -> bool:
        return bool(self._client.ping())
