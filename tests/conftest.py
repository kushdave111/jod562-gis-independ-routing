from typing import Any, Self

import pytest
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from jod562_gis_backend.core.config import settings


@pytest.fixture(scope="session")
def rsa_keypair() -> tuple[str, str]:
    private_key = rsa.generate_private_key(
        public_exponent=65537,
        key_size=2048,
        backend=default_backend(),
    )
    private_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("utf-8")

    public_pem = (
        private_key.public_key()
        .public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        .decode("utf-8")
    )

    # Configure the test settings with this public key
    settings.AUTH_PUBLIC_KEY = public_pem
    return private_pem, public_pem


class FakePipeline:
    def __init__(self, fake_redis: InMemoryFakeRedis) -> None:
        self.fake_redis = fake_redis
        self.commands: list[tuple[str, tuple]] = []

    def zremrangebyscore(
        self, key: str, min_score: float, max_score: float
    ) -> FakePipeline:
        self.commands.append(("zremrangebyscore", (key, min_score, max_score)))
        return self

    def zcard(self, key: str) -> FakePipeline:
        self.commands.append(("zcard", (key,)))
        return self

    def zrange(
        self, key: str, start: int, stop: int, withscores: bool = False
    ) -> FakePipeline:
        self.commands.append(("zrange", (key, start, stop, withscores)))
        return self

    def zadd(self, key: str, mapping: dict[str, float]) -> FakePipeline:
        self.commands.append(("zadd", (key, mapping)))
        return self

    def expire(self, key: str, seconds: int) -> FakePipeline:
        self.commands.append(("expire", (key, seconds)))
        return self

    def hincrby(self, name: str, key: str, amount: int = 1) -> FakePipeline:
        self.commands.append(("hincrby", (name, key, amount)))
        return self

    def hset(
        self,
        name: str,
        key: str | None = None,
        value: Any = None,
        mapping: dict[str, Any] | None = None,
    ) -> FakePipeline:
        self.commands.append(("hset", (name, key, value, mapping)))
        return self

    async def execute(self) -> list[Any]:
        results: list[Any] = []
        for cmd, args in self.commands:
            if cmd == "zremrangebyscore":
                key, min_s, max_s = args
                zset = self.fake_redis.zsets.get(key, {})
                to_del = [m for m, s in zset.items() if min_s <= s <= max_s]
                for m in to_del:
                    del zset[m]
                results.append(len(to_del))
            elif cmd == "zcard":
                key = args[0]
                results.append(len(self.fake_redis.zsets.get(key, {})))
            elif cmd == "zrange":
                key, start, stop, withscores = args
                zset = self.fake_redis.zsets.get(key, {})
                sorted_items = sorted(zset.items(), key=lambda x: x[1])
                if not sorted_items:
                    results.append([])
                else:
                    end_idx = None if stop == -1 else stop + 1
                    slice_items = sorted_items[start:end_idx]
                    results.append(
                        slice_items if withscores else [x[0] for x in slice_items]
                    )
            elif cmd == "zadd":
                key, mapping = args
                zset = self.fake_redis.zsets.setdefault(key, {})
                zset.update(mapping)
                results.append(len(mapping))
            elif cmd == "expire":
                results.append(True)
            elif cmd == "hincrby":
                name, field, amount = args
                h = self.fake_redis.hashes.setdefault(name, {})
                cur = int(h.get(field, 0))
                h[field] = str(cur + amount)
                results.append(cur + amount)
            elif cmd == "hset":
                name, field, val, mapping = args
                h = self.fake_redis.hashes.setdefault(name, {})
                if mapping:
                    h.update({str(k): str(v) for k, v in mapping.items()})
                if field is not None and val is not None:
                    h[str(field)] = str(val)
                results.append(1)
        return results

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        pass


class InMemoryFakeRedis:
    """Shared in-memory Redis mock supporting strings, hashes, zsets, and GEO commands."""

    def __init__(self) -> None:
        self.data: dict[str, Any] = {}
        self.hashes: dict[str, dict[str, str]] = {}
        self.zsets: dict[str, dict[str, float]] = {}
        self.published: list[tuple[str, str]] = []

    async def get(self, key: str) -> Any:
        return self.data.get(key)

    async def set(self, key: str, val: Any, ex: int | None = None) -> bool:
        self.data[key] = val
        return True

    async def delete(self, *keys: str) -> int:
        return sum(
            1
            for k in keys
            for store in (self.data, self.zsets, self.hashes)
            if store.pop(k, None) is not None
        )

    async def exists(self, *keys: str) -> int:
        return sum(
            1 for k in keys if (k in self.data or k in self.zsets or k in self.hashes)
        )

    async def ping(self) -> bool:
        return True

    def pipeline(self, transaction: bool = True) -> FakePipeline:
        return FakePipeline(self)

    async def hget(self, name: str, key: str) -> str | None:
        return self.hashes.get(name, {}).get(key)

    async def hgetall(self, name: str) -> dict[str, str]:
        return self.hashes.get(name, {})

    async def hset(
        self, name: str, mapping: dict[str, str] | None = None, **kwargs: Any
    ) -> int:
        h = self.hashes.setdefault(name, {})
        if mapping:
            h.update(mapping)
        if kwargs:
            h.update({k: str(v) for k, v in kwargs.items()})
        return len(h)

    async def hincrby(self, name: str, key: str, amount: int = 1) -> int:
        h = self.hashes.setdefault(name, {})
        current = int(h.get(key, 0))
        h[key] = str(current + amount)
        return current + amount

    async def scan_iter(self, match: str = "*"):
        import fnmatch

        all_keys = list(self.hashes.keys()) + list(self.data.keys())
        for k in all_keys:
            if fnmatch.fnmatch(k, match):
                yield k

    async def lpush(self, name: str, *values: str) -> int:
        lst = self.data.setdefault(name, [])
        for val in reversed(values):
            lst.insert(0, val)
        return len(lst)

    async def rpush(self, name: str, *values: str) -> int:
        lst = self.data.setdefault(name, [])
        for val in values:
            lst.append(val)
        return len(lst)

    async def lrange(self, name: str, start: int, end: int) -> list[str]:
        lst = self.data.get(name, [])
        end_idx = None if end == -1 else end + 1
        return lst[start:end_idx]

    async def eval(self, script: str, numkeys: int, *keys_and_args: Any) -> Any:
        if "LRANGE" in script and numkeys > 0 and len(keys_and_args) > 0:
            key = keys_and_args[0]
            max_count = int(keys_and_args[1]) if len(keys_and_args) > 1 else 500
            lst = self.data.get(key, [])
            drained = lst[:max_count]
            self.data[key] = lst[max_count:]
            return drained

        # Emulate atomic hash drain script
        if numkeys > 0 and len(keys_and_args) > 0:
            key = keys_and_args[0]
            val = self.hashes.pop(key, {})
            # Return flattened list matching Redis EVAL response for HGETALL
            res: list[str] = []
            for k, v in val.items():
                res.extend([k, str(v)])
            return res
        return []

    async def zrange(self, name: str, start: int, end: int) -> list[Any]:
        if name in self.zsets:
            zset = self.zsets[name]
            sorted_items = sorted(zset.items(), key=lambda x: x[1])
            end_idx = None if end == -1 else end + 1
            return [x[0] for x in sorted_items[start:end_idx]]
        return self.data.get(name, [])

    async def geoadd(self, name: str, values: tuple) -> int:
        lst = self.data.setdefault(name, [])
        lst.append(values[2].encode() if isinstance(values[2], str) else values[2])
        return 1

    async def publish(self, channel: str, message: str) -> int:
        self.published.append((channel, message))
        return 1


@pytest.fixture
def fake_redis() -> InMemoryFakeRedis:
    return InMemoryFakeRedis()
